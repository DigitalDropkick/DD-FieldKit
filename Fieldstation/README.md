# DDK Fieldstation 0.3.1

This release moves the existing Acer VM’s TPM and UEFI state onto the Ventoy drive through a guarded source conversion, and adds a launcher for Flux’s prepared Linux container runtime. The same raw disk, VM UUID, network MAC, TPM identity and UEFI variable store travel together. The browser still asks for RAM, CPU count and desktop/background mode before starting the guest.

**Deployment status:** on November 29, the user verified Acer's portable conversion, a real guest boot using the drive's TPM/UEFI state, guest SSH over Tailscale, normal shutdown, and release of the drive lock. Acer's insertion prompt had already been verified with v0.2. Flux's isolated runtime passed its real KVM, `pc-q35-10.2`, SMM, libvirt-session and disposable TPM tests. Flux enrollment, its first actual guest boot/shutdown, its insertion prompt, and the return trip to Acer still need real-host verification.

**0.3.1 correction:** first-time container-host enrollment now stages disposable probe code in a separate private `enrollment-probes` directory. In 0.3.0, the probe created a directory inside the future host installation, which made the installer reject it for lacking an ownership record. Actual VM launches continue using their enrolled kit directory. A targeted backport of this one-line correction to an existing 0.3.0 drive still reports version 0.3.0.

`tools/backport_flux_enrollment_fix.py` is the narrowly scoped repair for the original, published 0.3.0 kit on Acer-U26. It verifies the expected code and manifest, backs them up on Acer, and changes only the enrollment line and its checksum entry. It requires this guest to be shut off with its launcher lock released. Use the complete 0.3.1 archive for later installations; it already contains the correction and does not need the backport.

## What changes

- `--portable-source` runs on the original Acer account. It copies the existing small TPM/firmware files, tests a disposable copy on the drive, and updates the existing persistent domain to use verified drive paths. It preserves the domain name and UUID. It does not boot the guest or copy the 120 GB disk.
- Acer keeps using its installed user-session libvirt. Flux uses its prepared QEMU 10.2 / libvirt 12.0 / swtpm 0.10.1 / libtpms 0.10.2 image, independently of Ubuntu 24.04’s host virtualization packages.
- Both launch paths use live TPM and NVRAM files on the drive. There is no final state-copy-back operation that could leave the newest state on another host.
- Missing TPM/NVRAM, altered firmware or an unapproved profile stop startup. No replacement TPM is manufactured and the variable store is never reset.
- Local host enrollment pins the VM identity, firmware/profile hashes and state paths. Automatic insertions run locally installed application code, treating the removable profile as data.

The update archive contains code, documentation and tests. It contains no operational `fieldstation.json`, disk, credentials, TPM or NVRAM. Extract it over the existing `Fieldstation` folder, retaining that folder’s configuration and `state` directory.

## 1. Convert the source on Acer-U26

Use **astro**, without `sudo`, with the drive mounted at `/run/media/astro/Ventoy`. Fully shut down `DDK-FieldStation` first. Close the old resource-picker page during the update.

After extracting this release into `/run/media/astro/Ventoy`, run:

```bash
bash "/run/media/astro/Ventoy/Fieldstation/SETUP-Linux.sh" --portable-source
```

Setup checks the original host/user, inactive definition, runtime versions, disk identity, disabled guest autostart and absence of managed saved state. It holds the TPM locks during conversion. Original XML, configuration and small state files are backed up privately under `~/.local/share/ddk-fieldstation/<kit-id>/source-exports/`.

Before changing the domain, setup opens a disposable copy of the existing TPM twice on the external filesystem, verifies persistent writes and compares persistent public identities. The original TPM remains unchanged by this test. A filesystem or AppArmor denial stops conversion and prints the failure. Setup does not relax security policy; retain the error output for troubleshooting.

On success, the authoritative small state files are under:

```text
Fieldstation/state/portable-38820cc9-5b2c-4e88-a051-8e17e44d4297/
```

Setup installs the updated Acer helper. The popup offers to start; setup itself does not boot the guest. Verify a normal Acer boot, expected guest data and Tailscale connectivity, then shut down normally. Wait for shutdown verification before ejecting.

**After any portable boot, the old home-directory TPM/NVRAM are historical backups. Do not restore those old files alongside the newer guest disk.** A schema-2 setup retry validates the current drive state and finishes helper installation; it never recopies old home state.

