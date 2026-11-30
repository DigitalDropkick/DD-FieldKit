# Linux and macOS setup

## Existing Fieldstation: Acer and Flux

Use the main README’s v0.3 workflow for this existing Secure Boot / TPM guest. The launcher uses Python 3.10+ and your browser; it needs no pip packages or Tk.

| Action | Machine/account | Command from the drive’s Fieldstation directory |
| --- | --- | --- |
| Move existing TPM/UEFI state onto the drive | Acer-U26 / astro, VM shut off | `bash ./SETUP-Linux.sh --portable-source` |
| Enroll the prepared isolated runtime | flux-SER9 / flux, VM shut off | `bash ./SETUP-Linux.sh --container-host` |
| Update an already enrolled local helper | That enrolled desktop account | `bash ./SETUP-Linux.sh` |
| Open the picker manually | That enrolled desktop account | `bash ./START-Linux.sh` |
| Remove the insertion helper | That enrolled desktop account | `bash ./SETUP-Linux.sh --uninstall` |

Run without `sudo`. Source conversion changes the original Acer domain’s storage references after a disposable TPM test. Container enrollment selects the existing guest/state; it does not create another guest or boot it. Keep the drive connected throughout.

A suspended or managed-saved VM must be resumed and shut down normally first. Source setup requires libvirt guest autostart disabled; the insertion prompt is separate. If blocked, setup prints the exact `virsh autostart ... --disable` command. Do not repeat the v0.2 import or restore the missing `/mnt/fieldstation` alias: the exporter recognizes the disk provenance pinned by the working setup and writes the canonical drive path.

### Source conversion and recovery

The exporter requires the observed upstream QEMU 10.2, libvirt 12.0, swtpm 0.10.1 and libtpms 0.10.2 families, including compatible distribution revisions. It preserves firmware bytes, NVRAM, SMM, existing TPM state, the PCI/device graph, UUID and MAC.

The initial disposable TPM test runs on the external filesystem twice, proves persistent writes and stable public identities, and verifies the original bytes remained unchanged. A permissions, locking or AppArmor failure stops before changing the source definition. Retain the JSON error and log tail. Any AppArmor adjustment should follow the actual denial and use a narrowly scoped local rule; setup does not rewrite or disable the policy.

Backups live privately on Acer under `~/.local/share/ddk-fieldstation/<kit-id>/source-exports/`. Before publishing the new configuration, rollback requires proof that the VM stayed off and both old and portable state remained unchanged. Uncertainty retains the copied state and drive lock. After publication, rerunning `--portable-source` finishes enrollment against current portable state; it never restores old TPM/NVRAM.

After conversion, verify Acer boot/shutdown, then Flux, then Acer again. Do not use v0.2 code against the converted configuration.

### Flux runtime

Flux’s runtime preparation has passed on hardware. Its record is:

```text
/home/flux/.local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json
```

`--container-host` checks that record and the immutable image. A read-only native session inventory prevents enrollment over a matching libvirt domain. It probes a disposable copy of the actual TPM on the drive, then installs the prompt. The guest launch uses the prepared container without replacing Ubuntu 24.04’s installed virtualization packages.

`virt-viewer` supplies `remote-viewer` for the console; background mode works without that viewer. The runtime uses the local native engine at `unix:///var/run/docker.sock`, enrolled UID/GID and numeric KVM group. Remote Docker engines, Docker Desktop, rootless engines and user-namespace remapping are not supported by this preparation.

The guest supervisor stays alive independently of the browser/host launcher. A local `container-session.json` records its identity and control directory. Reopening the picker can reconnect to that container. A stopped container without proof of clean guest shutdown retains the lock; domain disappearance alone is insufficient.

### Another Linux host

`tools/prepare_container_runtime.py` is the same preparation script already used on Flux. It checks local Docker/KVM, builds the pinned runtime and runs disk-free KVM/SMM, libvirt and disposable TPM tests. Internet is needed for package downloads/build. It does not install Docker, receive the guest disk or register the insertion helper.

After establishing prerequisites on another suitable Linux x86_64 host:

