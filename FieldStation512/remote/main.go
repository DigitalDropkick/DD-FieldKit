// FieldStation Wi-Fi. The public listener and the host controller never share a mux.
package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"math/big"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	qr "github.com/skip2/go-qrcode"
)

//go:embed host.html
var hostHTML string

//go:embed client.html
var clientHTML string

//go:embed sky.css
var sky string

//go:embed horizon.jpg
var horizon []byte

//go:embed orbit.png
var logo []byte

func token() string {
	b := make([]byte, 32)
	rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}
func certificate(ip net.IP) (*tls.Config, string, error) {
	key, e := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if e != nil {
		return nil, "", e
	}
	n, e := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 128))
	if e != nil {
		return nil, "", e
	}
	x := &x509.Certificate{SerialNumber: n, IPAddresses: []net.IP{ip}, NotBefore: time.Now().Add(-time.Minute * 5), NotAfter: time.Now().Add(time.Hour * 3), KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}}
	der, e := x509.CreateCertificate(rand.Reader, x, x, &key.PublicKey, key)
	if e != nil {
		return nil, "", e
	}
	return &tls.Config{MinVersion: tls.VersionTLS13, Certificates: []tls.Certificate{{Certificate: [][]byte{der}, PrivateKey: key}}}, fmt.Sprintf("%X", sha256.Sum256(der)), nil
}

type address struct {
	Name, IP string
	net      *net.IPNet
}

var networks = func() []address {
	all, _ := net.Interfaces()
	out := []address{}
	for _, i := range all {
		if i.Flags&net.FlagUp == 0 || i.Flags&(net.FlagLoopback|net.FlagPointToPoint) != 0 || i.Flags&net.FlagBroadcast == 0 {
			continue
		}
		skip := false
		for _, p := range []string{"virbr", "docker", "veth", "br-", "utun", "vmnet", "vbox", "tailscale", "vethernet", "tun", "bridge", "zt", "wg"} {
			if strings.HasPrefix(strings.ToLower(i.Name), p) {
				skip = true
			}
		}
		if skip {
			continue
		}
		as, _ := i.Addrs()
		for _, a := range as {
			n, ok := a.(*net.IPNet)
			if ok && n.IP.To4() != nil && n.IP.IsPrivate() {
				out = append(out, address{i.Name, n.IP.String(), n})
			}
		}
	}
	return out
}

type peer struct {
	Code, IP string
	key      string
	until    time.Time
}

// Sixteen unambiguous base-32 characters. The password never appears in
// the QR, URL, client page source, logs or external configuration.
func password() string {
	const alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
	var b [16]byte
	rand.Read(b[:])
	for i, v := range b {
		b[i] = alphabet[int(v)&31]
	}
	return string(b[:])
}
func normalized(s string) string {
	return strings.ToUpper(strings.NewReplacer("-", "", " ", "").Replace(s))
}

type sharing struct {
	password         string
	salt, verifier   []byte
	retry            map[string]time.Time
	addr             address
	URL, Fingerprint string
	pending          map[string]*peer
	current          *peer
	vm               bool
	until            time.Time
	server           *http.Server
	cancel           context.CancelFunc
	access           context.Context
	drop             context.CancelFunc
}
type host struct {
	sync.Mutex
	drive, bridge, origin, secret string
	share                         *sharing
	quit                          chan struct{}
	last                          time.Time
	files                         *library
}

func serve() *http.Server {
	return &http.Server{ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 12 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16384, ErrorLog: log.New(io.Discard, "", 0)}
}

