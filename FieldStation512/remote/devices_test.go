package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestExactDevice(t *testing.T) {
	n := tsNode{StableID: "synthetic", Addresses: []string{"100.64.0.2/32", "fd00::1/128", "10.0.0.0/8"}}
	id := n.identity("100.64.0.2")
	if id == "" || id != n.identity("fd00::1") || n.identity("10.0.0.0") != "" || n.identity("100.64.0.3") != "" {
		t.Fatal("address binding")
	}
	n.StableID = "new"
	if id == n.identity("100.64.0.2") {
		t.Fatal("reused IP")
	}
	off := false
	n.MachineAuthorized = &off
	if n.identity("100.64.0.2") != "" {
		t.Fatal("unauthorized")
	}
	n.MachineAuthorized = nil
	n.Expired = true
	if n.identity("100.64.0.2") != "" {
		t.Fatal("expired")
	}
}

func TestIdentityLifecycle(t *testing.T) {
	h := testStation(t, t.TempDir())
	s := newSharing()
	_, s.cancel = context.WithCancel(context.Background())
	s.ts = "test.example"
	s.URL = "https://test.example:43751"
	h.share = s
	authorized := deviceID("Tailscale", []byte("trusted"))
	other := deviceID("Tailscale", []byte("other"))
	if h.saveDevice(authorized, device{"Tablet", "Tailscale"}) != nil {
		t.Fatal("save")
	}
	saved, e := readBook(h.files.root)
	if e != nil || !sameBook(saved, h.book) {
		t.Fatal("registry")
	}
	orig := whois
	defer func() { whois = orig }()
	node := other
	source := "100.64.0.7"
	whois = func(ip string) string {
		if ip == "100.64.0.7" || ip == "fd00::7" {
			return node
		}
		return ""
	}
	call := func(op string, c *http.Cookie) *httptest.ResponseRecorder {
		r := httptest.NewRequest("POST", "/"+op, strings.NewReader("{}"))
		r.Host = "test.example:43751"
		r.Header.Set("X-Forwarded-For", source)
		r.Header.Set("X-Forwarded-Proto", "https")
		r.Header.Set("Origin", s.URL)
		r.Header.Set("Content-Type", "application/json")
		if c != nil {
			r.AddCookie(c)
		}
		w := httptest.NewRecorder()
		h.remote(s, w, r)
		return w
	}
	if !strings.Contains(call("connect", nil).Body.String(), "locked") || s.current != nil {
		t.Fatal("unknown auto access")
	}
	node = authorized
	w := call("connect", nil)
	var res map[string]bool
	if json.Unmarshal(w.Body.Bytes(), &res) != nil || !res["paired"] || res["vm"] {
		t.Fatal("recognized device scope")
	}
	c := w.Result().Cookies()[0]
	if call("status", c).Code != 200 || call("start", c).Code != 403 {
		t.Fatal("tools scope")
	}
	source = "fd00::7"
	if call("status", c).Code != 200 || s.current.IP != source {
		t.Fatal("same verified node, changed address")
	}
	if !strings.Contains(call("connect", nil).Body.String(), "reconnect") {
		t.Fatal("same-node reconnect missing")
	}
	old := s.access
	s.vm = true
	s.current.seen = time.Now().Add(-time.Minute)
	if !strings.Contains(call("connect", nil).Body.String(), "reconnect") || old.Err() != nil {
		t.Fatal("automatic VM takeover")
	}
	node = other
	if !strings.Contains(call("pair", nil).Body.String(), "busy") || old.Err() != nil {
		t.Fatal("another device claimed slot")
	}
	node = authorized
	renewed := call("pair", nil)
	if old.Err() == nil || s.vm || call("status", c).Code != 403 {
		t.Fatal("old connection retained access")
	}
	c = renewed.Result().Cookies()[0]
	if call("status", c).Code != 200 || call("start", c).Code != 403 {
		t.Fatal("replacement scope")
	}
	s.current.seen = time.Now().Add(-20 * time.Second)
	renewed = call("connect", nil)
	if !strings.Contains(renewed.Body.String(), "paired") {
		t.Fatal("stale tools session")
	}
	c = renewed.Result().Cookies()[0]
	node = other
	if call("status", c).Code != 403 {
		t.Fatal("identity changed")
	}
	node = ""
	if call("status", c).Code != 403 {
		t.Fatal("unverified")
	}
	node = authorized
	ctx := s.access
	s.disconnect()
	if ctx.Err() == nil || call("status", c).Code != 403 {
		t.Fatal("revocation")
	}
	call("connect", nil)
	if s.current != nil {
		t.Fatal("silent re-entry")
	}
	if h.saveDevice(authorized, device{}) != nil {
		t.Fatal("remove")
	}
	saved, e = readBook(h.files.root)
	if e != nil || len(saved) != 0 {
		t.Fatal("persisted removal")
	}
	s.enrolling = time.Now().Add(-time.Minute)
	call("pair", nil)
	if len(s.pending) > 0 {
		t.Fatal("expired enrollment")
	}
}
