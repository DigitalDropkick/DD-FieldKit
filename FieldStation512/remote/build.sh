#!/usr/bin/env bash
# Write a standalone overlay in a new directory outside the repository.
set -euo pipefail
umask 077
out="$(realpath -m -- "$1")"
cd -- "$(dirname -- "$0")"
test ! -e "$out" && test ! -L "$out" || exit 1
export GOTOOLCHAIN=go1.26.4 CGO_ENABLED=0
go mod verify
go test -buildvcs=false -mod=readonly ./...
dest="$out/Tools/WiFi"
mkdir -p "$dest"
for family in linux windows darwin; do
  for arch in amd64 arm64; do
    suffix=''; flags='-s -w -buildid='
    if [[ $family = windows ]]; then suffix=.exe; flags+=' -H windowsgui'; fi
    GOOS=$family GOARCH=$arch go build -mod=readonly -trimpath -buildvcs=false -ldflags "$flags" -o "$dest/$family-$arch$suffix" .
  done
done
cp 1-START* "$out/"
sed 's/$/\r/' 1-START-Windows.cmd >"$out/1-START-Windows.cmd"
cp README.md "$dest/"
for mod in golang.org/x/net github.com/skip2/go-qrcode; do
  file="$(go list -mod=readonly -m -f '{{.Dir}}' "$mod")/LICENSE"
  printf '\n%s\n\n' "$mod" >>"$dest/LICENSES.txt"
  cat "$file" >>"$dest/LICENSES.txt"
done
cp "$(go env GOROOT)/LICENSE" "$dest/GO-LICENSE.txt"
(cd "$out" && sha256sum 1-START* Tools/WiFi/*)
