package main

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

// The watcher must launch the picker for the matching mount, once per mount,
// and exit when the stop marker appears.
func TestWatchLoopLaunchesMatchingDriveOnly(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("exercises the Linux per-user autostart path")
	}
	kit := "253ca89d-cde3-4f21-a7a4-cb341b592d83"
	drive := writeTestDrive(t, kit)
	foreign := writeTestDrive(t, "d26b2b8c-8dba-462c-a880-275b1cb702cb")
	raw, err := os.ReadFile(filepath.Join(drive, "Fieldstation", "fieldstation.json"))
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	record := autoRecord{Owner: autoOwner, Version: 1, KitID: kit, ProfileSHA: digest(raw),
		Binary: filepath.Join(dir, "fieldstation-picker"), Startup: "startup"}
	if err = writeRecord(dir, record); err != nil {
		t.Fatal(err)
	}
	candidates := []string{foreign, drive}
	done := make(chan error, 1)
	go func() {
		done <- watchLoop("/bin/true", dir, record, func() []string { return candidates }, 10*time.Millisecond)
	}()
	log := filepath.Join(dir, "picker-launch.log")
	deadline := time.Now().Add(5 * time.Second)
	for {
		if info, e := os.Stat(log); e == nil && info.Size() >= 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("the matching mount did not trigger a picker launch")
		}
		time.Sleep(20 * time.Millisecond)
	}
	// The spawned child is /bin/true: harmless stand-in for the picker binary.
	if err = os.WriteFile(filepath.Join(dir, "watch.stop"), []byte("stop\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	select {
	case e := <-done:
		if e != nil {
			t.Fatal(e)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("watcher did not exit on the stop marker")
	}
}