// A chosen passphrase is case-sensitive. Keep only a salted verifier for
// this share and never return the operator's text from the status endpoint.
func (s *sharing) passwordOK(input string) bool {
	if s.verifier != nil {
		v, err := pbkdf2.Key(sha256.New, input, s.salt, 180000, 32)
		return err == nil && subtle.ConstantTimeCompare(v, s.verifier) == 1
	}
	return s.password != "" && subtle.ConstantTimeCompare([]byte(normalized(input)), []byte(s.password)) == 1
}
func (h *host) start(a address, chosen string) error {
	cfg, fp, e := certificate(a.net.IP)
	if e != nil {
		return e
	}
	l, e := net.Listen("tcp4", a.IP+":0")
	if e != nil {
		return e
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := &sharing{password: password(), retry: map[string]time.Time{}, addr: a, URL: "https://" + l.Addr().String(), Fingerprint: fp, pending: map[string]*peer{}, until: time.Now().Add(2 * time.Hour), server: serve(), cancel: cancel}
	if chosen != "" {
		s.password = ""
		s.salt = make([]byte, 32)
		rand.Read(s.salt)
		s.verifier, e = pbkdf2.Key(sha256.New, chosen, s.salt, 180000, 32)
		if e != nil {
			cancel()
			l.Close()
			return e
		}
	}
	s.server.BaseContext = func(net.Listener) context.Context { return ctx }
	s.server.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { h.remote(s, w, r) })
	h.share = s
	go func() {
		s.server.Serve(tls.NewListener(l, cfg))
		h.Lock()
		defer h.Unlock()
		if h.share == s {
			h.stop()
		}
	}()
	return nil
}
func (s *sharing) revoke() {
	if s.drop != nil {
		s.drop()
	}
	s.current = nil
	if s.verifier == nil {
		s.password = password()
	}
	s.retry = map[string]time.Time{}
	s.vm = false
	s.pending = map[string]*peer{}
}
func (h *host) stop() {
	if s := h.share; s != nil {
		h.share = nil
		s.revoke()
		s.cancel()
		go s.server.Close()
	}
}
func headers(w http.ResponseWriter) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'; object-src 'none'")
}
func asset(w http.ResponseWriter, r *http.Request, html string) bool {
	if r.Method != "GET" {
		return false
	}
	switch r.URL.Path {
	case "/":
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		io.WriteString(w, html)
	case "/sky.css":
		w.Header().Set("Content-Type", "text/css")
		io.WriteString(w, sky)
	case "/planet.jpg":
		w.Header().Set("Content-Type", "image/jpeg")
		w.Write(horizon)
	case "/mark.png":
		w.Header().Set("Content-Type", "image/png")
		w.Write(logo)
	default:
		return false
	}
	return true
}
func deny(w http.ResponseWriter) { http.Error(w, "Access denied", 403) }
func reply(w http.ResponseWriter, o any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(o)
}

type action struct {
	IP, Code, Mode, Choice, Password string
	RAM, CPU                         int
}

func read(r *http.Request, origin string, a *action) bool {
	return r.Method == "POST" && r.Header.Get("Origin") == origin && r.Header.Get("Content-Type") == "application/json" && r.ContentLength >= 0 && r.ContentLength <= 1024 && json.NewDecoder(r.Body).Decode(a) == nil
}
func (h *host) admin(w http.ResponseWriter, r *http.Request) {
	headers(w)
	w.Header().Add("Content-Security-Policy", "frame-ancestors 'none'")
	if "http://"+r.Host != h.origin || r.URL.Host != "" {
		deny(w)
		return
	}
	if asset(w, r, hostHTML) {
		return
	}
	var a action
	if !read(r, h.origin, &a) || r.Header.Get("X-Station") != h.secret || h.secret == "" {
		deny(w)
		return
	}
	h.Lock()
	defer h.Unlock()
	now := time.Now()
	h.last = now
	s := h.share
	v := map[string]any{"bridge": h.bridge != ""}
	switch r.URL.Path {
	case "/status":
	case "/library":
		f := h.files.checked(r.Context(), "OPEN-TOOLS.html")
		if f == nil {
			http.Error(w, "Library changed. Check the release hashes first.", 409)
			return
		}
		f.Close()
		if launch(fileURL(filepath.Join(h.drive, "OPEN-TOOLS.html"))) != nil {
			http.Error(w, "Open OPEN-TOOLS.html on the drive.", 409)
			return
		}
	case "/share":
		if s != nil {
			deny(w)
			return
		}
		if a.Password != "" && (utf8.RuneCountInString(strings.TrimSpace(a.Password)) < 12 || utf8.RuneCountInString(a.Password) > 128) {
			http.Error(w, "Choose 12–128 characters or leave blank to generate.", 400)
			return
		}
		for _, n := range networks() {
			if n.IP == a.IP {
				if h.start(n, a.Password) == nil {
					s = h.share
				}
				break
			}
		}
		if s == nil {
			http.Error(w, "Check the network adapter and try again.", 409)
			return
		}
	case "/approve", "/reject":
		if s == nil || s.current != nil {
			deny(w)
			return
		}
		p := s.pending[a.Code]
		if p == nil || now.After(p.until) {
			deny(w)
			return
		}
		if r.URL.Path == "/approve" {
			if !(a.Mode == "tools" || a.Mode == "vm" && h.bridge != "") {
				deny(w)
				return
			}
			s.revoke()
			s.current = p
			s.password = ""
			s.vm = a.Mode == "vm"
			s.access, s.drop = context.WithCancel(context.Background())
		} else {
			s.revoke()
		}
	case "/revoke":
		if s != nil {
			s.revoke()
		}
	case "/stop":
		h.stop()
		s = nil
	case "/quit":
		h.stop()
		s = nil
		reply(w, v)
		_ = http.NewResponseController(w).Flush()
		select {
		case <-h.quit:
		default:
			close(h.quit)
		}
		return
	default:
		deny(w)
		return
	}
	if s == nil {
		v["addresses"] = networks()
	} else {
		v["url"] = s.URL
		v["fingerprint"] = s.Fingerprint
		v["minutes"] = int(time.Until(s.until).Minutes()) + 1
		if s.current != nil {
			v["active"] = s.current.IP
			v["vm"] = s.vm
		} else {
			v["password"] = s.password
			pending := []*peer{}
			for k, p := range s.pending {
				if now.Before(p.until) {
					pending = append(pending, p)
				} else {
					delete(s.pending, k)
				}
			}
			v["pending"] = pending
			if a.IP != s.URL {
				b, _ := qr.Encode(s.URL+"/", qr.Medium, 288)
				v["qr"] = "data:image/png;base64," + base64.StdEncoding.EncodeToString(b)
			}
		}
	}
	reply(w, v)
}

