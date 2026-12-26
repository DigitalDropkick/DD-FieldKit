package main

// Auto-launch: install this same picker as a per-user host watcher that opens
// the resource picker whenever the bound FieldStation drive is plugged in.
// The installed copy runs locally; the drive is only read as data.

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

const autoOwner = "Digital Dropkick FieldStation 512 Auto-launch"

type autoLayout struct {
	root, binary, record, log, stop, lock, startup string
}

type autoRecord struct {
	Owner      string `json:"owner"`
	Version    int    `json:"schema_version"`
	KitID      string `json:"kit_id"`
	ProfileSHA string `json:"profile_sha256"`
	Binary     string `json:"binary"`
	Startup    string `json:"startup"`
}

func validKit(value string) bool {
	if len(value) != 36 {
		return false
	}
	for i, c := range value {
		switch i {
		case 8, 13, 18, 23:
			if c != '-' {
				return false
			}
		default:
			if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
				return false
			}
		}
	}
	return true
}

// driveProfile validates the mounted drive profile and returns its kit id.
func driveProfile(dir string) (string, []byte, error) {
	raw, err := os.ReadFile(filepath.Join(dir, "Fieldstation", "fieldstation.json"))
	if err != nil || len(raw) == 0 || len(raw) > 65536 {
		return "", nil, errors.New("Open the picker on the original FieldStation drive.")
	}
	if profileSHA != "" && digest(raw) != profileSHA {
		return "", nil, errors.New("The drive profile does not match this picker.")
	}
	var config struct {
		KitID string `json:"kit_id"`
	}
	if json.Unmarshal(raw, &config) != nil || !validKit(config.KitID) {
		return "", nil, errors.New("The drive profile has no valid kit identity.")
	}
	return config.KitID, raw, nil
}

func readRecord(root string) (autoRecord, error) {
	var record autoRecord
	raw, err := os.ReadFile(filepath.Join(root, "install.json"))
	if err != nil {
		return record, err
	}
	if err = json.Unmarshal(raw, &record); err != nil {
		return record, err
	}
	if record.Owner != autoOwner || record.Version != 1 || !validKit(record.KitID) ||
		len(record.ProfileSHA) != 64 {
		return record, errors.New("Unexpected auto-launch record.")
	}
	return record, nil
}

func writeRecord(root string, record autoRecord) error {
	raw, err := json.MarshalIndent(record, "", "  ")
	if err != nil {
		return err
	}
	temporary := filepath.Join(root, "install.json.new")
	if err = os.WriteFile(temporary, append(raw, '\n'), 0o600); err != nil {
		return err
	}
	return os.Rename(temporary, filepath.Join(root, "install.json"))
}

func fileDigest(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err = io.Copy(h, f); err != nil {
		return "", err
	}
	return fmt.Sprintf("%x", h.Sum(nil)), nil
}

// copyExecutable installs a private local copy of the running picker.
// libvirt/docker supervisor code is never executed from the removable drive.
func copyExecutable(self, target string) error {
	if resolved, err := filepath.EvalSymlinks(self); err == nil {
		self = resolved
	}
	info, err := os.Stat(self)
	if err != nil || !info.Mode().IsRegular() {
		return errors.New("The picker executable could not be read.")
	}
	if other, err := os.Stat(target); err == nil && os.SameFile(info, other) {
		return nil
	}
	in, err := os.Open(self)
	if err != nil {
		return err
	}
	defer in.Close()
	temporary := target + ".new"
	out, err := os.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o700)
	if err != nil {
		return err
	}
	if _, err = io.Copy(out, in); err != nil {
		out.Close()
		os.Remove(temporary)
		return err
	}
	if err = out.Close(); err != nil {
		os.Remove(temporary)
		return err
	}
	mine, err := fileDigest(self)
	if err != nil {
		os.Remove(temporary)
		return err
	}
	copied, err := fileDigest(temporary)
	if err != nil || copied != mine {
		os.Remove(temporary)
		return errors.New("The local picker copy did not verify.")
	}
	if err = os.Rename(temporary, target); err != nil {
		os.Remove(temporary)
		return err
	}
	return nil
}

