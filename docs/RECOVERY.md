# Recovery: source, guest state, and the complete field drive

This guide records what must be retained to rebuild Fieldstation or recover the exact VM. It is not an unattended disk-imaging or restore script. No recovery backup has yet been confirmed from the supplied host output.

## 1. Choose the recovery target

There are three useful recovery assets:

1. **Source repository and tagged installer releases.** These preserve our launcher, installers, tests, runtime recipe and documentation.
2. **A cold Fieldstation backup.** This preserves the installed Ubuntu guest and its matching TPM/UEFI state at one shutdown point.
3. **A complete Ventoy device image.** This adds the external drive's partition layout, boot areas, ISOs, other tools and any other files. This is the asset closest to “flash the whole drive back as it was.”

Keep backup data on another physical device or protected NAS/storage destination. A backup stored only on the field drive disappears with that drive. The VM currently has an approximately 120 GB raw virtual disk; its roughly 12 GiB guest filesystem usage does not prove a 12 GiB backup size. Compression and sparse-file savings depend on the actual image contents and backup filesystem.

## 2. Preserve one coherent cold guest backup

The minimum portable set, relative to the root of the Ventoy data partition, is:

| Path | Purpose |
| --- | --- |
| `VM/DDK-FieldStation.raw` | Installed Ubuntu system, applications, files, SSH material and guest Tailscale state |
| `Fieldstation/fieldstation.json` | Operational configuration, portable layout and profile references |
| `Fieldstation/state/portable-38820cc9-5b2c-4e88-a051-8e17e44d4297/` | Entire current portable profile and state: TPM, NVRAM, firmware images/templates and tokenized domain definition |

Also retain the exact installer source/release used with the backup. In practice, a cold backup of `VM/` plus the complete operational `Fieldstation/` directory is easier to restore than selecting individual state files; keep it out of Git. Verify all configured storage references are included before capture.

Before copying:

1. Shut down the guest normally, and wait for the owning launcher's clean-shutdown verification.
2. Confirm the domain is off and `Fieldstation/state/vm-running.lock` is absent. Closing a viewer or losing Tailscale connectivity is not proof of shutdown.
3. Keep the guest off throughout the entire capture. Close the resource picker and prevent another launch while the backup runs.
4. Record the source drive identity, actual mount path, backup destination, free space, capture time and application version. The current Acer data mount is `/run/media/astro/Ventoy`.
5. Copy the complete coherent set; record and verify hashes against the captured backup. Preserve a completion record so an interrupted partial copy cannot be mistaken for a valid recovery point.

**Always restore the guest disk, TPM and NVRAM from the same shutdown point.** The old Acer home-state files from before portable conversion are historical backups. Combining those with a newer guest disk is not a supported recovery operation.

Treat the cold backup as private machine data. It includes authentication material within the guest disk and TPM state. Protect access to the storage and use encryption appropriate to that destination.

## 3. For a flashable replacement, capture the whole device

A file backup of the large Ventoy partition does not include every boot component. Ventoy's disk layout includes its data partition, a small EFI partition and boot-related areas outside the data files. A whole-device capture must include the complete layout, not only the mounted `Ventoy` partition.

Use an offline capture: the guest must be off and all source-device partitions must be unmounted while a block image is taken. Identify the drive from its current model, serial and size; `/dev/sda` was observed earlier but is not a permanent identifier. Store the image elsewhere and verify it. Record the source sector size and exact capacity, since a replacement marketed with the same nominal capacity can be slightly smaller.

Restoring an image overwrites the selected destination device. Establish the replacement device and imaging method before issuing any write command. This guide deliberately does not supply a guessed `/dev/sdX` command.

A restore rehearsal on a spare suitable drive is the completion criterion: verify image hashes, verify the restored layout, prepare/rebind a compatible host where needed, boot the restored guest, check its data, shut it down normally and confirm lock release.

Do not run the original and restored copy together. They share VM, MAC, TPM and Tailscale identities. Separate physical copies have separate drive locks, so those locks cannot coordinate two clones.

