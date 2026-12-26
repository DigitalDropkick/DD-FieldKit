package main

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
)

func autoBase() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	data := os.Getenv("XDG_DATA_HOME")
	if data == "" || !filepath.IsAbs(data) {
		data = filepath.Join(home, ".local", "share")
	}
	return filepath.Join(data, "ddk-fieldstation-512"), nil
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
	config := os.Getenv("XDG_CONFIG_HOME")
	if config == "" || !filepath.IsAbs(config) {
		config = filepath.Join(home, ".config")
	}
	root := filepath.Join(base, kit)
	return autoLayout{
		root:    root,
		binary:  filepath.Join(root, "fieldstation-picker"),
		record:  filepath.Join(root, "install.json"),
		log:     filepath.Join(root, "picker.log"),
		stop:    filepath.Join(root, "watch.stop"),
		lock:    filepath.Join(root, "watch.lock"),
		startup: filepath.Join(config, "autostart", "ddk-fieldstation-512-"+kit+".desktop"),
	}, nil
}

// desktopArgument quotes one Desktop Entry Exec argument (two escape passes).
func desktopArgument(value string) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, c := range value {
		switch c {
		case '"', '\\', '$', '`':
			b.WriteByte('\\')
		case '%':
			b.WriteString("%%")
			continue
		}
		b.WriteRune(c)
	}
	b.WriteByte('"')
	return b.String()
}

func registerAutoStartup(kit string, lay autoLayout) error {
	entry := strings.Join([]string{
		"[Desktop Entry]",
		"Type=Application",
		"Name=FieldStation 512 auto-launch",
		"Comment=Open the FieldStation resource picker when its drive is plugged in",
		"Exec=" + desktopArgument(lay.binary) + " --watch",
		"Terminal=false",
		"NoDisplay=true",
		"X-GNOME-Autostart-enabled=true",
		"X-DDK-KitId=" + kit,
		"",
	}, "\n")
	if old, err := os.ReadFile(lay.startup); err == nil {
		if !strings.Contains(string(old), "X-DDK-KitId="+kit+"\n") {
			return errors.New("The existing autostart entry is not owned by this drive: " + lay.startup)
		}
	} else if !os.IsNotExist(err) {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(lay.startup), 0o700); err != nil {
		return err
	}
	return os.WriteFile(lay.startup, []byte(entry), 0o644)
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

func unescapeMount(value string) string {
	var b strings.Builder
	for i := 0; i < len(value); i++ {
		if value[i] == '\\' && i+3 < len(value) {
			if n, err := strconv.ParseInt(value[i+1:i+4], 8, 32); err == nil {
				b.WriteByte(byte(n))
				i += 3
				continue
			}
		}
		b.WriteByte(value[i])
	}
	return b.String()
}

// volumeRoots lists mounted filesystems that could carry the FieldStation drive.
func volumeRoots() []string {
	data, err := os.ReadFile("/proc/self/mountinfo")
	if err != nil {
		return nil
	}
	var roots []string
	seen := map[string]bool{}
	for _, line := range strings.Split(string(data), "\n") {
		before, after, ok := strings.Cut(line, " - ")
		if !ok {
			continue
		}
		fields := strings.Fields(before)
		fsFields := strings.Fields(after)
		if len(fields) < 5 || len(fsFields) == 0 {
			continue
		}
		switch fsFields[0] {
		case "exfat", "ntfs", "ntfs3", "fuseblk", "vfat", "ext4", "btrfs", "xfs", "tmpfs":
		default:
			continue
		}
		path := unescapeMount(fields[4])
		if !filepath.IsAbs(path) || seen[path] {
			continue
		}
		seen[path] = true
		roots = append(roots, path)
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
