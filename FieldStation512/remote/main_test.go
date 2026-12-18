package main

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func testStation(t *testing.T, drive string) *host {
	t.Helper()
	l, e := newLibrary(drive)
	if e != nil {
		t.Fatal(e)
	}
	prior := networks
	networks = func() []address {
		return []address{{"Test", "127.0.0.1", &net.IPNet{IP: net.IPv4(127, 0, 0, 1), Mask: net.CIDRMask(32, 32)}}}
	}
	h := &host{files: l, secret: token(), origin: "http://127.0.0.1:10000", quit: make(chan struct{})}
	t.Cleanup(func() { h.Lock(); h.stop(); h.Unlock(); networks = prior; l.root.Close() })
	return h
}
func TestPermissions(t *testing.T) {
	h := testStation(t, t.TempDir())
	admin := func(path, origin, key, data string, want int) {
		r := httptest.NewRequest("POST", path, strings.NewReader(data))
		r.Host = "127.0.0.1:10000"
		r.Header.Set("Origin", origin)
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Station", key)
		w := httptest.NewRecorder()
		h.admin(w, r)
		if w.Code != want {
			t.Fatalf("%s: %d", path, w.Code)
		}
	}
	admin("/share", h.origin, "", "{}", 403)
	admin("/share", "https://example.org", h.secret, "{}", 403)
	admin("/share", h.origin, h.secret, `{"IP":"0.0.0.0"}`, 409)
	admin("/share", h.origin, h.secret, `{"IP":"127.0.0.1","Password":"short"}`, 400)
	admin("/share", h.origin, h.secret, `{"IP":"127.0.0.1"}`, 200)
	s := h.share
	data := "{}"
	call := func(path, ip string, c *http.Cookie, want int) *http.Response {
		method := "POST"
		if strings.HasPrefix(path, "/kit/") {
			method = "GET"
		}
		r := httptest.NewRequest(method, path, strings.NewReader(data))
		r.TLS = &tls.ConnectionState{}
		r.Host = strings.TrimPrefix(s.URL, "https://")
		r.RemoteAddr = ip + ":55443"
		r.Header.Set("Origin", s.URL)
		r.Header.Set("Content-Type", "application/json")
		if c != nil {
			r.AddCookie(c)
		}
		w := httptest.NewRecorder()
		h.remote(s, w, r)
		if w.Code != want {
			t.Fatalf("%s: %d", path, w.Code)
		}
		return w.Result()
	}
	ip := "127.0.0.1"
	call("/pair", "127.0.0.2", nil, 403)
	call("/kit/OPEN-TOOLS.html", ip, nil, 403)
	call("/pair", ip, nil, 403)
	if len(s.pending) != 0 {
		t.Fatal("unauthorized request")
	}
	call("/pair", ip, nil, 429)
	s.retry = map[string]time.Time{}
	data = `{"Password":"invalid"}`
	call("/pair", ip, nil, 403)
	s.retry = map[string]time.Time{}
	prev := s.password
	data = fmt.Sprintf(`{"Password":%q}`, prev)
	pair := call("/pair", ip, nil, 200)
	data = "{}"
	c := pair.Cookies()[0]
	if !c.HttpOnly || !c.Secure || c.SameSite != http.SameSiteStrictMode {
		t.Fatal("cookie")
	}
	var info map[string]string
	json.NewDecoder(pair.Body).Decode(&info)
	approve := func(mode string, want int) {
		admin("/approve", h.origin, h.secret, fmt.Sprintf(`{"Code":%q,"Mode":%q}`, info["code"], mode), want)
	}
	approve("vm", 403)
	approve("tools", 200)
	call("/status", ip, c, 200)
	call("/status", ip, nil, 403)
	call("/start", ip, c, 403)
	call("/quit", ip, c, 403)
	for _, path := range []string{"VM/disk", "../OPEN-TOOLS.html", "Fieldstation/state", "My-Tools/private", "Tools/FieldStation/source.zip", "/etc/passwd"} {
		call("/kit/"+path, ip, c, 404)
	}
	ctx := s.access
	admin("/revoke", h.origin, h.secret, "{}", 200)
	if prev == s.password || s.password == "" {
		t.Fatal("password not rotated")
	}
	if ctx.Err() == nil {
		t.Fatal("still live")
	}
	call("/status", ip, c, 403)
	admin("/stop", h.origin, h.secret, "{}", 200)
	if h.share != nil {
		t.Fatal("still sharing")
	}
}
func TestLibrary(t *testing.T) {
	root := t.TempDir()
	l, e := newLibrary(root)
	if e != nil {
		t.Fatal(e)
	}
	defer l.root.Close()
	n := "test"
	b := []byte("public")
	l.pin[n] = fmt.Sprintf("%x", sha256.Sum256(b))
	p := filepath.Join(root, n)
	if e = os.WriteFile(p, b, 0600); e != nil {
		t.Fatal(e)
	}
	f := l.checked(context.Background(), n)
	if f == nil {
		t.Fatal("valid")
	}
	f.Close()
	if e = os.WriteFile(p, []byte("private"), 0600); e != nil {
		t.Fatal(e)
	}
	if l.checked(context.Background(), n) != nil {
		t.Fatal("changed content")
	}
	if e = os.Symlink(n, filepath.Join(root, "link")); e == nil {
		l.pin["link"] = fmt.Sprintf("%x", sha256.Sum256([]byte("private")))
		if l.checked(context.Background(), "link") != nil {
			t.Fatal("symlink")
		}
	}
}

// Optional browser test. Only the test process can advertise loopback as an adapter.
func TestTablet(t *testing.T) {
	drive := os.Getenv("FIELD_TEST_LIBRARY")
	if drive == "" {
		t.Skip("requires test library")
	}
	h := testStation(t, drive)
	h.bridge = os.Getenv("FIELD_TEST_SOCKET")
	server := httptest.NewServer(http.HandlerFunc(h.admin))
	defer server.Close()
	h.origin = server.URL
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "node", "tablet.cjs")
	cmd.Stdin = strings.NewReader(h.origin + "/#" + h.secret)
	if e := cmd.Run(); e != nil {
		t.Fatal("tablet check failed", e)
	}
}

func TestChosenPassword(t *testing.T) {
	h := testStation(t, t.TempDir())
	chosen := "Ab " + token()
	if err := h.start(networks()[0], chosen); err != nil {
		t.Fatal(err)
	}
	s := h.share
	if s.password != "" || !s.passwordOK(chosen) || s.passwordOK(strings.ToLower(chosen)) || s.passwordOK("") {
		t.Fatal("custom password policy")
	}
	s.revoke()
	if !s.passwordOK(chosen) || s.password != "" {
		t.Fatal("session password expired early")
	}
}