func (h *host) remote(s *sharing, w http.ResponseWriter, r *http.Request) {
	headers(w)
	ip, _, _ := net.SplitHostPort(r.RemoteAddr)
	if "https://"+r.Host != s.URL || !s.addr.net.Contains(net.ParseIP(ip)) || r.TLS == nil {
		deny(w)
		return
	}
	if asset(w, r, clientHTML) {
		return
	}
	var a action
	get := r.Method == "GET" || r.Method == "HEAD"
	if !get && !read(r, s.URL, &a) {
		deny(w)
		return
	}
	c, _ := r.Cookie("__Host-station")
	key := ""
	if c != nil {
		key = c.Value
	}
	h.Lock()
	now := time.Now()
	if s != h.share || now.After(s.until) {
		h.Unlock()
		deny(w)
		return
	}
	authenticated := s.current != nil && s.current.key == key && s.current.IP == ip
	vm, ctx := s.vm, s.access
	if !get && r.URL.Path == "/pair" && s.current == nil {
		defer h.Unlock()
		for src, next := range s.retry {
			if !now.Before(next) {
				delete(s.retry, src)
			}
		}
		if now.Before(s.retry[ip]) || len(s.retry) >= 64 {
			http.Error(w, "Wait a few seconds and try again.", 429)
			return
		}
		if !s.passwordOK(a.Password) {
			s.retry[ip] = now.Add(3 * time.Second)
			http.Error(w, "Check the host password and retry in three seconds.", 403)
			return
		}
		for k, p := range s.pending {
			if now.After(p.until) {
				delete(s.pending, k)
			} else if p.IP == ip && p.key == key {
				reply(w, map[string]string{"code": k})
				return
			}
		}
		if len(s.pending) >= 6 {
			http.Error(w, "Pairing busy. Try again in two minutes.", 429)
			return
		}
		for _, p := range s.pending {
			if p.IP == ip {
				http.Error(w, "Check the first tab or wait two minutes.", 429)
				return
			}
		}
		for {
			n, e := rand.Int(rand.Reader, big.NewInt(1000000))
			if e != nil {
				deny(w)
				return
			}
			code := fmt.Sprintf("%06d", n.Int64())
			if s.pending[code] != nil {
				continue
			}
			p := &peer{code, ip, token(), now.Add(2 * time.Minute)}
			s.pending[code] = p
			http.SetCookie(w, &http.Cookie{Name: "__Host-station", Value: p.key, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteStrictMode})
			reply(w, map[string]string{"code": code})
			return
		}
	}
	if !get && r.URL.Path == "/status" && !authenticated {
		defer h.Unlock()
		for _, p := range s.pending {
			if p.IP == ip && p.key == key && now.Before(p.until) {
				reply(w, map[string]bool{"pending": true})
				return
			}
		}
		deny(w)
		return
	}
	h.Unlock()
	if !authenticated {
		deny(w)
		return
	}
	switch {
	case !get && (r.URL.Path == "/status" || r.URL.Path == "/pair"):
		reply(w, map[string]bool{"paired": true, "vm": vm})
	case !get && vm && (r.URL.Path == "/state" || r.URL.Path == "/start"):
		h.command(w, r.URL.Path, a)
	case get && vm && strings.HasPrefix(r.URL.Path, "/novnc/"):
		modules(w, r)
	case get && vm && r.URL.Path == "/display" && r.Header.Get("Origin") == s.URL:
		h.display(ctx, w, r)
	case get && strings.HasPrefix(r.URL.Path, "/kit/"):
		h.files.send(ctx, w, r)
	default:
		deny(w)
	}
}

