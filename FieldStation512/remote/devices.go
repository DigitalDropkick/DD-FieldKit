package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode"
)

// Only fingerprints and operator-facing names belong in the private registry.
// It is outside public.sha256 and outside the static NAS/repository snapshot.
type device struct {
	Name string
	Kind string
}
type devices map[string]device

const registry = "Fieldstation/state/RemoteDevices.json"

func deviceID(kind string, b []byte) string {
	return fmt.Sprintf("%x", sha256.Sum256(append([]byte("FieldStation/"+kind+"/v1\x00"), b...)))
}
func readBook(root *os.Root) (devices, error) {
	book := devices{}
	f, e := root.Open(registry)
	if os.IsNotExist(e) {
		return book, nil
	}
	if e != nil {
		return nil, e
	}
	defer f.Close()
	b, e := io.ReadAll(io.LimitReader(f, 32769))
	if e != nil || len(b) > 32768 || json.Unmarshal(b, &book) != nil || book == nil || len(book) > 64 {
		return nil, errors.New("invalid device registry")
	}
	for id, d := range book {
		_, e := hex.DecodeString(id)
		if len(id) != 64 || e != nil || len(d.Name) > 128 || (d.Kind != "Tailscale" && d.Kind != "Browser") {
			return nil, errors.New("invalid device")
		}
	}
	return book, nil
}
func (h *host) saveDevice(id string, d device) error {
	root := h.files.root
	if len(id) != 64 {
		return errors.New("invalid identity")
	}
	old, e := readBook(root)
	if e != nil {
		return e
	}
	// Do not overwrite changes by a different running controller.
	if !sameBook(old, h.book) {
		return errors.New("registry changed")
	}
	if d.Kind != "" {
		old[id] = d
	} else {
		delete(old, id)
	}
	if len(old) > 64 {
		return errors.New("device list full")
	}
	b, e := json.MarshalIndent(old, "", "  ")
	if e != nil {
		return e
	}
	dir := filepath.Dir(registry)
	if e = root.MkdirAll(dir, 0700); e != nil {
		return e
	}
	tmp := registry + "." + token()
	f, e := root.OpenFile(tmp, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0600)
	if e != nil {
		return e
	}
	defer root.Remove(tmp)
	_, e = f.Write(append(b, '\n'))
	if e == nil {
		e = f.Sync()
	}
	if ce := f.Close(); e == nil {
		e = ce
	}
	if e != nil {
		return e
	}
	if e = root.Rename(tmp, registry); e != nil {
		return e
	}
	h.book = old
	return nil
}
func sameBook(a, b devices) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}
func label(v string) string {
	v = strings.TrimSpace(strings.Map(func(c rune) rune {
		if unicode.IsPrint(c) {
			return c
		}
		return -1
	}, v))
	r := []rune(v)
	if len(r) > 32 {
		v = string(r[:32])
	}
	return v
}

type challenge struct {
	ip, nonce string
	until     time.Time
}

func (s *sharing) challenge(w http.ResponseWriter, ip string, now time.Time) {
	for id, c := range s.challenges {
		if now.After(c.until) {
			delete(s.challenges, id)
		}
	}
	if len(s.challenges) >= 128 {
		http.Error(w, "Retry shortly.", 429)
		return
	}
	id := token()
	c := challenge{ip, "FieldStation/v1/" + s.URL + "/" + token(), now.Add(time.Minute)}
	s.challenges[id] = c
	reply(w, map[string]string{"id": id, "nonce": c.nonce})
}

// WebCrypto produces raw r||s for P-256 ECDSA. Require a fresh proof even
// when the client supplies a previously enrolled public key.
func (s *sharing) browser(a action, ip string, now time.Time) string {
	c, ok := s.challenges[a.ID]
	delete(s.challenges, a.ID)
	if !ok || c.ip != ip || !now.Before(c.until) {
		return ""
	}
	pub, e := base64.StdEncoding.DecodeString(a.Public)
	if e != nil {
		return ""
	}
	parsed, e := x509.ParsePKIXPublicKey(pub)
	if e != nil {
		return ""
	}
	key, ok := parsed.(*ecdsa.PublicKey)
	if !ok || key.Curve != elliptic.P256() {
		return ""
	}
	sig, e := base64.StdEncoding.DecodeString(a.Proof)
	if e != nil || len(sig) != 64 {
		return ""
	}
	h := sha256.Sum256([]byte(c.nonce))
	if !ecdsa.Verify(key, h[:], new(big.Int).SetBytes(sig[:32]), new(big.Int).SetBytes(sig[32:])) {
		return ""
	}
	return deviceID("Browser", pub)
}
func (s *sharing) grant(p *peer, vm bool) {
	s.revoke()
	s.current = p
	s.vm = vm
	p.Code = token()
	p.seen = time.Now()
	s.access, s.drop = context.WithCancel(context.Background())
}
func (s *sharing) disconnect() {
	if s.current != nil && s.current.id != "" {
		s.blocked[s.current.id] = true
	}
	s.revoke()
}
func (s *sharing) enroll(w http.ResponseWriter, h *host, ip, node string, now time.Time, a action, explicit bool) {
	p := &peer{IP: ip, key: token(), until: now.Add(2 * time.Minute)}
	if s.ts != "" {
		p.Kind = "Tailscale"
		p.id = node
	} else if a.Public != "" || a.Proof != "" || a.ID != "" {
		p.id = s.browser(a, ip, now)
		if p.id == "" {
			deny(w)
			return
		}
		p.Kind = "Browser"
	}
	set := func() {
		http.SetCookie(w, &http.Cookie{Name: "__Host-station", Value: p.key, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteStrictMode})
	}
	d, known := h.book[p.id]
	trusted := known && p.id != "" && d.Kind == p.Kind && !s.blocked[p.id]
	if active := s.current; active != nil {
		// Only a second proof of the same enrolled identity may replace
		// an occupied slot. Never copy its VM capability into a new session.
		if !trusted || active.id != p.id {
			reply(w, map[string]bool{"busy": true})
			return
		}
		if !explicit && (s.vm || now.Sub(active.seen) < 15*time.Second) {
			reply(w, map[string]bool{"reconnect": true, "vm": s.vm})
			return
		}
	}
	if trusted {
		p.Name = d.Name
		s.grant(p, false)
		set()
		reply(w, map[string]bool{"paired": true, "vm": false})
		return
	}
	if !explicit || !now.Before(s.enrolling) {
		reply(w, map[string]bool{"locked": true, "open": now.Before(s.enrolling)})
		return
	}
	for k, other := range s.pending {
		if now.After(other.until) {
			delete(s.pending, k)
		} else if other.IP == ip {
			http.Error(w, "A request from this address is already pending.", 409)
			return
		}
	}
	if len(s.pending) >= 6 {
		http.Error(w, "Enrollment busy. Retry later.", 429)
		return
	}
	for {
		n, e := rand.Int(rand.Reader, big.NewInt(1000000))
		if e != nil {
			deny(w)
			return
		}
		p.Code = fmt.Sprintf("%06d", n.Int64())
		if s.pending[p.Code] == nil {
			break
		}
	}
	if p.id != "" {
		p.Name = p.Kind + " " + strings.ToUpper(p.id[:6])
	} else {
		p.Name = "Guest browser"
	}
	if p.until.After(s.enrolling) {
		p.until = s.enrolling
	}
	s.pending[p.Code] = p
	set()
	reply(w, map[string]string{"code": p.Code})
}
