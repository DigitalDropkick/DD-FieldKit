package main

import (
	"context"
	"encoding/json"
	"io"
	"io/fs"
	"net"
	"net/http"
	"os"
	"strings"
	"time"

	"golang.org/x/net/websocket"
)

func modules(w http.ResponseWriter, r *http.Request) {
	n := strings.TrimPrefix(r.URL.Path, "/novnc/")
	if !fs.ValidPath(n) || !strings.HasSuffix(n, ".js") || !(strings.HasPrefix(n, "core/") || strings.HasPrefix(n, "vendor/pako/")) {
		deny(w)
		return
	}
	b, e := os.ReadFile("/usr/share/novnc/" + n)
	if e != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", "text/javascript")
	w.Write(b)
}
func (h *host) command(w http.ResponseWriter, path string, a action) {
	fail := func() { http.Error(w, "Check the host picker for readiness or resource limits.", 409) }
	conn, e := net.DialTimeout("unix", h.bridge, 2*time.Second)
	if e != nil {
		fail()
		return
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(90 * time.Second))
	var result map[string]any
	if json.NewEncoder(conn).Encode(struct {
		Op string
		action
	}{path, a}) != nil || json.NewDecoder(io.LimitReader(conn, 4096)).Decode(&result) != nil || result["ok"] != true {
		fail()
		return
	}
	reply(w, result)
}
func (h *host) display(ctx context.Context, w http.ResponseWriter, r *http.Request) {
	handler := websocket.Handler(func(ws *websocket.Conn) {
		defer ws.Close()
		if ctx.Err() != nil {
			return
		}
		c, e := net.DialTimeout("unix", h.bridge, 3*time.Second)
		if e != nil {
			return
		}
		defer c.Close()
		stop := context.AfterFunc(ctx, func() { c.Close(); ws.SetDeadline(time.Now()); ws.Close() })
		defer stop()
		c.SetDeadline(time.Now().Add(8 * time.Second))
		if _, e = io.WriteString(c, "{\"Op\":\"/screen\"}\n"); e != nil {
			return
		}
		c.SetDeadline(time.Time{})
		ws.PayloadType = websocket.BinaryFrame
		ws.MaxPayloadBytes = 1 << 20
		go func() { io.Copy(ws, c); ws.SetDeadline(time.Now()); ws.Close() }()
		for {
			var payload []byte
			if e := websocket.Message.Receive(ws, &payload); e != nil || ctx.Err() != nil {
				return
			}
			if _, e := c.Write(payload); e != nil {
				return
			}
		}
	})
	handler.ServeHTTP(w, r)
}
