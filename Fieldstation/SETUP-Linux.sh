#!/usr/bin/env bash
set -euo pipefail
DDK_KIT="$(cd -- "$(dirname -- "$0")" && pwd -P)"
DDK_DRIVE="$(dirname -- "$DDK_KIT")"
DDK_INSTALL_DEPS=0
DDK_UNINSTALL=0
DDK_LIBVIRT_HOST=0
DDK_OVERWRITE_CONFIG=0
DDK_PORTABLE_SOURCE=0
DDK_CONTAINER_HOST=0
DDK_IMPORT_ARGS=()
DDK_HOST_ARGS=()
DDK_PORTABLE_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --install-dependencies) DDK_INSTALL_DEPS=1; shift ;;
        --libvirt-host) DDK_LIBVIRT_HOST=1; shift ;;
        --portable-source) DDK_PORTABLE_SOURCE=1; shift ;;
        --container-host) DDK_CONTAINER_HOST=1; shift ;;
        --overwrite-config) DDK_OVERWRITE_CONFIG=1; DDK_IMPORT_ARGS+=("$1"); shift ;;
        --uninstall) DDK_UNINSTALL=1; DDK_HOST_ARGS+=("$1"); shift ;;
        --no-start) DDK_HOST_ARGS+=("$1"); DDK_PORTABLE_ARGS+=("$1"); shift ;;
        --domain|--connection|--image-relative)
            [[ $# -ge 2 ]] || { printf 'Missing value for %s\n' "$1"; exit 2; }
            DDK_IMPORT_ARGS+=("$1" "$2"); shift 2 ;;
        --kit-id|--qemu)
            [[ $# -ge 2 ]] || { printf 'Missing value for %s\n' "$1"; exit 2; }
            DDK_HOST_ARGS+=("$1" "$2"); shift 2 ;;
        --help|-h)
            printf '%s\n' 'Usage: bash SETUP-Linux.sh [--install-dependencies] [--no-start]' '       bash SETUP-Linux.sh --libvirt-host [--overwrite-config]' '       bash SETUP-Linux.sh --uninstall [--kit-id UUID]' '--libvirt-host preserves the existing user-session VM, including host-local TPM and UEFI state.' 'The setup imports an existing stopped VM if needed, then installs your login prompt.' 'It never formats the drive or changes Tailscale. Run as your desktop user, without sudo.'
            printf '%s\n' '       bash SETUP-Linux.sh --portable-source [--no-start]' '       bash SETUP-Linux.sh --container-host [--no-start]' '--portable-source exports the stopped original VM state and updates its storage references on Acer.' '--container-host enrolls a previously prepared local container runtime, such as Flux.'
            exit 0 ;;
        *) printf 'Unknown argument: %s\n' "$1"; exit 2 ;;
    esac
done
if [[ "$(id -u)" == 0 ]]; then
    printf '%s\n' 'Run SETUP-Linux.sh as your desktop user, without sudo. Only package installation uses sudo.'
    exit 1
fi
if [[ "$DDK_PORTABLE_SOURCE" == 1 || "$DDK_CONTAINER_HOST" == 1 ]]; then
    if [[ "$DDK_PORTABLE_SOURCE" == 1 && "$DDK_CONTAINER_HOST" == 1 ]] ||
       [[ "$DDK_UNINSTALL" == 1 || "$DDK_OVERWRITE_CONFIG" == 1 || "$DDK_LIBVIRT_HOST" == 1 || "$DDK_INSTALL_DEPS" == 1 || ${#DDK_IMPORT_ARGS[@]} -ne 0 ]]; then
        printf '%s\n' 'Choose one portable preparation mode without legacy import/package-install flags.'
        exit 2
    fi
    if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
        printf '%s\n' 'Python 3.10+ is required on this prepared Linux host.'
        exit 1
    fi
    if [[ "$DDK_PORTABLE_SOURCE" == 1 ]]; then
        exec python3 "$DDK_KIT/tools/export_portable.py" --drive "$DDK_DRIVE" "${DDK_PORTABLE_ARGS[@]}"
    else
        exec python3 "$DDK_KIT/tools/enroll_container_host.py" --drive "$DDK_DRIVE" "${DDK_PORTABLE_ARGS[@]}"
    fi
fi
DDK_NATIVE_PROFILE="$DDK_LIBVIRT_HOST"
if [[ -f "$DDK_KIT/fieldstation.json" ]] && command -v python3 >/dev/null 2>&1; then
    if python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["vm"].get("backend") in ("libvirt", "portable-libvirt") else 1)' "$DDK_KIT/fieldstation.json" 2>/dev/null; then
        DDK_NATIVE_PROFILE=1
    fi
fi
DDK_MISSING=0
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then DDK_MISSING=1; fi
if [[ "$DDK_UNINSTALL" == 0 ]]; then
    DDK_REQUIRED_COMMANDS=(qemu-img)
    if [[ "$DDK_NATIVE_PROFILE" == 0 ]]; then DDK_REQUIRED_COMMANDS+=(qemu-system-x86_64); fi
    for DDK_COMMAND in "${DDK_REQUIRED_COMMANDS[@]}"; do
        if ! command -v "$DDK_COMMAND" >/dev/null 2>&1; then DDK_MISSING=1; fi
    done
    if [[ ! -f "$DDK_KIT/fieldstation.json" || "$DDK_NATIVE_PROFILE" == 1 ]] && ! command -v virsh >/dev/null 2>&1; then DDK_MISSING=1; fi
    if [[ "$DDK_NATIVE_PROFILE" == 1 ]] && ! command -v virt-viewer >/dev/null 2>&1; then
        printf '%s\n' 'virt-viewer is unavailable; the native backend can still run in background mode.' 'Use --install-dependencies to add the desktop viewer as well.'
    fi
fi
if [[ "$DDK_MISSING" == 1 && "$DDK_INSTALL_DEPS" == 0 ]]; then
    printf '%s\n' 'Some prerequisites are missing.'
    if [[ "$DDK_NATIVE_PROFILE" == 1 ]]; then
        printf '%s\n' 'Native libvirt preparation installs python3, qemu-utils, libvirt-clients, and virt-viewer. It reuses the existing hypervisor.'
    else
        printf '%s\n' 'Portable QEMU preparation installs python3, qemu-system-x86, qemu-system-gui, qemu-utils, and libvirt-clients.'
    fi
    if [[ -t 0 ]]; then
        read -r -p 'Install those host packages now? [y/N] ' DDK_REPLY
        case "$DDK_REPLY" in y|Y|yes|YES) DDK_INSTALL_DEPS=1 ;; esac
    fi
    if [[ "$DDK_INSTALL_DEPS" == 0 ]]; then
        printf '%s\n' 'No host packages were changed. Run again with --install-dependencies, or install the prerequisites yourself.'
        exit 1
    fi
fi
if [[ "$DDK_INSTALL_DEPS" == 1 ]]; then
    if [[ -r /etc/os-release ]]; then . /etc/os-release; fi
    case " ${ID:-} ${ID_LIKE:-} " in
        *" ubuntu "*|*" debian "*) ;;
        *) printf '%s\n' 'Automatic package setup is limited to Ubuntu/Debian. Use your distro package manager, then run setup again.'; exit 1 ;;
    esac
    command -v sudo >/dev/null 2>&1 || { printf '%s\n' 'sudo is unavailable; ask the host administrator to install the listed packages.'; exit 1; }
    sudo apt-get update
    if [[ "$DDK_NATIVE_PROFILE" == 1 ]]; then
        sudo apt-get install -y python3 qemu-utils libvirt-clients virt-viewer
    else
        sudo apt-get install -y python3 qemu-system-x86 qemu-system-gui qemu-utils libvirt-clients
    fi
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    printf '%s\n' 'Python 3.10+ is still unavailable. No prompt was installed.'
    exit 1
