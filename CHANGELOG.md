# Changelog

## 0.3.1 — November 29, 2026

- Fixed first container-host enrollment: disposable probe staging now uses a separate private `enrollment-probes` directory, avoiding an unowned, nonempty future installation directory.
- Added two regression tests that exercise the real enrollment/preflight/host-install sequence while substituting external Docker and native VM inventory calls.
- Added a checksum-pinned repair for the original published 0.3.0 kit. It backs up the original code and checksum manifest, supports interrupted reruns, and keeps the installed version at 0.3.0.
- Recorded Acer's verified portable conversion, real guest boot/SSH, normal shutdown and drive-lock release.

### Repository preparation

- Included the complete 0.3.1 kit, runtime-preparer development sources and tests.
- Added explicit release-file packaging, source assembly, ignore rules and recovery documentation.
- Confirmed the user applied the 0.3.0 enrollment repair successfully on Acer.
- Exact guest imaging and a restore rehearsal remain separate deployment work.

## 0.3.0

- Added guarded conversion of the existing Acer VM to authoritative drive-based TPM and UEFI state.
- Added native portable-state operation and a prepared Linux container runtime/enrollment path.
- Preserved the existing VM UUID, device profile, MAC, TPM identities and Secure Boot firmware/state.

## Earlier baseline

Existing-libvirt launch and desktop insertion prompts were tested on Acer before the portable-state conversion. Generic direct-QEMU launchers remain available only for guest profiles they can preserve.
