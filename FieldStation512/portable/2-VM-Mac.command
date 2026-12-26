#!/bin/sh
set -eu
cd -P -- "$(dirname -- "$0")"
case "$(uname -m)" in
  arm64) bin=Tools/VM-Chooser/darwin-arm64; expected=@darwin-arm64@ ;;
  x86_64) bin=Tools/VM-Chooser/darwin-amd64; expected=@darwin-amd64@ ;;
  *) echo 'Open 1-Tools-Mac.html for the offline library.'; exit 1 ;;
esac
printf '%s  %s\n' "$expected" "$bin" | /usr/bin/shasum -a 256 -c - >/dev/null
exec "./$bin" --drive "$PWD" "$@"
