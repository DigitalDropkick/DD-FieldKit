package main

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

type request struct {
	Guest    string
	RAM, CPU int
	Online   bool
}

type resources struct {
	Host, Engine, Problem     string
	MaxRAM, MaxCPU, Available int
}

func limits() resources {
	t, f := memory()
	r := resources{Host: runtime.GOOS, Available: f, MaxRAM: max(0, min(16384, t*6/10, f-max(2048, t/6))/512*512), MaxCPU: max(1, min(8, runtime.NumCPU()-1))}
	en, e := engine()
	r.Engine = en
	if runtime.GOOS == "darwin" {
		r.Engine = "tcg"
	}
	if e != nil {
		r.Problem = e.Error()
	} else if r.MaxRAM < 3072 {
		r.Problem = "Free more RAM. The guest needs 3 GiB plus space for the host."
	}
	return r
}
func (r resources) validate(q request) error {
	if r.Problem != "" {
		return errors.New(r.Problem)
	}
	if q.Guest != "field" && (q.Guest != "ubuntu" || r.Host == "darwin") {
		return errors.New("Choose a supported desktop.")
	}
	if q.RAM < 3072 || q.RAM%512 != 0 || q.RAM > r.MaxRAM || q.CPU < 1 || q.CPU > r.MaxCPU {
		return errors.New("Resources changed. Refresh and choose a smaller allocation.")
	}
	return nil
}

