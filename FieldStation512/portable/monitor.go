package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"os/exec"
	"strings"
)

type limitedText struct{ strings.Builder }

func (s *limitedText) Write(p []byte) (int, error) {
	if s.Len() < 8192 {
		s.Builder.Write(p)
	}
	return len(p), nil
}

// Only the guest's own POWERDOWN completion releases a running disk. A
// request for power, a window close, or exit code zero alone is insufficient.
func supervise(c *exec.Cmd, report func(string), power <-chan struct{}) (bool, error) {
	startErr := errors.New("Cannot start QEMU. Check host execution policy, graphical support and available memory.")
	out, e := c.StdoutPipe()
	if e != nil {
		return true, startErr
	}
	in, e := c.StdinPipe()
	if e != nil {
		return true, startErr
	}
	var diag limitedText
	c.Stderr = &diag
	if e = c.Start(); e != nil {
		return true, startErr
	}
	started, shutdown := false, false
	done := make(chan struct{})
	defer close(done)
	scanner := bufio.NewScanner(out)
	for scanner.Scan() {
		var m struct {
			QMP   json.RawMessage
			ID    int
			Error json.RawMessage
			Event string
			Data  struct {
				Guest  bool
				Reason string
			}
		}
		if json.Unmarshal(scanner.Bytes(), &m) != nil {
			continue
		}
		if m.QMP != nil {
			// Windows stdio can lose a pipelined command before the QMP
			// handshake completes. Wait for its matching reply.
			io.WriteString(in, "{\"execute\":\"qmp_capabilities\",\"id\":1}\n")
		}
		if m.ID == 1 && m.Error == nil && !started {
			io.WriteString(in, "{\"execute\":\"cont\"}\n")
		}
		if m.Event == "RESUME" && !started {
			started = true
			report("VM window open. Shut down inside the guest before ejecting the TUF.")
			go func() {
				select {
				case <-power:
					io.WriteString(in, "{\"execute\":\"system_powerdown\"}\n")
				case <-done:
				}
			}()
		}
		if m.Event == "SHUTDOWN" && m.Data.Guest && (m.Data.Reason == "guest-shutdown" || m.Data.Reason == "guest-reset") {
			shutdown = true
		}
	}
	e = c.Wait()
	if !started && e != nil && diag.Len() > 0 {
		if strings.Contains(diag.String(), "KVM") {
			return true, errors.New("KVM is unavailable. Check hardware virtualization permissions.")
		}
		return true, startErr
	}
	return shutdown && e == nil, nil
}
