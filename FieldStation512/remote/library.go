package main

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"io"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

//go:embed public.sha256
var manifest string

type library struct {
	root     *os.Root
	pin      map[string]string
	verify   sync.Mutex
	verified map[string]os.FileInfo
}

func newLibrary(drive string) (*library, error) {
	root, e := os.OpenRoot(drive)
	if e != nil {
		return nil, e
	}
	l := &library{root: root, pin: map[string]string{}, verified: map[string]os.FileInfo{}}
	for _, line := range strings.Split(strings.TrimSpace(manifest), "\n") {
		l.pin[line[66:]] = line[:64]
	}
	return l, nil
}

type reader struct {
	context.Context
	*os.File
}

func (r reader) Read(b []byte) (int, error) {
	if e := r.Err(); e != nil {
		return 0, e
	}
	return r.File.Read(b)
}

// Serve only exact published paths. Cache successful hashes for unchanged large media.
func (l *library) checked(ctx context.Context, name string) *os.File {
	expected, ok := l.pin[name]
	if !ok {
		return nil
	}
	p := filepath.FromSlash(name)
	for part := p; part != "."; part = filepath.Dir(part) {
		info, e := l.root.Lstat(part)
		if e != nil || info.Mode()&os.ModeSymlink != 0 {
			return nil
		}
	}
	f, e := l.root.Open(p)
	if e != nil {
		return nil
	}
	st, e := f.Stat()
	if e != nil || !st.Mode().IsRegular() {
		f.Close()
		return nil
	}
	l.verify.Lock()
	defer l.verify.Unlock()
	if old := l.verified[name]; old != nil && os.SameFile(old, st) && old.Size() == st.Size() && old.ModTime().Equal(st.ModTime()) {
		return f
	}
	hash := sha256.New()
	_, e = io.Copy(hash, struct{ io.Reader }{reader{ctx, f}})
	if e != nil || fmt.Sprintf("%x", hash.Sum(nil)) != expected {
		f.Close()
		return nil
	}
	if _, e = f.Seek(0, io.SeekStart); e != nil {
		f.Close()
		return nil
	}
	if st.Size() > 64<<20 {
		l.verified[name] = st
	}
	return f
}
func (l *library) send(ctx context.Context, w http.ResponseWriter, r *http.Request) {
	name := strings.TrimPrefix(r.URL.Path, "/kit/")
	if name == "My-Tools/INDEX.css" {
		w.Header().Set("Content-Type", "text/css")
		io.WriteString(w, "i{--ddk-filenames:DDK}")
		return
	}
	both, cancel := context.WithCancel(ctx)
	defer cancel()
	stop := context.AfterFunc(r.Context(), cancel)
	defer stop()
	f := l.checked(both, name)
	if f == nil {
		http.Error(w, "Unavailable here. Use the local drive for private or changed files.", 404)
		return
	}
	defer f.Close()
	if path.Ext(name) == ".html" && !strings.Contains(name, "/") {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
	} else {
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Content-Disposition", mime.FormatMediaType("attachment", map[string]string{"filename": path.Base(name)}))
	}
	http.ServeContent(w, r, path.Base(name), time.Time{}, reader{both, f})
}
