package main

import (
	"context"
	"crypto/rand"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"

	"io/fs"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

//go:embed assets
var assets embed.FS

type status struct {
	Busy, CanPower, Failed bool
	Message                string
}
type app struct {
	mu      sync.Mutex
	drive   *drive
	state   status
	touched time.Time
	quit    chan struct{}
	power   chan struct{}
	closed  bool
}

func (a *app) run(q request) {
	err := a.drive.launch(q, func(message string) {
		a.mu.Lock()
		defer a.mu.Unlock()
		a.state.Message = message
		a.state.CanPower = !(runtime.GOOS == "windows" && q.Guest == "ubuntu")
	}, a.power)
	a.mu.Lock()
	defer a.mu.Unlock()
	a.touched = time.Now()
	a.state = status{Message: "Guest shut down. Close the picker, then eject the drive from the host."}
	if err != nil {
		a.state = status{Failed: true, Message: err.Error()}
	}
}
func (a *app) handler(host, token string) http.Handler {
	prefix := "/" + token + "/"
	content, _ := fs.Sub(assets, "assets")
	files := http.FileServerFS(content)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if r.Host != host || !strings.HasPrefix(r.URL.Path, prefix) {
			http.NotFound(w, r)
			return
		}
		item := strings.TrimPrefix(r.URL.Path, prefix)
		if r.Method == "GET" {
			switch item {
			case "", "app.js", "sky.css", "orbit.png", "horizon.jpg":
				if item == "" {
					item = "index.html"
				}
				r.URL.Path = "/" + item
				if item == "index.html" {
					r.URL.Path = "/"
				}
				files.ServeHTTP(w, r)
				return
			}
		}
		if r.Method != "POST" || r.Header.Get("Origin") != "http://"+host || r.Header.Get("Content-Type") != "application/json" {
			http.Error(w, "Denied", 403)
			return
		}
		a.mu.Lock()
		defer a.mu.Unlock()
		a.touched = time.Now()
		if a.closed {
			http.Error(w, "Closed", 410)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch item {
		case "limits":
			json.NewEncoder(w).Encode(limits())
			return
		case "status":
		case "start":
			if a.state.Busy {
				http.Error(w, "Already running", 409)
				return
			}
			var q request
			dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 512))
			dec.DisallowUnknownFields()
			if dec.Decode(&q) != nil || limits().validate(q) != nil {
				http.Error(w, "Check available resources", 400)
				return
			}
			a.state = status{Busy: true, Message: "Checking the drive and preparing the VM…"}
			a.power = make(chan struct{}, 1)
			go a.run(q)
		case "autolaunch":
			var q struct{ Action string }
			dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 256))
			dec.DisallowUnknownFields()
			if dec.Decode(&q) != nil {
				http.Error(w, "Check the auto-launch request", 400)
				return
			}
			reply := struct {
				Enabled bool   `json:"enabled"`
				Message string `json:"message"`
			}{}
			switch q.Action {
			case "status":
				reply.Enabled = autoLaunchEnabled(a.drive.path)
			case "install":
				if err := installAutoLaunch(a.drive.path); err != nil {
					reply.Message = err.Error()
				} else {
					reply.Enabled = true
				}
			case "remove":
				kit, _, err := driveProfile(a.drive.path)
				if err == nil {
					err = uninstallAutoLaunch(kit)
				}
				if err != nil {
					reply.Message = err.Error()
				}
			default:
				http.Error(w, "Check the auto-launch request", 400)
				return
			}
			json.NewEncoder(w).Encode(reply)
			return
		case "power":
			if !a.state.CanPower {
				http.Error(w, "Unavailable", 409)
				return
			}
			a.state.CanPower = false
			a.state.Message = "Shutdown requested. Check the VM window for a confirmation."
			a.power <- struct{}{}
		case "exit":
			if a.state.Busy {
				http.Error(w, "Still running", 409)
				return
			}
			a.closed = true
			close(a.quit)
		default:
			http.NotFound(w, r)
			return
		}
		json.NewEncoder(w).Encode(a.state)
	})
}
func chooser(d *drive) error {
	l, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		return errors.New("The local browser port could not open.")
	}
	defer l.Close()
	host := l.Addr().String()
	token := hex.EncodeToString(randBytes())
	a := &app{drive: d, touched: time.Now(), quit: make(chan struct{})}
	s := &http.Server{Handler: a.handler(host, token), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 20 * time.Second, MaxHeaderBytes: 16384}
	go s.Serve(l)
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		s.Shutdown(ctx)
	}()
	if e = browser("http://" + host + "/" + token + "/"); e != nil {
		return errors.New("Open a graphical desktop with a default browser.")
	}
	tick := time.NewTicker(3 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-a.quit:
			return nil
		case <-tick.C:
			a.mu.Lock()
			idle := !a.state.Busy && time.Since(a.touched) > 120*time.Second
			if idle {
				a.closed = true
			}
			a.mu.Unlock()
			if idle {
				return nil
			}
		}
	}
}
func randBytes() []byte { b := make([]byte, 24); rand.Read(b); return b }
func start() error {
	path, e := os.Executable()
	if e != nil {
		return e
	}
	args := os.Args[1:]
	driveRoot := ""
	if len(args) >= 2 && args[0] == "--drive" && filepath.IsAbs(args[1]) {
		driveRoot, args = args[1], args[2:]
	}
	switch {
	case len(args) == 1 && args[0] == "--watch":
		return watchDrives()
	case len(args) == 1 && args[0] == "--install-autolaunch":
		if driveRoot == "" {
			driveRoot = filepath.Dir(path)
		}
		return installAutoLaunch(driveRoot)
	case len(args) == 1 && args[0] == "--uninstall-autolaunch":
		return uninstallAutoLaunch("")
	}
	dir := filepath.Dir(path)
	if driveRoot != "" {
		dir = driveRoot
	} else if runtime.GOOS != "windows" {
		return errors.New("Use the VM launcher in the drive root.")
	}
	root, e := os.OpenRoot(dir)
	if e != nil {
		return errors.New("Cannot open the TUF.")
	}
	defer root.Close()
	d := &drive{path: dir, root: root}
	if len(args) == 0 {
		return chooser(d)
	}
	if runtime.GOOS == "linux" && len(args) == 4 && args[0] == "--ubuntu" {
		kernel, _ := os.ReadFile("/proc/sys/kernel/osrelease")
		if !strings.Contains(strings.ToLower(string(kernel)), "wsl2") {
			return errors.New("Ubuntu on Windows needs WSL 2.")
		}
		m, _ := strconv.Atoi(args[1])
		n, _ := strconv.Atoi(args[2])
		net, e := strconv.ParseBool(args[3])
		if e != nil {
			return e
		}
		return d.launch(request{"ubuntu", m, n, net}, func(string) {}, nil)
	}
	return errors.New("Use the VM launcher in the drive root.")
}
func main() {
	if err := start(); err != nil {
		alert(err)
		os.Exit(1)
	}
}