## 2. Enroll Flux

The supplied Flux log already passed runtime preparation. Do not rebuild that image just to install this launcher.

After the portable-state Acer boot/shutdown is verified, move the drive to **flux-SER9**, log in as **flux**, and open a terminal in its `Fieldstation` directory:

```bash
bash ./SETUP-Linux.sh --container-host
```

Setup verifies the host-local runtime record and immutable image, checks for matching native domains or previous VM containers, and tests a disposable copy of this actual TPM on the external filesystem. It then installs Flux’s local insertion helper and binding. The real disk and NVRAM are not supplied to the enrollment probe. The resource picker opens; you choose when to start.

The guest runs in a detached container as the desktop user’s numeric UID/GID. KVM is the only passed-through host device. Its console is published on host `127.0.0.1` at an allocated port. Docker’s normal AppArmor/seccomp protections remain enabled; no privileged mode or Docker socket mount is used.

A private supervisor owns the guest lifecycle independently of the browser and host launcher. Reopening the launcher can reconnect to the recorded container. A verified clean libvirt shutdown event, emulator exit and container exit are required before removing the container and releasing the drive lock.

Verify Flux boot, guest identity/data/networking, normal shutdown and the insertion prompt. Then move the drive back to Acer and verify the same guest. These are the remaining deployment checks.

## Everyday use and recovery

On an enrolled, signed-in Linux desktop, insert and mount the drive, use the popup, select resources and choose Start. To open the picker manually, use `bash ./START-Linux.sh` from `Fieldstation`; it reads that host’s enrolled binding.

Shut down inside the guest or use the picker’s graceful-shutdown button. Wait for shutdown verification, then eject through the desktop. Closing the viewer, suspending the host or seeing Tailscale disconnected does not prove shutdown.

The drive lock prevents cooperating launchers from starting another instance. Startup/shutdown uncertainty retains the lock and diagnostics. The launcher does not force-kill a guest or automatically erase stale locks. Keep the drive connected and inspect the reported state before recovery. Unplugging or power loss can still damage live disk/state files; this release cannot make those events atomic.

## Platform status for this VM

| Host | Status |
| --- | --- |
| Acer-U26 | Portable conversion, initial guest boot/SSH, clean shutdown and drive-lock release verified; return trip pending |
| flux-SER9 | Isolated runtime verified on hardware; enrollment/full guest lifecycle implemented, awaiting real-host verification |
| Another Linux x86_64 host | Requires KVM access, a prepared runtime and explicit enrollment |
| Windows 11 Dell | No implemented backend for this preserved TPM/SMM guest; a full Linux runtime is a possible next project |
| Intel Mac / Apple Silicon | No implemented preserved-state backend; native HVF lacks required SMM; a TCG+swtpm route needs separate implementation/testing |
| Unfamiliar machine | Automatic prompts require an installed helper; no universal USB autorun on unprepared operating systems |

Earlier direct-QEMU importers and launchers remain for other compatible guests. They reject TPM/Secure Boot/SMM features they cannot preserve. Do not switch this VM to that backend or strip security devices to bypass a host restriction. See `IMPORTER.md`, `README-Unix.md`, `README-Windows.md` and `runtime/README.md`.

## Update or disable the prompt

After replacing application files, update each already enrolled Linux host’s local copy with:

```bash
bash ./SETUP-Linux.sh
```

First enrollment requires the explicit source/container modes above. Disable the prompt with:

```bash
bash ./SETUP-Linux.sh --uninstall
```

Uninstall removes this kit’s login helper and host binding. It retains VM state, runtime images and logs, and leaves a running guest alone. Setup also reports a local uninstall command usable without the drive.

## Validation and references

See `VALIDATION.txt` for checks and real-host limitations. Run the suite from this directory with `python3 -m unittest discover -s tests -v`.

- libvirt TPM/firmware XML: https://libvirt.org/formatdomain.html
- libvirt one-time startup: https://libvirt.org/manpages/virsh.html#create
- libvirt sessions/daemons: https://libvirt.org/daemons.html
- Docker runtime options: https://docs.docker.com/engine/containers/run/
- QEMU SMM checks: https://github.com/qemu/qemu/blob/master/hw/i386/x86.c
- QEMU TPM build restrictions: https://github.com/qemu/qemu/blob/master/meson.build
- QEMU TPM storage: https://www.qemu.org/docs/master/specs/tpm.html