func fileURL(name string) string {
	path := filepath.ToSlash(name)
	if !strings.HasPrefix(path, "/") {
		path = "/" + path
	}
	return (&url.URL{Scheme: "file", Path: path}).String()
}
func launch(target string) error {
	cmd := exec.Command("xdg-open", target)
	switch runtime.GOOS {
	case "windows":
		cmd = exec.Command(filepath.Join(os.Getenv("SystemRoot"), "System32", "rundll32.exe"), "url.dll,FileProtocolHandler", target)
	case "darwin":
		cmd = exec.Command("/usr/bin/open", target)
	}
	if runtime.GOOS == "windows" {
		cmd.Dir = filepath.Join(os.Getenv("SystemRoot"), "System32")
	}
	if e := cmd.Start(); e != nil {
		return e
	}
	go cmd.Wait()
	return nil
}
func (h *host) run() error {
	marker := filepath.Join(h.drive, "OPEN-TOOLS.html")
	initial, e := os.Stat(marker)
	if e != nil {
		return e
	}
	h.files, e = newLibrary(h.drive)
	if e != nil {
		return e
	}
	defer h.files.root.Close()
	l, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		return e
	}
	server := serve()
	defer server.Close()
	h.quit = make(chan struct{})
	h.last = time.Now()
	opened := h.last
	cleaned := false
	h.secret = token()
	h.origin = "http://" + l.Addr().String()
	server.Handler = http.HandlerFunc(h.admin)
	go server.Serve(l)
	defer func() { h.Lock(); defer h.Unlock(); h.stop() }()
	// Keep the controller credential out of command lines and HTTP request logs.
	bootstrap, err := os.CreateTemp("", "fieldstation-*.html")
	if err != nil {
		return err
	}
	defer func() {
		if !cleaned {
			os.Remove(bootstrap.Name())
		}
	}()
	_, err = fmt.Fprintf(bootstrap, `<!doctype html><meta name="referrer" content="no-referrer"><script>location.replace("%s/#%s")</script>`, h.origin, h.secret)
	if bootstrap.Close() != nil || err != nil || launch(fileURL(bootstrap.Name())) != nil {
		return errors.New("open the library directly")
	}
	tick := time.NewTicker(2 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-h.quit:
			return nil
		case <-tick.C:
			info, e := os.Stat(marker)
			if e != nil || !os.SameFile(initial, info) {
				return nil
			}
			if h.bridge != "" {
				if _, e = os.Stat(h.bridge); e != nil {
					return nil
				}
			}
			h.Lock()
			if s := h.share; s != nil {
				ok := false
				for _, a := range networks() {
					if a.IP == s.addr.IP && a.Name == s.addr.Name && a.net.String() == s.addr.net.String() {
						ok = true
					}
				}
				if !ok || time.Now().After(s.until) {
					h.stop()
				}
			}
			if h.last.After(opened) && !cleaned {
				cleaned = os.Remove(bootstrap.Name()) == nil
			}
			idle := time.Since(h.last) > 120*time.Second
			if idle {
				h.stop()
			}
			h.Unlock()
			if idle {
				return nil
			}
		}
	}
}
func main() {
	exe, e := os.Executable()
	if e != nil {
		return
	}
	h := &host{}
	flag.StringVar(&h.drive, "drive", filepath.Dir(filepath.Dir(filepath.Dir(exe))), "FieldStation volume")
	flag.StringVar(&h.bridge, "bridge", "", "private picker socket")
	flag.Parse()
	if h.run() != nil {
		fmt.Fprintln(os.Stderr, "Open OPEN-TOOLS.html directly from the FieldStation volume.")
		os.Exit(1)
	}
}
