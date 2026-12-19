package main

import (
	"digitaldropkick/portable/winopen"
	"os"
	"path/filepath"
)

func main() {
	path, err := os.Executable()
	if err != nil {
		return
	}
	if err = winopen.Open(filepath.Join(filepath.Dir(path), "OPEN-TOOLS.html")); err != nil {
		winopen.Alert(err.Error())
	}
}