fi
if [[ "$DDK_UNINSTALL" == 0 ]]; then
    if [[ ! -f "$DDK_KIT/fieldstation.json" || "$DDK_OVERWRITE_CONFIG" == 1 ]]; then
        printf '%s\n' 'Importing the existing VM configuration. The VM must be fully shut off.'
        if [[ "$DDK_LIBVIRT_HOST" == 1 ]]; then
            python3 "$DDK_KIT/tools/import_libvirt_host.py" --drive "$DDK_DRIVE" "${DDK_IMPORT_ARGS[@]}"
        else
            python3 "$DDK_KIT/tools/import_existing_vm.py" --drive "$DDK_DRIVE" "${DDK_IMPORT_ARGS[@]}"
        fi
    elif [[ "$DDK_LIBVIRT_HOST" == 1 ]]; then
        if ! python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["vm"].get("backend") == "libvirt" else 1)' "$DDK_KIT/fieldstation.json"; then
            printf '%s\n' 'A different backend is already configured. Review it first, then explicitly upgrade the same VM with --libvirt-host --overwrite-config.'
            exit 1
        fi
    fi
fi
python3 "$DDK_KIT/tools/install_host_unix.py" --kit "$DDK_KIT" --drive "$DDK_DRIVE" "${DDK_HOST_ARGS[@]}"
if [[ "$DDK_UNINSTALL" == 0 ]]; then
    if [[ -e /dev/kvm && ( ! -r /dev/kvm || ! -w /dev/kvm ) ]]; then
        printf '%s\n' 'The prompt is installed, but this login does not have access to /dev/kvm.' 'See the KVM section of README-Unix.md; after changing group membership, sign out and back in.'
    elif [[ ! -e /dev/kvm ]]; then
        printf '%s\n' 'The prompt is installed, but /dev/kvm is absent. The launcher will report acceleration unavailable; check firmware virtualization/KVM support.'
    fi
fi
