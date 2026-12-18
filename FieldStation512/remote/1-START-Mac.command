#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$(uname -m)" in
  arm64|aarch64) arch=arm64 ;;
  x86_64|amd64) arch=amd64 ;;
  *) echo 'Open OPEN-TOOLS.html for the offline library.'; exit 1 ;;
esac
exec "./Tools/WiFi/darwin-$arch"
