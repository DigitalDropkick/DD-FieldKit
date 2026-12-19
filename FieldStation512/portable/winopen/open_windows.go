// Package winopen opens a browser through the host's normal file association.
package winopen

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"unsafe"
)

func dll(name string) *syscall.LazyDLL {
	return syscall.NewLazyDLL(filepath.Join(os.Getenv("SystemRoot"), "System32", name))
}
func Open(target string) error {
	name, e := syscall.UTF16PtrFromString(target)
	if e != nil {
		return e
	}
	result, _, _ := dll("shell32.dll").NewProc("ShellExecuteW").Call(0, 0, uintptr(unsafe.Pointer(name)), 0, 0, 1)
	if result <= 32 {
		return errors.New("Check the host default browser. You can open 0-START.html directly.")
	}
	return nil
}
func Alert(message string) {
	title, _ := syscall.UTF16PtrFromString("FieldStation")
	body, _ := syscall.UTF16PtrFromString(message)
	dll("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(body)), uintptr(unsafe.Pointer(title)), 0x30)
}
