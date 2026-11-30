#!/usr/bin/env bash
set -euo pipefail
if [[ "$(uname -s)" != Darwin ]]; then printf '%s\n' 'Use START-Linux.sh on Linux; this launcher is for macOS.'; exit 1; fi
DDK_KIT="$(cd -- "$(dirname -- "$0")" && pwd -P)"
DDK_DRIVE="$(dirname -- "$DDK_KIT")"
DDK_ARCH="$(uname -m)"
DDK_PYTHON=""
for DDK_CANDIDATE in "$DDK_KIT/runtime/macos-$DDK_ARCH/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 /opt/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3 || true)"; do
    if [[ "$DDK_CANDIDATE" == /usr/bin/python3 ]] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
        continue
    fi
    if [[ -n "$DDK_CANDIDATE" && -x "$DDK_CANDIDATE" ]] && "$DDK_CANDIDATE" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
        DDK_PYTHON="$DDK_CANDIDATE"
        break
    fi
done
if [[ -z "$DDK_PYTHON" ]]; then
    printf '%s\n' 'Python 3.10+ is needed on this Mac.' 'With Homebrew already installed: brew install python3 qemu' 'Python: https://www.python.org/downloads/macos/' 'QEMU: https://www.qemu.org/download/' 'See README-Unix.md for the setup steps and Apple Silicon limitation.'
    if [[ -x /usr/bin/osascript ]]; then
        /usr/bin/osascript -e 'display alert "Fieldstation needs Python" message "Install Python 3.10 or newer and QEMU, then open START-Mac.command again. The instructions are in README-Unix.md. No VM has been started." as informational' >/dev/null 2>&1 || true
    fi
    exit 1
fi
exec "$DDK_PYTHON" "$DDK_KIT/app/fieldstation.py" --drive "$DDK_DRIVE" "$@"
