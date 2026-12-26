package main

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

var (
	kernel32Auto     = syscall.NewLazyDLL("kernel32.dll")
	getLogicalDrives = kernel32Auto.NewProc("GetLogicalDrives")
	getDriveTypeW    = kernel32Auto.NewProc("GetDriveTypeW")
	createMutexW     = kernel32Auto.NewProc("CreateMutexW")
	closeHandle      = kernel32Auto.NewProc("CloseHandle")
)

func autoBase() (string, error) {
	local := os.Getenv("LOCALAPPDATA")
	if local == "" || !filepath.IsAbs(local) {
		return "", errors.New("A signed-in Windows user profile is required (LOCALAPPDATA).")
	}
	return filepath.Join(local, "DigitalDropkick", "Fieldstation512"), nil
}

func autoPaths(kit string) (autoLayout, error) {
	if !validKit(kit) {
		return autoLayout{}, errors.New("Invalid kit identity.")
	}
	base, err := autoBase()
	if err != nil {
		return autoLayout{}, err
	}
	appData := os.Getenv("APPDATA")
	if appData == "" || !filepath.IsAbs(appData) {
		return autoLayout{}, errors.New("A signed-in Windows user profile is required (APPDATA).")
	}
	root := filepath.Join(base, kit)
	return autoLayout{
		root:   root,
		binary: filepath.Join(root, "FieldstationPicker.exe"),
		record: filepath.Join(root, "install.json"),
		log:    filepath.Join(root, "picker.log"),
		stop:   filepath.Join(root, "watch.stop"),
		lock:   filepath.Join(root, "watch.lock"),
		startup: filepath.Join(appData, "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
			"DDK-Fieldstation512-"+kit+".lnk"),
	}, nil
}

func psQuote(value string) string {
	return "'" + strings.ReplaceAll(value, "'", "''") + "'"
}

func registerAutoStartup(kit string, lay autoLayout) error {
	if err := os.MkdirAll(filepath.Dir(lay.startup), 0o700); err != nil {
		return err
	}
	script := strings.Join([]string{
		"$ErrorActionPreference = 'Stop'",
		"$shell = New-Object -ComObject WScript.Shell",
		"$link = $shell.CreateShortcut(" + psQuote(lay.startup) + ")",
		"$link.TargetPath = " + psQuote(lay.binary),
		"$link.Arguments = '--watch'",
		"$link.WorkingDirectory = " + psQuote(lay.root),
		"$link.WindowStyle = 7",
		"$link.Description = 'Digital Dropkick FieldStation 512 auto-launch'",
		"$link.Save()",
	}, "\n")
	root := os.Getenv("SystemRoot")
	if root == "" {
		root = `C:\Windows`
	}
	shell := filepath.Join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
	cmd := exec.Command(shell, "-NoProfile", "-NonInteractive", "-Command", "-")
	cmd.Stdin = strings.NewReader(script)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return errors.New("Windows refused the startup shortcut: " + strings.TrimSpace(string(out)))
	}
	if info, e := os.Stat(lay.startup); e != nil || !info.Mode().IsRegular() {
		return errors.New("Windows did not create the expected startup shortcut.")
	}
	return nil
}

func unregisterAutoStartup(kit string, lay autoLayout) error {
	if err := os.Remove(lay.startup); err != nil && !os.IsNotExist(err) {
		return err
	}
	return nil
}

func autoInstalledKits() ([]string, error) {
	base, err := autoBase()
	if err != nil {
		return nil, err
	}
	entries, err := os.ReadDir(base)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}
	var roots []string
	for _, entry := range entries {
		if entry.IsDir() && validKit(entry.Name()) {
			roots = append(roots, filepath.Join(base, entry.Name()))
		}
	}
	return roots, nil
}

func volumeRoots() []string {
	mask, _, _ := getLogicalDrives.Call()
	if mask == 0 {
		return nil
	}
	var roots []string
	for i := 0; i < 26; i++ {
		if mask&(1<<uint(i)) == 0 {
			continue
		}
		root := string(rune('A'+i)) + `:\`
		p, err := syscall.UTF16PtrFromString(root)
		if err != nil {
			continue
		}
		kind, _, _ := getDriveTypeW.Call(uintptr(unsafe.Pointer(p)))
		if kind == 2 || kind == 3 {
			roots = append(roots, root)
		}
	}
	return roots
}

func lockWatcher(path string) (func(), bool) {
	name := "Local\\DDK-Fieldstation512-" + filepath.Base(filepath.Dir(path))
	p, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return nil, false
	}
	handle, _, callErr := createMutexW.Call(0, 0, uintptr(unsafe.Pointer(p)))
	if handle == 0 {
		return nil, false
	}
	if errno, ok := callErr.(syscall.Errno); ok && errno == 183 {
		closeHandle.Call(handle)
		return nil, false
	}
	return func() { closeHandle.Call(handle) }, true
}

func detach(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: syscall.CREATE_NEW_PROCESS_GROUP}
}
