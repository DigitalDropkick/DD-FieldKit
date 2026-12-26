package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestAutoLaunchEndpoint(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("exercises the Linux per-user autostart path")
	}
	kit := "253ca89d-cde3-4f21-a7a4-cb341b592d83"
	drivePath := writeTestDrive(t, kit)
	raw, err := os.ReadFile(filepath.Join(drivePath, "Fieldstation", "fieldstation.json"))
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
	a := app{drive: &drive{path: drivePath}, quit: make(chan struct{})}
	h := a.handler("127.0.0.1:9001", "secret")
	post := func(action string) (int, map[string]any) {
		r := httptest.NewRequest("POST", "http://127.0.0.1:9001/secret/autolaunch",
			strings.NewReader(`{"Action":"`+action+`"}`))
		r.Header.Set("Origin", "http://127.0.0.1:9001")
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		var body map[string]any
		json.Unmarshal(w.Body.Bytes(), &body)
		return w.Code, body
	}
	if code, body := post("status"); code != 200 || body["enabled"] != false {
		t.Fatalf("status before install: %d %v", code, body)
	}
	if code, body := post("install"); code != 200 || body["enabled"] != true {
		t.Fatalf("install: %d %v", code, body)
	}
	if code, body := post("status"); code != 200 || body["enabled"] != true {
		t.Fatalf("status after install: %d %v", code, body)
	}
	if code, body := post("remove"); code != 200 || body["enabled"] != false {
		t.Fatalf("remove: %d %v", code, body)
	}
	if code, _ := post("bogus"); code != 400 {
		t.Fatalf("unknown action returned %d", code)
	}
}
