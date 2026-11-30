#!/usr/bin/env bash
set -euo pipefail
DDK_KIT="$(cd -- "$(dirname -- "$0")" && pwd -P)"
DDK_DRIVE="$(dirname -- "$DDK_KIT")"
DDK_ARCH="$(uname -m)"
case "$DDK_ARCH" in aarch64) DDK_ARCH=arm64 ;; amd64) DDK_ARCH=x86_64 ;; esac
DDK_PYTHON=""
for DDK_CANDIDATE in "$DDK_KIT/runtime/linux-$DDK_ARCH/bin/python3" "$(command -v python3 || true)"; do
    if [[ -n "$DDK_CANDIDATE" && -x "$DDK_CANDIDATE" ]] && "$DDK_CANDIDATE" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
        DDK_PYTHON="$DDK_CANDIDATE"
        break
    fi
done
if [[ -z "$DDK_PYTHON" ]]; then
    printf '%s\n' 'Python 3.10+ is needed to open this launcher.' 'On your Ubuntu/Debian host, run SETUP-Linux.sh for preparation.' 'On an unfamiliar machine, install Python through its normal package manager or use a compatible prepared runtime.'
    exit 1
fi
exec "$DDK_PYTHON" "$DDK_KIT/app/fieldstation.py" --drive "$DDK_DRIVE" "$@"
