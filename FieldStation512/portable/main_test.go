package main

import (
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestHTTP(t *testing.T) {
	a := app{quit: make(chan struct{})}
	h := a.handler("127.0.0.1:9001", "secret")
	for _, q := range []struct {
		verb, path, origin, body string
		code                     int
	}{
		{"GET", "/secret/", "", "", 200},
		{"GET", "/secret/runtime.zip", "", "", 403},
		{"GET", "/secret/../config", "", "", 403},
		{"GET", "/secret/app.js", "", "", 200},
		{"GET", "/status", "", "", 404},
		{"POST", "/secret/start", "https://elsewhere.invalid", "{}", 403},
		{"POST", "/secret/start", "http://127.0.0.1:9001", `{"Guest":"other"}`, 400},
		{"POST", "/secret/start", "http://127.0.0.1:9001", `{"Guest":"field","RAM":8192,"CPU":1,"Exec":"other"}`, 400},
		{"POST", "/secret/status", "http://127.0.0.1:9001", "{}", 200},
		{"POST", "/secret/power", "http://127.0.0.1:9001", "{}", 409},
	} {
		r := httptest.NewRequest(q.verb, "http://127.0.0.1:9001"+q.path, strings.NewReader(q.body))
		r.Header.Set("Origin", q.origin)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != q.code {
			t.Errorf("%s want %d got %d", q.path, q.code, w.Code)
		}
	}
	for _, route := range []string{"start", "exit"} {
		a.state.Busy = true
		r := httptest.NewRequest("POST", "http://127.0.0.1:9001/secret/"+route, strings.NewReader("{}"))
		r.Header.Set("Origin", "http://127.0.0.1:9001")
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != 409 {
			t.Error("busy check failed")
		}
	}
}
func TestResourceChecks(t *testing.T) {
	r := resources{Host: "linux", MaxRAM: 4096, MaxCPU: 2}
	for _, q := range []request{{"field", 2048, 2, false}, {"ubuntu", 3072, 3, true}, {"field", 4097, 1, false}, {"ubuntu", 3073, 1, false}, {"other", 3072, 2, false}} {
		if r.validate(q) == nil {
			t.Error("bad request accepted")
		}
	}
	if r.validate(request{"ubuntu", 4096, 2, false}) != nil {
		t.Error("valid request refused")
	}
	r.Host = "darwin"
	if r.validate(request{"ubuntu", 4096, 2, false}) == nil {
		t.Error("unsupported TPM path")
	}
}
func TestGuestIsolation(t *testing.T) {
	d := drive{path: "/kit", atlas: true}
	d.vm.Machine = "pc-q35-10.2"
	d.vm.Image = "VM/Ubuntu.raw"
	for _, guest := range []string{"ubuntu", "field"} {
		for _, online := range []bool{true, false} {
			cmd := strings.Join(d.args(request{guest, 4096, 2, online}, "/tmp/run", "kvm"), " ")
			for needle, expected := range map[string]bool{
				"tpm-crb": guest == "ubuntu", "smm=on": guest == "ubuntu", "property=secure,value=on": guest == "ubuntu",
				"Ubuntu.raw": guest == "ubuntu", "DDK-LIVE-WORK-1": guest == "field", "DDK Live VM": guest == "field", "-nic none": !online,
				"user,id=n0": online, "bus=ide.0": true, "bus=ide.1": true, "-S -qmp stdio": true, "hostfwd": false, "-vnc": false, "/dev/sd": false} {
				if strings.Contains(cmd, needle) != expected {
					t.Error(guest, needle, online)
				}
			}
		}
	}
}
func TestDriveChecks(t *testing.T) {
	p := t.TempDir()
	for _, folder := range []string{"Fieldstation/state", "VM", "ISO"} {
		if e := os.MkdirAll(filepath.Join(p, folder), 0700); e != nil {
			t.Fatal(e)
		}
	}
	root, e := os.OpenRoot(p)
	if e != nil {
		t.Fatal(e)
	}
	defer root.Close()
	d := drive{path: p, root: root}
	raw := []byte(`{"vm":{}}`)
	if e = root.WriteFile(config, raw, 0600); e != nil {
		t.Fatal(e)
	}
	file := func(name string, size int64, parts map[int64]string) {
		f, e := root.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_RDWR, 0600)
		if e != nil {
			t.Fatal(e)
		}
		defer f.Close()
		if e = f.Truncate(size); e != nil {
			t.Fatal(e)
		}
		for pos, data := range parts {
			if _, e = f.WriteAt([]byte(data), pos); e != nil {
				t.Fatal(e)
			}
		}
	}
	file(liveISO, 14068844544, map[int64]string{32769: "CD001", 32808: fmt.Sprintf("%-32s", "DDK_FIELDSTATION")})
	id := "0123456789abcdef"
	file(workDisk, 80<<30, map[int64]string{1080: "\x53\xef", 1128: id})
	oldprofile, oldwork := profileSHA, workSHA
	defer func() { profileSHA = oldprofile; workSHA = oldwork }()
	profileSHA = digest(raw)
	if d.check("field") == nil {
		t.Fatal("missing identity accepted")
	}
	workSHA = digest([]byte(id))
	if e = d.check("field"); e != nil {
		t.Fatal(e)
	}
	if d.check("ubuntu") == nil {
		t.Fatal("incomplete TPM accepted")
	}
	if d.acquire() != nil || d.acquire() == nil || d.check("field") == nil {
		t.Error("exclusive lock required")
	}
}
