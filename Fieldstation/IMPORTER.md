> **Version 0.2 note:** This page describes the original direct-QEMU importer. For the inspected Acer VM with TPM 2.0 and Secure Boot, run `SETUP-Linux.sh --libvirt-host`. That separate path preserves the existing local libvirt domain and host-managed state; see `README.md` and `README-Unix.md`. The direct-QEMU restrictions below remain intentional.

# Importing the existing Fieldstation VM

Run the importer on the **Acer Ubuntu host where `DDK-FieldStation` is already defined**. It reads libvirt configuration and reuses the existing guest disk in place. It never clones the guest disk, reads guest credentials, resets Tailscale, changes the source VM definition, or starts/stops a VM.

First, shut down the existing VM normally. If it has a managed saved state, resume it using its existing manager and shut it down normally. The importer will not delete saved state.

## Read-only report

Use the actual current mount path from `lsblk -f`. For the previously used path:

```bash
python3 /run/media/astro/Ventoy/Fieldstation/tools/import_existing_vm.py \
  --drive /run/media/astro/Ventoy \
  --report-only
```

The report prints to the terminal and **writes no files**. The importer checks both local libvirt connections when `--connection` is omitted. If the same domain exists in both, or one cannot be inspected, choose the verified source explicitly:

```bash
python3 /run/media/astro/Ventoy/Fieldstation/tools/import_existing_vm.py \
  --drive /run/media/astro/Ventoy \
  --connection qemu:///system \
  --report-only
```

Use `qemu:///session` if that is the actual source. Do not run the tool with sudo merely to hide a connection-selection error: root's session connection is a different account's libvirt session. A system-domain NVRAM file can require additional read access; the error identifies that path for a deliberate permission decision.

## Write the portable configuration

Once the report is satisfactory, run the same command without `--report-only`. The source guest must remain shut down throughout import.

The importer writes `Fieldstation/fieldstation.json` and `Fieldstation/import-report.json`. For a supported UEFI guest it also copies only the firmware code and existing variable store into `Fieldstation/state/`, recording their exact source paths, sizes and SHA-256 digests. It does not substitute a fresh NVRAM template. BIOS guests need no firmware copy.

Existing configuration/report files cause a refusal. `--overwrite-config` explicitly creates timestamped backups before replacing those two files and preserves the existing kit ID. **Even that option never overwrites a differing existing UEFI variable store or firmware file.** A matching existing file can be reused. An interrupted write may leave new firmware files but does not modify the source VM or disk.

## Supported scope and deliberate refusals

The importer accepts an x86-64 Linux-style QEMU/KVM guest with one explicitly declared **raw file-backed disk**, a supported virtio/SATA/IDE disk bus, one supported virtual NIC, and BIOS or ordinary raw pflash UEFI firmware. The image must resolve to a regular file on the selected drive's filesystem, including through any source symlinks. `qemu-img` is used for format/backing-chain inspection when available; its absence is disclosed in the report.

Active guests, managed saved states, ambiguous domain names, disk backing chains, encrypted disks, passthrough devices, TPM, Secure Boot, SMM, shared host filesystems, custom QEMU command-line hooks, attached installation media, custom CPU feature requirements, unsupported controllers, and missing firmware state are refused with an explanation. Empty CD-ROM devices are harmless and can be omitted. This is intentionally conservative: resolving a refusal is a separate, explicit configuration decision.

The guest's machine type, disk bus, UUID, NIC model and MAC are preserved. Host libvirt networks, bridges and filters are replaced by the kit's user-mode NAT. PCI addresses and display devices may differ, so desktop and networking still need a first real boot check. A generated configuration is not a claim that the guest was boot-tested on Acer, Flux, or Dell.

Do not run the original libvirt domain and the portable launcher at the same time. This importer does not disable source autostart; its current status is included in the report. Finish with a full guest shutdown before moving the drive between hosts.
