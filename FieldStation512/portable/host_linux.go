package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
)

func memory() (int, int) {
	var total, free int
	b, _ := os.ReadFile("/proc/meminfo")
	for _, line := range strings.Split(string(b), "\n") {
		fmt.Sscanf(line, "MemTotal: %d", &total)
		fmt.Sscanf(line, "MemAvailable: %d", &free)
	}
	return total >> 10, free >> 10
}
func engine() (string, error) {
	if os.Getenv("DISPLAY") == "" {
		return "", errors.New("A graphical Linux desktop with X11 or XWayland is required.")
	}
	f, e := os.OpenFile("/dev/kvm", os.O_RDWR, 0)
	if e == nil {
		f.Close()
		return "kvm", nil
	}
	return "tcg", nil
}
func browser(url string) error { return exec.Command("/usr/bin/xdg-open", url).Run() }
func prepare(c *exec.Cmd)      {}
