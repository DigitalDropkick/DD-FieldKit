# DDK Fieldstation

**December 18, 2026** · For the 512 GB Atlas, radio desk, dual picker, Live Lab and 41-image library, start with the [FieldStation 512 recovery guide](FieldStation512/README.md). The v0.3.1 launcher below is the original baseline.

A portable VM launcher for Digital Dropkick's Ventoy field drive. A prepared host detects the mounted drive, opens a resource picker, and runs the guest using that host's CPU and RAM. The guest disk, TPM state, and UEFI variable store travel together.

This repository preserves the **0.3.1 source baseline**, including the correction already backported to Addam's existing 0.3.0 USB kit. It also includes the runtime-preparer source and tests, release packaging, and recovery instructions. Keep this repository private.

## What can be recovered

| Goal | Required material |
| --- | --- |
| Rebuild the Fieldstation installer | This source tree, Python 3.10+ and the release builder |
| Prepare a compatible Linux host runtime | Included runtime preparer, supported native Docker/KVM host, and available matching packages; retain the verified Docker image for recovery without future package downloads |
| Recover the exact installed Ubuntu guest | A coherent offline backup of its raw disk, operational configuration, and complete portable state directory |
| Restore the entire bootable Ventoy drive | A verified whole-device image, including the partition table, boot areas, both Ventoy partitions, ISOs, tools, and Fieldstation files |
| Create a new Ubuntu guest with the same applications from an ISO | A future guest-provisioning recipe; it is not implemented in this baseline |

The source archive does not contain the operational VM disk, private TPM state, Tailscale credentials, or a drive image. **Read [the recovery guide](docs/RECOVERY.md) before treating this repository as a disaster-recovery backup.**

## Source map

| Location | Contents |
| --- | --- |
| `Fieldstation/app/` | Resource-picker server/UI, native and container backends, portable-profile validation and TPM probing |
| `Fieldstation/tools/` | Host setup, import/export, container enrollment, runtime preparation, and the 0.3.0 enrollment repair |
| `Fieldstation/tests/` | 147 tests for the shipped kit |
| `development/runtime/` | Runtime-preparer template, standalone probe source, and focused development tests |
| `tools/` | Source assembly and deterministic installer ZIP packaging |
| `packaging/kit-files.txt` | Explicit installer file allowlist |
| `docs/` | Recovery and GitHub handoff instructions |

## Build an installer

Run from this repository root on Linux with Python 3.10 or newer:

```bash
python3 tools/build_release.py
```

The builder packages only the allowlisted release files, generates the checksum manifest inside the archive, and writes into `dist/`. It does not scan a live Ventoy drive or copy operational state. Fixed ZIP metadata, sorted entries and stored file contents make the archive reproducible from the same source bytes without depending on a compression-library version.

This normalized archive has different outer ZIP bytes from the earlier hand-packaged download. The baseline's 41 extracted files, including their checksum manifest, remain identical to the published 0.3.1 payload.

Installation and host-specific steps are in [Fieldstation/README.md](Fieldstation/README.md). Existing enrolled hosts use their local installed application copy; updating files on the drive alone does not update those copies. Follow the documented setup step after a full application update.

## Validate the source

```bash
python3 -m unittest discover -s Fieldstation/tests -v
python3 -m unittest discover -s development/runtime -v
python3 -m unittest discover -s packaging -v
python3 tools/assemble_runtime_preparer.py --check
python3 tools/build_release.py --check
```

These automated tests substitute external hypervisor operations. They do not prove a guest will boot on a new physical host. See [the release validation record](Fieldstation/VALIDATION.txt) for that boundary.

Repository preparation verification passed 177 tests: 147 kit tests, 26 runtime-development tests and 4 packaging tests. Runtime source assembly matched the shipped preparer exactly. The rebuilt archive matched all 41 published payload files and their original modes, and repeated builds were byte-identical after changing source filesystem timestamps and permissions.

The runtime preparer contains a Dockerfile with a pinned Ubuntu base-image digest. Its package installation still uses the distribution repositories; the resulting runtime image is not guaranteed to remain rebuildable byte-for-byte from those repositories. Preserve the already verified image as described in the recovery guide.

## Current deployment status — November 29, 2026

- **Acer-U26:** portable conversion, real guest boot, guest SSH over Tailscale, normal shutdown and drive-lock release verified. The 0.3.0 enrollment repair was then applied successfully.
- **flux-SER9:** isolated runtime passed hardware KVM, q35/SMM, libvirt-session and disposable TPM checks. Enrollment of the actual guest and its full boot/shutdown cycle are pending.
- **Dell / macOS:** the execution backends required for this preserved TPM/SMM guest are not implemented. Earlier generic launchers are not a substitute for that support.
- **Recovery:** the source package is prepared. No exact guest backup, complete drive image, or restore rehearsal has yet been confirmed in the supplied evidence.

An insertion prompt requires a prepared, signed-in host. Universal automatic launch on an unprepared operating system is not a feature of this release.

## Put it on GitHub

Use a private repository initially. See [GitHub handoff](docs/GITHUB.md). The ignore rules exclude common live-state and credential paths, but review staged files before committing. Build artifacts belong in release downloads; private guest/drive/runtime backups belong in separate protected storage.

No open-source license has been selected for this project. Keep distribution private until the owner chooses a licensing policy.
