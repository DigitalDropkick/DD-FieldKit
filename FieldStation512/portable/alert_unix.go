//go:build !windows

package main

import (
	"fmt"
	"os"
)

func alert(e error) { fmt.Fprintln(os.Stderr, e) }
