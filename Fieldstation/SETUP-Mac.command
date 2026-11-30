#!/usr/bin/env bash
set -eo pipefail
DDK_KIT="$(cd -- "$(dirname -- "$0")" && pwd -P)"
DDK_DRIVE="$(dirname -- "$DDK_KIT")"
DDK_INSTALL_DEPS=0
DDK_HOST_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --install-dependencies) DDK_INSTALL_DEPS=1; shift ;;
        --no-start|--uninstall) DDK_HOST_ARGS+=("$1"); shift ;;
        --kit-id|--qemu)
            [[ $# -ge 2 ]] || { printf 'Missing value for %s\n' "$1"; exit 2; }
            DDK_HOST_ARGS+=("$1" "$2"); shift 2 ;;
        --help|-h)
            printf '%s\n' 'Usage: bash SETUP-Mac.command [--install-dependencies] [--no-start]' '       bash SETUP-Mac.command --uninstall [--kit-id UUID]' '--install-dependencies uses an existing Homebrew installation; it does not install Homebrew.' 'The existing VM must first be imported on Acer. Run as your desktop user, without sudo.'
            exit 0 ;;
        *) printf 'Unknown argument: %s\n' "$1"; exit 2 ;;
    esac
done
if [[ "$(uname -s)" != Darwin ]]; then printf '%s\n' 'This setup is for macOS.'; exit 1; fi
if [[ "$(id -u)" == 0 ]]; then printf '%s\n' 'Run this as your normal desktop user, without sudo.'; exit 1; fi
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"
if [[ "$DDK_INSTALL_DEPS" == 1 ]]; then
    if ! command -v brew >/dev/null 2>&1; then
        printf '%s\n' 'Homebrew is not installed. Review its official setup at https://brew.sh/ or use Python.org and MacPorts.' 'No software was installed by this script.'
        exit 1
    fi
    brew install python3 qemu
fi
DDK_PYTHON=""
for DDK_CANDIDATE in /opt/homebrew/bin/python3 /usr/local/bin/python3 /opt/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3 || true)"; do
    if [[ "$DDK_CANDIDATE" == /usr/bin/python3 ]] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then continue; fi
    if [[ -n "$DDK_CANDIDATE" && -x "$DDK_CANDIDATE" ]] && "$DDK_CANDIDATE" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
        DDK_PYTHON="$DDK_CANDIDATE"
        break
    fi
done
if [[ -z "$DDK_PYTHON" ]]; then
    printf '%s\n' 'A host-installed Python 3.10+ is needed.' 'With Homebrew already installed, rerun: bash SETUP-Mac.command --install-dependencies' 'Or see https://www.python.org/downloads/macos/ and README-Unix.md.'
    exit 1
fi
if [[ "$(uname -m)" == arm64 ]]; then
    printf '%s\n' 'This Mac uses Apple Silicon. The existing x86_64 fieldstation requires slower software emulation.' 'The launcher will require an explicit emulation choice before starting it.'
fi
exec "$DDK_PYTHON" "$DDK_KIT/tools/install_host_unix.py" --kit "$DDK_KIT" --drive "$DDK_DRIVE" "${DDK_HOST_ARGS[@]}"