func appendWatcherLog(root, line string) {
	f, err := os.OpenFile(filepath.Join(root, "watch.log"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
	if err != nil {
		return
	}
	defer f.Close()
	fmt.Fprintf(f, "%s %s\n", time.Now().UTC().Format(time.RFC3339), line)
}

func startWatcher(lay autoLayout) error {
	cmd := exec.Command(lay.binary, "--watch")
	return startLogged(cmd, filepath.Join(lay.root, "picker-launch.log"))
}

func startLogged(cmd *exec.Cmd, logPath string) error {
	log, err := os.OpenFile(logPath, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o600)
	if err != nil {
		return err
	}
	cmd.Stdin = nil
	cmd.Stdout = log
	cmd.Stderr = log
	detach(cmd)
	err = cmd.Start()
	log.Close()
	return err
}

func launchPicker(exe, root, dir string) error {
	cmd := exec.Command(exe, "--drive", root)
	return startLogged(cmd, filepath.Join(dir, "picker-launch.log"))
}

// matchingRoots returns the mounted roots whose Fieldstation profile matches
// the exact identity recorded at installation.
func matchingRoots(candidates []string, profile string) []string {
	var roots []string
	for _, root := range candidates {
		raw, err := os.ReadFile(filepath.Join(root, "Fieldstation", "fieldstation.json"))
		if err == nil && len(raw) > 0 && len(raw) <= 65536 && digest(raw) == profile {
			roots = append(roots, root)
		}
	}
	return roots
}

// watchDrives runs in the locally installed copy. It waits for a volume whose
// Fieldstation profile matches the exact identity recorded at installation.
func watchDrives() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	if resolved, e := filepath.EvalSymlinks(exe); e == nil {
		exe = resolved
	}
	dir := filepath.Dir(exe)
	record, err := readRecord(dir)
	if err != nil {
		return errors.New("Run --watch from the locally installed auto-launch copy.")
	}
	release, ok := lockWatcher(filepath.Join(dir, "watch.lock"))
	if !ok {
		return nil
	}
	defer release()
	return watchLoop(exe, dir, record, volumeRoots, time.Second)
}

// watchLoop launches the picker once for each mount that matches the record.
// It exits on the stop marker written by an uninstall.
func watchLoop(exe, dir string, record autoRecord, roots func() []string, interval time.Duration) error {
	stop := filepath.Join(dir, "watch.stop")
	seen := map[string]bool{}
	for {
		if _, e := os.Stat(stop); e == nil {
			os.Remove(stop)
			return nil
		}
		current := map[string]bool{}
		for _, root := range matchingRoots(roots(), record.ProfileSHA) {
			current[root] = true
			if !seen[root] {
				if e := launchPicker(exe, root, dir); e != nil {
					appendWatcherLog(dir, "picker launch failed: "+e.Error())
				}
			}
		}
		seen = current
		time.Sleep(interval)
	}
}

func autoLaunchEnabled(drive string) bool {
	kit, raw, err := driveProfile(drive)
	if err != nil {
		return false
	}
	lay, err := autoPaths(kit)
	if err != nil {
		return false
	}
	record, err := readRecord(lay.root)
	return err == nil && record.KitID == kit && record.ProfileSHA == digest(raw)
}

func installAutoLaunch(drive string) error {
	kit, raw, err := driveProfile(drive)
	if err != nil {
		return err
	}
	lay, err := autoPaths(kit)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(lay.root, 0o700); err != nil {
		return err
	}
	if old, e := readRecord(lay.root); e == nil && old.KitID != kit {
		return errors.New("An auto-launch record for another drive is at this location.")
	}
	self, err := os.Executable()
	if err != nil {
		return err
	}
	if err = copyExecutable(self, lay.binary); err != nil {
		return err
	}
	if err = registerAutoStartup(kit, lay); err != nil {
		return err
	}
	record := autoRecord{Owner: autoOwner, Version: 1, KitID: kit, ProfileSHA: digest(raw),
		Binary: lay.binary, Startup: lay.startup}
	if err = writeRecord(lay.root, record); err != nil {
		return err
	}
	if err = os.Remove(lay.stop); err != nil && !os.IsNotExist(err) {
		return err
	}
	// The watcher may already be running (lock); starting another is harmless.
	_ = startWatcher(lay)
	return nil
}

// uninstallAutoLaunch stops and unregisters every auto-launch for this user,
// or only the selected kit. Installed files and logs are retained.
func uninstallAutoLaunch(kit string) error {
	roots, err := autoInstalledKits()
	if err != nil {
		return err
	}
	removed := 0
	for _, root := range roots {
		record, e := readRecord(root)
		if e != nil || (kit != "" && record.KitID != kit) {
			continue
		}
		_ = os.WriteFile(filepath.Join(root, "watch.stop"), []byte("Auto-launch disabled.\n"), 0o600)
		lay, e := autoPaths(record.KitID)
		if e != nil {
			return e
		}
		if e = unregisterAutoStartup(record.KitID, lay); e != nil {
			return e
		}
		if e = os.Remove(lay.record); e != nil && !os.IsNotExist(e) {
			return e
		}
		removed++
	}
	if removed == 0 {
		return errors.New("No FieldStation auto-launch is installed for this user.")
	}
	return nil
}
