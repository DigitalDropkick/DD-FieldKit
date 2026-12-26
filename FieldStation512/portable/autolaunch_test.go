package main

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func writeTestDrive(t *testing.T, kit string) string {
	t.Helper()
	dir := t.TempDir()
	folder := filepath.Join(dir, "Fieldstation")
	if err := os.MkdirAll(folder, 0o700); err != nil {
		t.Fatal(err)
	}
	raw := []byte(`{"kit_id":"` + kit + `"}`)
	if err := os.WriteFile(filepath.Join(folder, "fieldstation.json"), raw, 0o600); err != nil {
		t.Fatal(err)
	}
	return dir
}

func TestAutoLaunchInstallStatusUninstall(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("exercises the Linux per-user autostart path")
	}
	kit := "253ca89d-cde3-4f21-a7a4-cb341b592d83"
	drive := writeTestDrive(t, kit)
	raw, err := os.ReadFile(filepath.Join(drive, "Fieldstation", "fieldstation.json"))
	if err != nil {
		t.Fatal(err)
	}
	oldProfile := profileSHA
	t.Cleanup(func() { profileSHA = oldProfile })
	profileSHA = digest(raw)
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_DATA_HOME", filepath.Join(home, "data"))
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, "config"))
	if autoLaunchEnabled(drive) {
		t.Fatal("auto-launch enabled before install")
	}
	if err = installAutoLaunch(drive); err != nil {
		t.Fatal(err)
	}
	if !autoLaunchEnabled(drive) {
		t.Fatal("auto-launch is not enabled after install")
	}
	lay, err := autoPaths(kit)
	if err != nil {
		t.Fatal(err)
	}
	mine, err := fileDigest(lay.binary)
	if err != nil {
		t.Fatal(err)
	}
	self, _ := os.Executable()
	ours, _ := fileDigest(self)
	if mine != ours {
		t.Fatal("installed copy does not match the running picker")
	}
	entry, err := os.ReadFile(lay.startup)
	if err != nil || !strings.Contains(string(entry), "X-DDK-KitId="+kit+"\n") ||
		!strings.Contains(string(entry), lay.binary) {
		t.Fatalf("unexpected autostart entry: %v %q", err, string(entry))
	}
	record, err := readRecord(lay.root)
	if err != nil || record.KitID != kit || record.ProfileSHA != profileSHA {
		t.Fatalf("unexpected installation record: %v", err)
	}
	// Only the drive whose profile hash matches may trigger the watcher.
	foreign := writeTestDrive(t, "d26b2b8c-8dba-462c-a880-275b1cb702cb")
	got := matchingRoots([]string{drive, foreign, t.TempDir()}, profileSHA)
	if len(got) != 1 || got[0] != drive {
		t.Fatalf("matchingRoots returned %v", got)
	}
	if err = uninstallAutoLaunch(kit); err != nil {
		t.Fatal(err)
	}
	if autoLaunchEnabled(drive) {
		t.Fatal("auto-launch still enabled after uninstall")
	}
	if _, err = os.Stat(lay.startup); !os.IsNotExist(err) {
		t.Fatal("autostart entry remained after uninstall")
	}
	if _, err = os.Stat(lay.stop); err != nil {
		t.Fatal("watcher stop marker was not written")
	}
}

func TestAutoLaunchRejectsUnboundDrive(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("exercises the Linux per-user autostart path")
	}
	oldProfile := profileSHA
	t.Cleanup(func() { profileSHA = oldProfile })
	profileSHA = strings.Repeat("0", 64)
	drive := writeTestDrive(t, "253ca89d-cde3-4f21-a7a4-cb341b592d83")
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_DATA_HOME", filepath.Join(home, "data"))
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, "config"))
	if err := installAutoLaunch(drive); err == nil {
		t.Fatal("install accepted a drive with the wrong profile hash")
	}
	if err := installAutoLaunch(t.TempDir()); err == nil {
		t.Fatal("install accepted a directory without a profile")
	}
}
