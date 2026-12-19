package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
)

func memory() (int, int) {
	b, _ := exec.Command("/usr/sbin/sysctl", "-n", "hw.memsize").Output()
	var total int
	fmt.Sscanf(string(b), "%d", &total)
	b, _ = exec.Command("/usr/bin/vm_stat").Output()
	var pages int
	for _, line := range strings.Split(string(b), "\n") {
		var n int
		if _, e := fmt.Sscanf(line, "Pages free: %d", &n); e == nil {
			pages += n
		}
		if _, e := fmt.Sscanf(line, "Pages inactive: %d", &n); e == nil {
			pages += n
		}
	}
	return total >> 20, (pages * os.Getpagesize()) >> 20
}
func engine() (string, error) {
	for _, p := range []string{"/opt/homebrew/bin/qemu-system-x86_64", "/usr/local/bin/qemu-system-x86_64"} {
		if s, e := os.Stat(p); e == nil && s.Mode().IsRegular() && s.Mode()&0111 != 0 {
			return p, nil
		}
	}
	return "", errors.New("This Mac needs an installed x86_64 QEMU with Cocoa. The offline tools are still available.")
}
func browser(url string) error { return exec.Command("/usr/bin/open", url).Run() }
func prepare(c *exec.Cmd)      {}
