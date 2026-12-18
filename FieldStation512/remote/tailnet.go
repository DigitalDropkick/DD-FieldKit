package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

const tsPort = "43751"
const tsCLI = "/usr/bin/tailscale"

var localAPI = &http.Client{Timeout: 2500 * time.Millisecond, Transport: &http.Transport{
	DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", "/var/run/tailscale/tailscaled.sock")
	},
}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func localInfo(path string, v any) bool {
	r, e := localAPI.Get("http://local-tailscaled.sock/localapi/v0/" + path)
	if e != nil {
		return false
	}
	defer r.Body.Close()
	return r.StatusCode == 200 && json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(v) == nil
}

type tsHost struct {
	BackendState string
	Self         struct {
		DNSName      string
		TailscaleIPs []string
	}
	CertDomains []string
}

func tailnet() (string, string) {
	if runtime.GOOS != "linux" {
		return "", ""
	}
	if _, e := os.Stat(tsCLI); e != nil {
		return "", ""
	}
	var st tsHost
	if !localInfo("status?peers=false", &st) || st.BackendState != "Running" {
		return "", ""
	}
	name := strings.TrimSuffix(st.Self.DNSName, ".")
	for _, domain := range st.CertDomains {
		if domain == name && name != "" {
			for _, ip := range st.Self.TailscaleIPs {
				if a, e := netip.ParseAddr(ip); e == nil && a.Is4() {
					return name, ip
				}
			}
		}
	}
	return "", ""
}

type tsNode struct {
	StableID          string
	MachineAuthorized *bool
	Expired           bool
	Addresses         []string
}

func (n tsNode) identity(ip string) string {
	addr, e := netip.ParseAddr(ip)
	if e != nil || n.StableID == "" || n.Expired || (n.MachineAuthorized != nil && !*n.MachineAuthorized) {
		return ""
	}
	for _, v := range n.Addresses {
		if prefix, e := netip.ParsePrefix(v); e == nil && prefix.Addr() == addr && prefix.Bits() == addr.BitLen() {
			return deviceID("Tailscale", []byte(n.StableID))
		}
	}
	return ""
}

// Remote peer responses can omit MachineAuthorized. Require the stable ID
// from the local daemon and an exact node address on every request.
var whois = func(ip string) string {
	var v struct{ Node tsNode }
	if !localInfo("whois?addr="+url.QueryEscape(ip), &v) {
		return ""
	}
	return v.Node.identity(ip)
}

// Only Tailscale Serve reaches this private Unix socket. It supplies the
// source address. Never honor a forwarded address on the Wi-Fi listener.
func (s *sharing) source(r *http.Request) (ip, id string) {
	if s.ts != "" {
		if r.Header.Get("X-Forwarded-Proto") != "https" || len(r.Header.Values("X-Forwarded-For")) != 1 {
			return "", ""
		}
		addr, e := netip.ParseAddr(r.Header.Get("X-Forwarded-For"))
		if e != nil {
			return "", ""
		}
		ip = addr.String()
		id = whois(ip)
		if id == "" {
			return "", ""
		}
		return ip, id
	}
	ip, _, _ = net.SplitHostPort(r.RemoteAddr)
	if r.TLS == nil || !s.addr.net.Contains(net.ParseIP(ip)) {
		return "", ""
	}
	return ip, ""
}

// Tailscale terminates HTTPS. No node TLS key enters this process. A
// foreground handler dies with this command and never resets other routes.
func (h *host) startTailnet() error {
	name, ip := tailnet()
	if name == "" {
		return errors.New("tailnet unavailable")
	}
	var config struct {
		TCP        map[string]json.RawMessage
		Foreground map[string]struct{ TCP map[string]json.RawMessage }
	}
	if !localInfo("serve-config", &config) || config.TCP[tsPort] != nil {
		return errors.New("port unavailable")
	}
	for _, fg := range config.Foreground {
		if fg.TCP[tsPort] != nil {
			return errors.New("port in use")
		}
	}
	// Do not initiate certificate issuance on an unprepared computer.
	d := &net.Dialer{Timeout: 2500 * time.Millisecond}
	c, e := tls.DialWithDialer(d, "tcp", net.JoinHostPort(ip, "443"), &tls.Config{ServerName: name, MinVersion: tls.VersionTLS12})
	if e != nil {
		return e
	}
	c.Close()
	dir, e := os.MkdirTemp("/tmp", "fieldstation-serve-")
	if e != nil {
		return e
	}
	socket := filepath.Join(dir, "remote.sock")
	l, e := net.Listen("unix", socket)
	if e != nil {
		os.Remove(dir)
		return e
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := newSharing()
	s.ts = name
	s.addr.IP = ip
	s.URL = "https://" + net.JoinHostPort(name, tsPort)
	s.cancel = cancel
	s.server.BaseContext = func(net.Listener) context.Context { return ctx }
	s.server.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Serve rewrites Host when forwarding to a Unix socket and sets
		// X-Forwarded-Host to the TLS request host. Only this private mux
		// can use this header. The direct LAN path always uses r.Host.
		if len(r.Header.Values("X-Forwarded-Host")) != 1 {
			deny(w)
			return
		}
		r.Host = r.Header.Get("X-Forwarded-Host")
		if r.URL.Path == "/check" && r.Host == strings.TrimPrefix(s.URL, "https://") && r.Header.Get("X-Forwarded-Proto") == "https" && len(r.Header.Values("X-Forwarded-For")) == 1 && net.ParseIP(r.Header.Get("X-Forwarded-For")) != nil {
			w.WriteHeader(204)
			return
		}
		h.remote(s, w, r)
	})
	go s.server.Serve(l)
	cmd := exec.CommandContext(ctx, tsCLI, "serve", "--https="+tsPort, "unix:"+socket)
	cmd.Cancel = func() error { return cmd.Process.Signal(os.Interrupt) }
	cmd.WaitDelay = 2 * time.Second
	if e = cmd.Start(); e != nil {
		cancel()
		s.server.Close()
		l.Close()
		os.Remove(dir)
		return e
	}
	ended := make(chan struct{})
	h.children.Add(1)
	go func() {
		defer h.children.Done()
		cmd.Wait()
		close(ended)
		s.server.Close()
		l.Close()
		os.Remove(dir)
		h.Lock()
		defer h.Unlock()
		if h.share == s {
			h.stop()
		}
	}()
	probe := &http.Client{Timeout: time.Second, Transport: &http.Transport{
		DisableKeepAlives: true,
		DialContext: func(ctx context.Context, network, host string) (net.Conn, error) {
			return d.DialContext(ctx, "tcp", net.JoinHostPort(ip, tsPort))
		},
	}, CheckRedirect: localAPI.CheckRedirect}
	for i := 0; i < 25; i++ {
		select {
		case <-ended:
			cancel()
			return errors.New("foreground share stopped")
		case <-time.After(150 * time.Millisecond):
		}
		res, err := probe.Get(s.URL + "/check")
		if err == nil {
			res.Body.Close()
			if res.StatusCode == 204 {
				h.share = s
				return nil
			}
		}
	}
	cancel()
	return errors.New("HTTPS verification failed")
}
