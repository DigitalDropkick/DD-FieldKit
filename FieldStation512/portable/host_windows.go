package main

import (
	"digitaldropkick/portable/winopen"
	"os/exec"

	"syscall"
	"unsafe"
)

func memory() (int, int) {
	var m struct {
		Length, Load uint32
		Total, Free  uint64
		Other        [5]uint64
	}
	m.Length = uint32(unsafe.Sizeof(m))
	syscall.NewLazyDLL("kernel32.dll").NewProc("GlobalMemoryStatusEx").Call(uintptr(unsafe.Pointer(&m)))
	return int(m.Total >> 20), int(m.Free >> 20)
}
func engine() (string, error)  { return "tcg", nil }
func browser(url string) error { return winopen.Open(url) }
func alert(err error)          { winopen.Alert(err.Error()) }
func prepare(c *exec.Cmd)      { c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true} }