func unpack(dir string) error {
	payload, err := assets.ReadFile("assets/runtime.zip")
	if err != nil {
		return err
	}
	z, err := zip.NewReader(bytes.NewReader(payload), int64(len(payload)))
	if err != nil {
		return err
	}
	for _, part := range z.File {
		if !filepath.IsLocal(part.Name) || filepath.Base(part.Name) != part.Name || !part.Mode().IsRegular() {
			return errors.New("Invalid runtime entry")
		}
		in, e := part.Open()
		if e != nil {
			return e
		}
		out, e := os.OpenFile(filepath.Join(dir, part.Name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
		if e != nil {
			in.Close()
			return e
		}
		_, e = io.Copy(out, in)
		in.Close()
		if err = out.Close(); err != nil {
			return err
		}
		if e != nil {
			return e
		}
	}
	return nil
}

func proc(dir, exe string, args ...string) *exec.Cmd {
	var c *exec.Cmd
	switch runtime.GOOS {
	case "linux":
		c = exec.Command(filepath.Join(dir, "ld-linux-x86-64.so.2"), append([]string{"--library-path", dir, filepath.Join(dir, exe)}, args...)...)
	case "windows":
		c = exec.Command(filepath.Join(dir, exe+".exe"), args...)
	default:
		c = exec.Command(exe, args...)
	}
	c.Dir = dir
	c.Env = os.Environ()
	if runtime.GOOS != "darwin" {
		c.Env = append(c.Env, "QEMU_MODULE_DIR="+dir, "SDL_RENDER_DRIVER=software", "SDL_FRAMEBUFFER_ACCELERATION=0", "SDL_AUDIODRIVER=dummy")
		if runtime.GOOS == "linux" {
			c.Env = append(c.Env, "SDL_VIDEODRIVER=x11")
		}
	}
	prepare(c)
	return c
}

func (d *drive) args(q request, dir, en string) []string {
	machine, cpu, screen, title := "q35", "max", "sdl,gl=off,window-close=off", "FieldStation Saved"
	if q.Guest == "ubuntu" {
		machine = d.vm.Machine + ",smm=on"
		title = "Ubuntu Saved"
	}
	if en == "kvm" {
		cpu = "host"
	}
	if runtime.GOOS == "darwin" {
		en = "tcg"
		screen = "cocoa"
	}
	a := []string{"-no-user-config", "-nodefaults", "-name", title, "-machine", machine, "-accel", en, "-cpu", cpu, "-m", strconv.Itoa(q.RAM), "-smp", strconv.Itoa(q.CPU), "-device", "virtio-vga", "-device", "qemu-xhci", "-device", "usb-tablet", "-display", screen, "-no-reboot", "-S", "-qmp", "stdio"}
	if runtime.GOOS != "darwin" {
		a = append(a, "-L", dir)
	}
	cd := "ide-cd,bus=ide.0,drive=tools"
	nic := "virtio-net-pci,netdev=n0"
	if q.Guest == "ubuntu" {
		v := d.vm
		fw := v.Firmware
		nic += ",mac=" + v.MAC
		a = append(a, "-uuid", v.UUID, "-global", "driver=cfi.pflash01,property=secure,value=on",
			"-drive", "if=pflash,unit=0,format=raw,readonly=on,file="+d.pathOf(fw.Code),
			"-drive", "if=pflash,unit=1,format=raw,file="+d.pathOf(fw.Vars),
			"-drive", "if=none,format=raw,id=ubuntu,file="+d.pathOf(v.Image), "-device", "virtio-blk-pci,drive=ubuntu,bootindex=1",
			"-chardev", "socket,id=chrtpm,path="+filepath.Join(dir, "tpm.sock"), "-tpmdev", "emulator,id=tpm0,chardev=chrtpm", "-device", "tpm-crb,tpmdev=tpm0")
	} else {
		cd += ",bootindex=1"
		a = append(a, "-smbios", "type=1,product=DDK Live VM", "-drive", "file="+d.pathOf(workDisk)+",format=raw,id=work,if=none", "-device", "virtio-blk-pci,drive=work,serial=DDK-LIVE-WORK-1")
	}
	a = append(a, "-drive", "if=none,id=tools,media=cdrom,format=raw,readonly=on,file="+d.pathOf(liveISO), "-device", cd)
	if d.atlas {
		a = append(a, "-drive", "if=none,id=atlas,media=cdrom,format=raw,readonly=on,file="+d.pathOf(atlasISO), "-device", "ide-cd,bus=ide.1,drive=atlas")
	}
	if q.Online {
		a = append(a, "-netdev", "user,id=n0", "-device", nic)
	} else {
		a = append(a, "-nic", "none")
	}
	return a
}

func (d *drive) tpm(dir string) (func() bool, error) {
	sock := filepath.Join(dir, "tpm.sock")
	c := proc(dir, "swtpm", "socket", "--tpm2", "--tpmstate", "dir="+d.pathOf(d.vm.TPM.Dir), "--ctrl", "type=unixio,path="+sock, "--terminate", "--flags", "not-need-init")
	if err := c.Start(); err != nil {
		return nil, err
	}
	done := make(chan error, 1)
	go func() { done <- c.Wait() }()
	stop := func() bool {
		select {
		case err := <-done:
			return err == nil
		case <-time.After(4 * time.Second):
			c.Process.Signal(os.Interrupt)
		}
		select {
		case <-done:
			return false
		case <-time.After(3 * time.Second):
			c.Process.Kill()
			<-done
			return false
		}
	}
	for i := 0; i < 80; i++ {
		if s, e := os.Stat(sock); e == nil && s.Mode()&os.ModeSocket != 0 {
			return stop, nil
		}
		select {
		case <-done:
			return nil, errors.New("TPM exited")
		case <-time.After(75 * time.Millisecond):
		}
	}
	stop()
	return nil, errors.New("TPM did not start")
}

// Keep the original guest's firmware and TPM even on Windows. WSL runs the
// Linux launcher, which owns the one shared lock until its QEMU has exited.
func (d *drive) wsl(q request, report func(string)) error {
	w := filepath.Join(os.Getenv("SystemRoot"), "System32", "wsl.exe")
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	probe := exec.CommandContext(ctx, w, "--list", "--quiet")
	prepare(probe)
	b, e := probe.Output()
	if e != nil || len(bytes.TrimSpace(bytes.ReplaceAll(b, []byte{0}, nil))) == 0 {
		return errors.New("Ubuntu needs a configured WSL 2 desktop with GUI support. FieldStation runs directly on Windows.")
	}
	report("Starting Ubuntu through the default WSL 2 distribution. Shut down inside Ubuntu when finished.")
	c := exec.Command(w, "--cd", d.path, "--exec", "/bin/bash", "./2-VM-Linux.sh", "--ubuntu", strconv.Itoa(q.RAM), strconv.Itoa(q.CPU), strconv.FormatBool(q.Online))
	prepare(c)
	if c.Run() != nil {
		return errors.New("Ubuntu could not finish in WSL. Check WSL 2, graphical support, TUF access and free memory. Verify shutdown before retrying.")
	}
	return nil
}

func (d *drive) launch(q request, report func(string), power <-chan struct{}) (err error) {
	if err = limits().validate(q); err != nil {
		return err
	}
	if err = d.check(q.Guest); err != nil {
		return err
	}
	if runtime.GOOS == "windows" && q.Guest == "ubuntu" {
		return d.wsl(q, report)
	}
	en, err := engine()
	if err != nil {
		return err
	}
	dir, e := os.MkdirTemp("", "ddk-vm-")
	if e != nil {
		return errors.New("Cannot create a private runtime folder.")
	}
	defer os.RemoveAll(dir) // only our newly created temporary runtime
	if strings.Contains(dir, ",") {
		return errors.New("Choose a temporary folder without commas.")
	}
	if runtime.GOOS != "darwin" && unpack(dir) != nil {
		return errors.New("Cannot extract the runtime. Check temporary disk space.")
	}
	if err = d.acquire(); err != nil {
		return err
	}
	clean := true
	defer func() {
		if clean {
			if d.root.Remove(lock) != nil {
				err = errors.New("Verify the drive lock before unplugging.")
			}
		} else {
			err = errors.New("Shutdown could not be verified. The drive stays locked for inspection on the Acer.")
		}
	}()
	if q.Guest == "ubuntu" {
		stop, e := d.tpm(dir)
		if e != nil {
			return errors.New("Ubuntu TPM startup failed. Check the saved state on the Acer.")
		}
		defer func() {
			if !stop() {
				clean = false
			}
		}()
	}
	exe := "qemu-system-x86_64"
	if runtime.GOOS == "darwin" {
		exe = en
	}
	c := proc(dir, exe, d.args(q, dir, en)...)
	clean, err = supervise(c, report, power)
	return err
}
