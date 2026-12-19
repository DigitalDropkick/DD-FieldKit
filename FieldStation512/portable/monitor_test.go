package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"os/exec"
	"testing"
	"time"
)

// The child acts like a QMP server. A clean process exit after a host
// window close must not release the same drive lock as a guest shutdown.
func TestMonitor(t *testing.T) {
	if kind := os.Getenv("DDK_TEST_QMP"); kind != "" {
		r := bufio.NewScanner(os.Stdin)
		fmt.Println(`{"QMP":{"version":{}}}`)
		if !r.Scan() || r.Text() != `{"execute":"qmp_capabilities","id":1}` {
			os.Exit(2)
		}
		fmt.Println(`{"return":{},"id":1}`)
		if !r.Scan() || r.Text() != `{"execute":"cont"}` {
			os.Exit(3)
		}
		fmt.Println(`{"event":"RESUME"}`)
		if !r.Scan() || r.Text() != `{"execute":"system_powerdown"}` {
			os.Exit(4)
		}
		if kind == "guest" {
			fmt.Println(`{"event":"SHUTDOWN","data":{"guest":true,"reason":"guest-shutdown"}}`)
		} else {
			fmt.Println(`{"event":"SHUTDOWN","data":{"guest":false,"reason":"host-ui"}}`)
		}
		os.Exit(0)
	}
	for _, kind := range []string{"guest", "host"} {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		c := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestMonitor$")
		c.Env = append(os.Environ(), "DDK_TEST_QMP="+kind)
		power := make(chan struct{}, 1)
		active := false
		clean, e := supervise(c, func(string) { active = true; power <- struct{}{} }, power)
		cancel()
		if !active || e != nil || clean != (kind == "guest") || !c.ProcessState.Success() {
			t.Fatal(kind, active, e, clean)
		}
	}
}
