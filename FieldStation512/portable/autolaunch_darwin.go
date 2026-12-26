package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

func autoBase() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, "Library", "Application Support", "DDK Fieldstation 512"), nil
}

func autoPaths(kit string) (autoLayout, error) {
	if !validKit(kit) {
		return autoLayout{}, errors.New("Invalid kit identity.")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return autoLayout{}, err
	}
	base, err := autoBase()
	if err != nil {
		return autoLayout{}, err
	}
	root := filepath.Join(base, kit)
	return autoLayout{
		root:    root,
		binary:  filepath.Join(root, "fieldstation-picker"),
		record:  filepath.Join(root, "install.json"),
		log:     filepath.Join(home, "Library", "Logs", "DDK Fieldstation 512", kit+".log"),
		stop:    filepath.Join(root, "watch.stop"),
		lock:    filepath.Join(root, "watch.lock"),
		startup: filepath.Join(home, "Library", "LaunchAgents", "com.digitaldropkick.fieldstation512."+kit+".plist"),
	}, nil
}

func xmlText(value string) string {
	r := strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;")
	return r.Replace(value)
}

func registerAutoStartup(kit string, lay autoLayout) error {
	label := "com.digitaldropkick.fieldstation512." + kit
	plist := `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key><string>` + xmlText(label) + `</string>
	<key>ProgramArguments</key><array><string>` + xmlText(lay.binary) + `</string><string>--watch</string></array>
	<key>RunAtLoad</key><true/>
	<key>KeepAlive</key><false/>
	<key>StandardOutPath</key><string>` + xmlText(lay.log) + `</string>
	<key>StandardErrorPath</key><string>` + xmlText(lay.log) + `</string>
</dict>
</plist>
`
	if old, err := os.ReadFile(lay.startup); err == nil {
		if !strings.Contains(string(old), "<string>"+xmlText(label)+"</string>") {
			return errors.New("The existing LaunchAgent is not owned by this drive: " + lay.startup)
		}
	} else if !os.IsNotExist(err) {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(lay.startup), 0o700); err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(lay.log), 0o700); err != nil {
		return err
	}
	if err := os.WriteFile(lay.startup, []byte(plist), 0o644); err != nil {
		return err
	}
	domain := fmt.Sprintf("gui/%d", os.Getuid())
	exec.Command("launchctl", "bootout", domain+"/"+label).Run()
	if err := exec.Command("launchctl", "bootstrap", domain, lay.startup).Run(); err != nil {
		// Registered for the next login even when this session cannot load it.
		return nil
	}
	return nil
}

func unregisterAutoStartup(kit string, lay autoLayout) error {
	label := "com.digitaldropkick.fieldstation512." + kit
	domain := fmt.Sprintf("gui/%d", os.Getuid())
	exec.Command("launchctl", "bootout", domain+"/"+label).Run()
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
	entries, err := os.ReadDir("/Volumes")
	if err != nil {
		return nil
	}
	var roots []string
	for _, entry := range entries {
		if entry.IsDir() || entry.Type()&os.ModeSymlink != 0 {
			path := filepath.Join("/Volumes", entry.Name())
			if info, e := os.Stat(path); e == nil && info.IsDir() {
				roots = append(roots, path)
			}
		}
	}
	return roots
}

func lockWatcher(path string) (func(), bool) {
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return nil, false
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, false
	}
	if err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, false
	}
	return func() {
		syscall.Flock(int(f.Fd()), syscall.LOCK_UN)
		f.Close()
	}, true
}

func detach(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
}