```bash
python3 ./tools/prepare_container_runtime.py
```

Only after that passes and source conversion is complete, use `--container-host`. Host KVM permissions and filesystem/security policy still must pass. This is not universal support for every distribution or managed machine.

## KVM access

When needed, inspect permissions and groups:

```bash
ls -l /dev/kvm
id
```

If the device belongs to `kvm` and the desktop user lacks access, the usual Ubuntu administrator action is:

```bash
sudo usermod -aG kvm "$(id -un)"
```

Sign out and back in afterward. Setup does not change device permissions. If `/dev/kvm` is absent, check firmware virtualization and kernel KVM support. Flux access has already been verified; do not repeat that preparation without a changed condition.

## Local helper files

Linux application/binding: `~/.local/share/ddk-fieldstation/<kit-id>/`.

Logs: `~/.local/state/ddk-fieldstation/<kit-id>/` and container launch logs under the local application’s `containers/run-*/status/`.

Login entry: `~/.config/autostart/ddk-fieldstation-<kit-id>.desktop`.

The helper operates while signed into the desktop, running locally installed code and treating the drive’s profile as validated data. Enrollment pins the profile/storage layout. Review and reenroll explicitly if those approved settings change. Closing a browser tab does not shut down the guest.

Append `--no-start` to install the helper for next login without starting it now. Uninstall removes this kit’s login entry/binding, retains logs/application and guest state, and leaves a running guest alone.

## Previous v0.2 Acer mode

`bash ./SETUP-Linux.sh --libvirt-host` still imports a supported session domain for its original host/account, retaining host-local TPM/NVRAM. This is the earlier Acer mode, not the v0.3 migration command. Do not apply `--libvirt-host --overwrite-config` to an already converted portable profile.

## Generic direct-QEMU guests

The original importer remains for other guests with supported standalone raw storage and BIOS or non-Secure-Boot UEFI. It rejects devices/security requirements it cannot preserve. See `IMPORTER.md`.

For those guests, `SETUP-Linux.sh` imports a stopped guest when configuration is absent and installs the local helper. `--install-dependencies` uses normal sudo authentication for Ubuntu/Debian packages `python3 qemu-system-x86 qemu-system-gui qemu-utils libvirt-clients`; native helper dependencies use `python3 qemu-utils libvirt-clients virt-viewer`. Do not use this generic path to bypass Fieldstation’s TPM/SMM requirements.

A compatible direct-QEMU profile can use deliberately supplied runtime directories with `START-Linux.sh`. This source kit contains no Python/QEMU binaries. Machine type, library compatibility, mount policy and KVM permissions still matter.

## macOS

**There is no macOS backend for the current portable TPM/SMM Fieldstation.** This release rejects its Linux `portable-libvirt` profile. Native HVF lacks required SMM. TCG with compatible swtpm may be possible later; the existing Mac launcher does not implement that path.

For a different compatible direct-QEMU guest only, `START-Mac.command` opens the picker and `SETUP-Mac.command` installs a per-user LaunchAgent. If Homebrew is already installed, `SETUP-Mac.command --install-dependencies` runs `brew install python3 qemu`; it does not install Homebrew or bypass security controls. Apple Silicon requires explicitly selected slower software emulation for this x86_64 architecture.

Mac application: `~/Library/Application Support/DDK Fieldstation/<kit-id>/`; logs: `~/Library/Logs/DDK Fieldstation/<kit-id>/`; agent: `~/Library/LaunchAgents/com.digitaldropkick.fieldstation.<kit-id>.plist`. These generic paths do not imply support for this preserved TPM guest.

## Official references

- libvirt domain XML: https://libvirt.org/formatdomain.html
- libvirt sessions: https://libvirt.org/daemons.html
- Docker options: https://docs.docker.com/engine/containers/run/
- Ubuntu AppArmor: https://ubuntu.com/server/docs/security-apparmor/
- QEMU packages: https://www.qemu.org/download/
- XDG startup: https://specifications.freedesktop.org/autostart/latest/
- Apple LaunchAgents: https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html
