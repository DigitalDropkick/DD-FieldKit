# Optional portable runtimes

No interpreter or QEMU binaries are bundled with this source kit.

## Current TPM/SMM Fieldstation on Linux

The v0.3 portable-libvirt guest uses Acer’s compatible native session stack or
an explicitly prepared Linux container runtime. The layout below is for other
direct-QEMU guests and does not substitute for that runtime.

`tools/prepare_container_runtime.py` builds/verifies the isolated runtime and
writes `~/.local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json` on the
host. It needs an installed accessible native Docker engine and KVM. The pinned
official Ubuntu image receives the required packages; host packages are not
upgraded. Flux has already passed preparation, so do not rebuild its image for
v0.3 enrollment. Use `SETUP-Linux.sh --container-host` after source conversion
and the first portable-state Acer boot/shutdown have been verified.

## Other compatible direct-QEMU profiles

For a manual launch without host-installed runtimes, deliberately populate the matching directories from trusted distributions. Keep libraries, firmware, and licensing files together; a lone executable is insufficient.

| Platform | Python | QEMU |
|---|---|---|
| Windows x64 | `windows-x86_64/python/python.exe` | `windows-x86_64/qemu/qemu-system-x86_64.exe` |
| Linux x64 | `linux-x86_64/bin/python3` | `linux-x86_64/bin/qemu-system-x86_64` |
| Linux ARM64 | `linux-arm64/bin/python3` | `linux-arm64/bin/qemu-system-x86_64` |
| Intel Mac | `macos-x86_64/bin/python3` | `macos-x86_64/bin/qemu-system-x86_64` |
| Apple Silicon | `macos-arm64/bin/python3` | `macos-arm64/bin/qemu-system-x86_64` |

Linux/macOS dynamic libraries and executable mount permissions still apply. A directory layout alone does not establish binary portability. Use installed, compatible runtimes for the first deployment on your daily drivers.

Windows embedded Python preparation and complete QEMU directory-copy instructions are in `README-Windows.md`. Windows host setup can copy these complete portable runtimes into user-local storage. The Unix host helper requires a locally installed interpreter and QEMU so it can work while the drive is disconnected.

Official distribution sources:

- https://www.python.org/downloads/windows/
- https://docs.python.org/3/using/windows.html#the-embeddable-package
- https://www.qemu.org/download/

The existing guest is x86_64. ARM host runtimes still use `qemu-system-x86_64` to emulate that guest, with the slower software-emulation mode explicitly selected in the UI.
