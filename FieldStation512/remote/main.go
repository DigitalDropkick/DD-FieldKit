// FieldStation Wi-Fi. The public listener and the host controller never share a mux.
package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"

	"crypto/rand"
	"crypto/sha256"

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
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"time"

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
	Code, IP, Name, Kind string
	key, id              string
	seen                 time.Time
	until                time.Time
}
type sharing struct {
	ts               string
	enrolling        time.Time
	blocked          map[string]bool
	challenges       map[string]challenge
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
	book                          devices
	openedFromPicker              bool
	tailnetError                  bool
	children                      sync.WaitGroup
	drive, bridge, origin, secret string
	share                         *sharing
	quit                          chan struct{}
	last                          time.Time
	files                         *library
}

func serve() *http.Server {
	return &http.Server{ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 12 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16384, ErrorLog: log.New(io.Discard, "", 0)}
}

func newSharing() *sharing {
	return &sharing{server: serve(), pending: map[string]*peer{}, blocked: map[string]bool{}, challenges: map[string]challenge{}, until: time.Now().Add(2 * time.Hour)}
}
func (h *host) start(a address) error {
	cfg, fp, e := certificate(a.net.IP)
	if e != nil {
		return e
	}
	l, e := net.Listen("tcp4", a.IP+":43752")
	if e != nil {
		return e
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := newSharing()
	s.addr = a
	s.URL = "https://" + l.Addr().String()
	s.Fingerprint = fp
	s.cancel = cancel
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
	s.enrolling = time.Time{}
	s.challenges = map[string]challenge{}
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
	IP, Code, Mode, Choice, Name, ID, Proof, Public string
	Remember                                        bool
	RAM, CPU                                        int
}

func read(r *http.Request, origin string, a *action) bool {
	// A proxy may stream HTTP/2 requests without a Content-Length.
	// Bound the bytes actually read, including on chunked requests.
	media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if r.Method != "POST" || r.Header.Get("Origin") != origin || err != nil || media != "application/json" || r.ContentLength > 1024 {
		return false
	}
	body, e := io.ReadAll(io.LimitReader(r.Body, 1025))
	return e == nil && len(body) <= 1024 && json.Unmarshal(body, a) == nil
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
		h.tailnetError = false
		if a.Mode == "tailnet" {
			if h.startTailnet() != nil {
				http.Error(w, "Could not start trusted Tailscale HTTPS. Check the host and port 43751.", 409)
				return
			}
			s = h.share
		} else {
			for _, n := range networks() {
				if n.IP == a.IP {
					if h.start(n) == nil {
						s = h.share
					}
					break
				}
			}
		}
		if s == nil {
			http.Error(w, "Check the network adapter and try again.", 409)
			return
		}
	case "/enroll":
		if s == nil || s.current != nil {
			deny(w)
			return
		}
		s.revoke()
		s.enrolling = now.Add(120 * time.Second)
	case "/approve", "/reject":
		if s == nil || s.current != nil || !now.Before(s.enrolling) {
			deny(w)
			return
		}
		p := s.pending[a.Code]
		if p == nil || !now.Before(p.until) {
			deny(w)
			return
		}
		if r.URL.Path == "/approve" {
			if !(a.Mode == "tools" || a.Mode == "vm" && h.bridge != "") {
				deny(w)
				return
			}
			if a.Remember {
				if p.id == "" {
					deny(w)
					return
				}
				if name := label(a.Name); name != "" {
					p.Name = name
				}
				if h.saveDevice(p.id, device{Name: p.Name, Kind: p.Kind}) != nil {
					http.Error(w, "Could not save on this drive. Check the device list or allow once.", 409)
					return
				}
			}
			s.grant(p, a.Mode == "vm")
		} else {
			delete(s.pending, p.Code)
		}
	case "/guest":
		if h.bridge == "" || s == nil || s.current == nil || s.vm || a.ID != s.current.Code {
			deny(w)
			return
		}
		s.vm = true
	case "/forget":
		if _, ok := h.book[a.ID]; !ok {
			deny(w)
			return
		}
		if h.saveDevice(a.ID, device{}) != nil {
			http.Error(w, "Device list changed. Close and reopen the companion.", 409)
			return
		}
		if s != nil && s.current != nil && s.current.id == a.ID {
			s.disconnect()
		}
	case "/revoke":
		if s != nil {
			s.disconnect()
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
	v["devices"] = h.book
	if s == nil {
		dns, _ := tailnet()
		v["tailnet"] = dns != ""
		v["unavailable"] = h.tailnetError
		v["addresses"] = networks()
	} else {
		v["url"] = s.URL
		v["tailnet"] = s.ts != ""
		v["ip"] = s.addr.IP
		if now.Before(s.enrolling) {
			v["seconds"] = int(time.Until(s.enrolling).Seconds()) + 1
		}
		v["fingerprint"] = s.Fingerprint
		v["minutes"] = int(time.Until(s.until).Minutes()) + 1
		if s.current != nil {
			v["active"] = s.current.IP
			v["name"] = s.current.Name
			v["session"] = s.current.Code
			v["vm"] = s.vm
		} else {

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
	if "https://"+r.Host != s.URL {
		deny(w)
		return
	}
	ip, node := s.source(r)
	if ip == "" {
		deny(w)
		return
	}
	if asset(w, r, clientHTML) {
		return
	}
	var a action
	get := r.Method == "GET" || r.Method == "HEAD"
	if !get && !read(r, s.URL, &a) {
		http.Error(w, "Could not validate this browser request. Open the full HTTPS address directly in Safari or Chrome.", 403)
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
	// Tailscale verifies the exact node and its current address on each
	// request, including switches between IPv4 and IPv6. LAN sessions
	// stay bound to the original address.
	matches := func(p *peer) bool {
		if p == nil || p.key != key {
			return false
		}
		if s.ts != "" {
			return node != "" && node == p.id
		}
		return ip == p.IP
	}
	authenticated := matches(s.current)
	if authenticated {
		s.current.IP = ip
		s.current.seen = now
	}
	vm, ctx := s.vm, s.access
	if !get {
		switch r.URL.Path {
		case "/challenge":
			defer h.Unlock()
			if s.ts != "" {
				reply(w, map[string]bool{"tailnet": true})
			} else {
				s.challenge(w, ip, now)
			}
			return
		case "/connect", "/pair":
			defer h.Unlock()
			if authenticated {
				reply(w, map[string]bool{"paired": true, "vm": vm})
				return
			}
			s.enroll(w, h, ip, node, now, a, r.URL.Path == "/pair")
			return
		}
	}
	if !get && r.URL.Path == "/status" && !authenticated {
		defer h.Unlock()
		for _, p := range s.pending {
			if matches(p) && now.Before(p.until) {
				reply(w, map[string]any{"pending": true, "code": p.Code})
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
	case !get && r.URL.Path == "/status":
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
	shutdown, release := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer release()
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
	h.book, e = readBook(h.files.root)
	if e != nil {
		return e
	}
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
	if h.openedFromPicker && h.bridge != "" {
		h.Lock()
		h.tailnetError = h.startTailnet() != nil
		h.Unlock()
	}
	go server.Serve(l)
	defer func() { server.Close(); h.Lock(); h.stop(); h.Unlock(); h.children.Wait() }()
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
		case <-shutdown.Done():
			return nil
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
				if s.ts != "" {
					name, ip := tailnet()
					ok = name == s.ts && ip == s.addr.IP
					if s.current != nil && whois(s.current.IP) != s.current.id {
						s.disconnect()
					}
				} else {
					for _, a := range networks() {
						if a.IP == s.addr.IP && a.Name == s.addr.Name && a.net.String() == s.addr.net.String() {
							ok = true
						}
					}
				}
				if ok {
					saved, err := readBook(h.files.root)
					ok = err == nil && sameBook(h.book, saved)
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
	flag.BoolVar(&h.openedFromPicker, "share-trusted", false, "open trusted tailnet access with the enrolled picker")
	flag.Parse()
	if h.run() != nil {
		fmt.Fprintln(os.Stderr, "Open OPEN-TOOLS.html directly from the FieldStation volume.")
		os.Exit(1)
	}
}