Ventoy layout reference: https://www.ventoy.net/en/doc_disk_layout.html

## 4. Preserve Flux's already-verified runtime

The source recipe pins its Ubuntu base image, but installs packages from the distribution repositories without exact package-version pins. It then checks compatibility. A future run can fail if those package families have moved or disappeared. The preparer performs a fresh build; it is not an exact offline runtime restore command.

Retain these private recovery assets from Flux:

- The Docker image identified by the trusted runtime record.
- `/home/flux/.local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json`, including the verified package/probe record.
- The matching runtime-preparer source.

The last verified image ID is:

```text
sha256:37cac16f4a518da68f9319fd9a0d464617ff77e20ae75c427eb11ff75ed8c7cd
```

After identifying a suitable backup destination, use Docker's **image save** operation to preserve the image and **image load** to restore it. Container filesystem export is a different operation and is not the runtime backup format intended here.

The runtime record is tied to the host and numeric UID/GID. Do not copy an old record to a different host and treat it as proof the new host passed. Loading the image preserves the binaries, but the replacement host still needs KVM access, compatible Docker, identity checks, new hardware probes and a trusted local runtime record. An import-and-reprobe command for a saved image is not implemented in this release.

Docker references:

- https://docs.docker.com/reference/cli/docker/image/save/
- https://docs.docker.com/reference/cli/docker/image/load/

## 5. Reconnect the restored drive to a host

The portable profile uses relative storage paths and preserved identities. Mount locations still matter to the native Acer domain.

### Existing Acer host

If the preserved persistent libvirt definition resolves to the restored files at the original `/run/media/astro/Ventoy` mount, the native launcher can validate it. A changed mount location or missing libvirt domain requires a reviewed definition/rebinding step. The schema-2 `--portable-source` retry validates the already-converted source; it does not recreate a missing domain or automatically repair paths.

Privately retain Acer's **current, post-conversion inactive domain XML**, its local host binding/install records, native package versions and actual policy adjustments. The original source-export XML is useful historical evidence, but its old TPM/NVRAM paths must not be treated as the current portable definition.

The current scoped AppArmor addition is:

```text
owner "/run/media/astro/Ventoy/Fieldstation/state/**" rwk,
```

That rule is host-local. A new installation or different mount needs an appropriately scoped reviewed policy. Retain the recorded package versions from `Fieldstation/VALIDATION.txt`; do not assume an arbitrary older Linux host can run this q35/SMM/TPM profile.

### Container host

The container backend renders the preserved profile using its fixed internal drive mount, while the watcher locates the mounted external drive. A different host-side mount path need not change the guest identities or portable layout. A new host still requires a prepared, verified runtime and explicit container-host enrollment.

Run setup as the desktop user, without `sudo`, after restoring and validating the coherent state. Host-local installed applications and runtime manifests are host-specific records, not portable state files to transplant blindly.

## 6. A clean factory build is separate work

This baseline includes no unattended Ubuntu guest installer or tool-provisioning playbook. The observed guest is `ddk-field`, user `ddropkick`, Ubuntu 26.04.1 LTS. The latest PATH inventory found Tailscale, SSH, Python, curl, wget, rsync, tcpdump, dig and mtr; it was not a complete package or configuration audit.

A future fresh-build recipe should record the verified OS image, partitioning and firmware configuration, package/tool inventory, configuration templates, first-boot enrollment and checks. New instances must get their own machine and Tailscale identities. An exact disaster recovery restores the existing identity from backup instead.

## Recovery completion record

Track these independently:

- Source commit/tag and installer checksum.
- Guest cold-backup destination, capture time, verified hashes and included state.
- Whole-device image destination, source device geometry, verification and restore test.
- Runtime image archive, verified image ID and package/probe records.
- Replacement-host enrollment and actual guest boot/shutdown evidence.

Until the backup assets and restore rehearsal exist, the project is source-preserved, not fully disaster-recovery-tested.
