package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

const (
	liveISO  = "ISO/DDK-FieldStation-Live-1.0-amd64.iso"
	workDisk = "VM/DDK-Live-Work-80.raw"
	atlasISO = "Tools/Atlas/DDK-Atlas.iso"
	config   = "Fieldstation/fieldstation.json"
	lock     = "Fieldstation/state/vm-running.lock"
)

var profileSHA, workSHA string // injected by the private build
type machine struct {
	Machine, Image, UUID, MAC string
	Firmware                  struct {
		Code, Vars string
		SHA        string `json:"code_sha256"`
		Size       int64  `json:"vars_size"`
		Secure     bool   `json:"secure_boot"`
	}
	TPM struct {
		Dir  string `json:"state_dir"`
		File string `json:"state_file"`
	}
}
type drive struct {
	path  string
	root  *os.Root
	vm    machine
	atlas bool
}

func digest(b []byte) string               { return fmt.Sprintf("%x", sha256.Sum256(b)) }
func (d *drive) pathOf(name string) string { return filepath.Join(d.path, filepath.FromSlash(name)) }
func (d *drive) regular(name string, size int64, write bool) bool {
	mode := os.O_RDONLY
	if write {
		mode = os.O_RDWR
	}
	f, e := d.root.OpenFile(name, mode, 0)
	if e != nil {
		return false
	}
	defer f.Close()
	s, e := f.Stat()
	return e == nil && s.Mode().IsRegular() && s.Size() > 0 && (size == 0 || s.Size() == size)
}
func (d *drive) readAt(name string, pos int64, n int) []byte {
	f, e := d.root.Open(name)
	if e != nil {
		return nil
	}
	defer f.Close()
	buf := make([]byte, n)
	if _, e = f.ReadAt(buf, pos); e != nil {
		return nil
	}
	return buf
}
func (d *drive) optical(name, label string, size int64) bool {
	return d.regular(name, size, false) && string(d.readAt(name, 32769, 5)) == "CD001" && strings.TrimSpace(string(d.readAt(name, 32808, 32))) == label
}
func (d *drive) check(guest string) error {
	if strings.ContainsAny(d.path, ",\r\n") {
		return errors.New("Choose a drive path without commas or line breaks.")
	}
	if _, e := d.root.Lstat(lock); !os.IsNotExist(e) {
		return errors.New("Drive locked. Shut down the other VM first. After an interruption, verify the drive on the Acer.")
	}
	if !d.regular(config, 0, false) {
		return errors.New("Open the launcher on the original TUF.")
	}
	raw, e := d.root.ReadFile(config)
	var c struct{ VM machine }
	if e != nil || digest(raw) != profileSHA || json.Unmarshal(raw, &c) != nil {
		return errors.New("The TUF profile does not match this launcher.")
	}
	if !d.optical(liveISO, "DDK_FIELDSTATION", 14068844544) {
		return errors.New("The FieldStation disc is missing or incomplete.")
	}
	_, e = d.root.Lstat(atlasISO)
	d.atlas = !os.IsNotExist(e)
	if d.atlas && !d.optical(atlasISO, "DDK_ATLAS", 32956024832) {
		return errors.New("Check the Atlas disc before continuing.")
	}
	if guest == "field" {
		id := d.readAt(workDisk, 1128, 16)
		if !d.regular(workDisk, 80<<30, true) || string(d.readAt(workDisk, 1080, 2)) != "\x53\xef" || len(id) != 16 || digest(id) != workSHA {
			return errors.New("Check the identity and write access of the 80 GiB FieldWork disk.")
		}
		return nil
	}
	if guest != "ubuntu" {
		return errors.New("Choose a saved desktop.")
	}
	d.vm = c.VM
	v := d.vm
	fw := v.Firmware
	if v.Machine != "pc-q35-10.2" || !fw.Secure || !d.regular(v.Image, 120<<30, true) || fw.Size != 540672 || !d.regular(fw.Vars, fw.Size, true) || !d.regular(fw.Code, 0, false) {
		return errors.New("Check the Ubuntu disk and Secure Boot firmware.")
	}
	code, e := d.root.ReadFile(fw.Code)
	if e != nil || digest(code) != fw.SHA || !d.regular(filepath.Join(v.TPM.Dir, v.TPM.File), 0, true) {
		return errors.New("Ubuntu firmware or TPM state unavailable. Nothing was reset.")
	}
	return nil
}
func (d *drive) acquire() error {
	if e := d.root.Mkdir(lock, 0700); e != nil {
		return errors.New("Cannot reserve the TUF. Check write access and running VMs.")
	}
	return nil
}
