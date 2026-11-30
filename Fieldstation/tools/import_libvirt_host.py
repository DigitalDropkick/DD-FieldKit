#!/usr/bin/env python3
"""Register an existing user-session libvirt VM for its original Linux host.

The guest disk, domain definition, TPM and UEFI state are never copied or changed.
Only the Fieldstation kit's configuration/report are written. This is a host-bound
launch mode, not a conversion to a portable QEMU guest.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sys
import uuid
import xml.etree.ElementTree as ET

from import_existing_vm import (
    ImportFailure, NIC_MODELS, _reject, assert_stopped, inspect_image,
    resolve_regular_file, safe_destination, select_domain, virsh, write_json,
)

SESSION_URI = "qemu:///session"


def parse_native_xml(xml: str, expected_name: str) -> dict:
    """Extract identity metadata while preserving the source topology in libvirt."""
    _reject("<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper(),
            "XML declarations/entities are not supported.")
    _reject(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. +\-]{0,127}", expected_name),
            "Use a normal existing libvirt domain name.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ImportFailure("Invalid source domain XML: " + str(exc)) from exc
    _reject(root.tag != "domain" or root.get("type") != "kvm",
            "This native backend supports existing KVM domains only; software-emulated QEMU domains are not supported.")
    _reject(root.findtext("name", "").strip() != expected_name,
            "The domain XML name does not match the selected VM.")
    try:
        guest_uuid = str(uuid.UUID(root.findtext("uuid", "").strip()))
    except ValueError as exc:
        raise ImportFailure("The source domain has no valid guest UUID.") from exc
    os_type = root.find("os/type")
    _reject(os_type is None or os_type.get("arch") != "x86_64"
            or (os_type.text or "").strip() != "hvm", "This release supports the existing x86_64 full-system VM only.")
    machine = os_type.get("machine", "")
    _reject(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+\-]*", machine),
            "An explicit valid QEMU machine type is required.")

    # These fields are a validation summary. Devices, PCI addresses, TPM, UEFI,
    # secure-boot settings, CPU requirements and network definitions stay in libvirt.
    disks = [item for item in root.findall("devices/disk") if item.get("device", "disk") == "disk"]
    _reject(len(disks) != 1, "Exactly one guest hard disk is supported by the host-bound launcher.")
    disk = disks[0]
    source, driver, target = disk.find("source"), disk.find("driver"), disk.find("target")
    _reject(disk.get("type") != "file" or source is None or not source.get("file"),
            "The guest disk must be a regular local file-backed image.")
    _reject(set(source.attrib) - {"file", "startupPolicy"}, "Unsupported file-source attributes.")
    _reject(driver is None or driver.get("name", "qemu") != "qemu" or driver.get("type") != "raw",
            "This host-bound importer requires an explicitly declared raw disk; it never converts the image.")
    _reject(any(disk.find(".//" + name) is not None for name in
                ("readonly", "shareable", "transient", "auth", "encryption", "reservations", "dataStore", "mirror")),
            "This disk has additional properties that need manual review.")
    for backing in disk.findall(".//backingStore"):
        _reject(bool(backing.attrib) or len(backing) > 0, "Disk backing chains are unsupported.")
    bus = target.get("bus") if target is not None else None
    _reject(bus not in {"virtio", "sata", "ide"}, "Unsupported disk bus: " + str(bus))
    source_disk = source.get("file")
    _reject(not Path(source_disk).is_absolute(), "The source disk needs an absolute libvirt path.")

    interfaces = root.findall("devices/interface")
    _reject(len(interfaces) != 1, "Exactly one virtual NIC is supported by the host-bound launcher.")
    interface = interfaces[0]
    model = interface.find("model")
    nic_model = NIC_MODELS.get(model.get("type") if model is not None else "")
    _reject(nic_model is None, "An explicit supported NIC model is required.")
    mac_node = interface.find("mac")
    mac = (mac_node.get("address", "") if mac_node is not None else "").lower()
    _reject(not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac), "The source NIC has no valid MAC address.")
    _reject(bool(int(mac[:2], 16) & 1), "A multicast MAC is not supported.")

    os_node, loader, nvram = root.find("os"), root.find("os/loader"), root.find("os/nvram")
    efi = (os_node is not None and os_node.get("firmware") == "efi") or nvram is not None
    efi = efi or (loader is not None and loader.get("type") == "pflash")
    secure = loader is not None and loader.get("secure") == "yes"
    secure = secure or any(feature.get("name") in {"secure-boot", "enrolled-keys"}
                           and feature.get("enabled") == "yes"
                           for feature in root.findall("os/firmware/feature"))
    return {"backend": "libvirt", "format": "raw", "architecture": "x86_64",
            "machine": machine, "disk_bus": bus, "nic_model": nic_model, "mac": mac,
            "uuid": guest_uuid, "source_disk": source_disk,
            "firmware": {"type": "uefi" if efi else "bios", "secure_boot": bool(secure),
                         "managed_by": "libvirt"},
            "tpm_present": root.find("devices/tpm") is not None}


def resolve_image_identity(drive: Path, source_disk: str, image_relative: str | None = None) -> tuple[Path, str]:
    """Prove a drive path is the source image, including an existing bind alias."""
    drive = drive.resolve(strict=True)
    try:
        source = resolve_regular_file(source_disk)
    except ImportFailure as exc:
        raise ImportFailure("The source libvirt disk path is unavailable: " + source_disk
                            + ". Its identity cannot be proved. Restore the existing mount/bind alias before importing; "
                              "the importer will not guess a replacement image.") from exc
    if image_relative is not None:
        _reject(Path(image_relative).is_absolute() or ".." in Path(image_relative).parts,
                "--image-relative must be a safe path relative to the selected drive.")
        candidate = drive / image_relative
    elif source.is_relative_to(drive):
        candidate = source
    else:
        # This is only a candidate, not an assumption: samefile must prove identity.
        candidate = drive / "VM" / Path(source_disk).name
    try:
        image = resolve_regular_file(candidate, within=drive)
    except ImportFailure as exc:
        raise ImportFailure("No matching image was found at " + str(candidate)
                            + ". If it has a different folder on this drive, supply --image-relative; "
                              "the selected file must still match the source path by file identity.") from exc
    _reject(not os.path.samefile(source, image),
            "The selected drive image is not the same file as the libvirt source disk. No configuration was written.")
    _reject(image.stat().st_size < 512, "The source disk image is empty or too small.")
    relative = image.relative_to(drive).as_posix()
    _reject(any(char in relative for char in ("\\", ":", "\x00")),
            "The image path contains characters unsupported by this launcher.")
    return image, relative


def inspect_native(drive: Path, domain: str = "DDK-FieldStation", connection: str = SESSION_URI,
                   image_relative: str | None = None) -> dict:
    _reject(connection != SESSION_URI,
            "This native backend currently supports qemu:///session on the original user account only. "
            "System libvirt guests are not modified or migrated by this setup.")
    _reject(not drive.is_dir(), "--drive must be an existing mounted external-drive directory.")
    drive = drive.resolve(strict=True)
    _reject(drive == Path("/"), "The filesystem root cannot be selected as the external drive.")
    _reject(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. +\-]{0,127}", domain), "Invalid source domain name.")
    selected, notes = select_domain(domain, connection)
    status = assert_stopped(selected, domain)
    xml = virsh(selected, "dumpxml", domain, "--inactive").stdout
    vm = parse_native_xml(xml, domain)
    disk, relative = resolve_image_identity(drive, vm["source_disk"], image_relative)
    image_info = inspect_image(disk)
    _reject(not image_info.get("verified_by_qemu_img"),
            "qemu-img is required to verify the existing raw image for this setup.")
    vm["image"] = relative
    vm["source_libvirt"] = {"connection": selected, "domain": domain, "host": socket.gethostname(),
                            "user": getpass.getuser(), "uid": os.getuid()}
    info = disk.stat()
    return {"schema_version": 1, "backend": "libvirt", "report_only": True,
            "inspected_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "drive": str(drive),
            "source": vm["source_libvirt"], "source_status": status, "guest_configuration": vm,
            "source_domain_xml": xml, "source_domain_xml_sha256": hashlib.sha256(xml.encode()).hexdigest(),
            "disk": {"original_path": vm["source_disk"], "resolved_path": str(disk),
                     "size_bytes": info.st_size, "device_id": info.st_dev, "inode": info.st_ino,
                     "mtime_ns": info.st_mtime_ns, "image_inspection": image_info},
            "notes": notes + [
                "This configuration starts the existing VM through libvirt on its original Linux host and user account.",
                "The full source domain topology, networking, TPM and UEFI settings are preserved by libvirt.",
                "NVRAM and TPM state remain on the source host; they were not read, copied or replaced.",
                "This host-bound configuration does not yet enable starting the VM on Flux, Windows or macOS.",
                "Use a full guest shutdown before unplugging the drive; no saved RAM state is imported."],
            "source_vm_modified": False, "disk_copied": False, "firmware_copied": False,
            "tested_on_source_host": False}


def apply_native(report: dict, *, overwrite: bool = False) -> dict:
    drive = Path(report["drive"])
    config_path = safe_destination(drive, "Fieldstation/fieldstation.json")
    report_path = safe_destination(drive, "Fieldstation/libvirt-host-import-report.json")
    _reject((config_path.exists() or report_path.exists()) and not overwrite,
            "A configuration/report already exists. Use --overwrite-config only to explicitly upgrade the same VM; "
            "the prior configuration will be backed up.")
    kit_id = str(uuid.uuid4())
    defaults = {"ram_mib": 4096, "vcpus": 2, "mode": "desktop"}
    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
            kit_id = str(uuid.UUID(existing["kit_id"]))
            old_vm = existing["vm"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ImportFailure("The existing configuration cannot be safely upgraded; inspect it before proceeding.") from exc
        _reject(not isinstance(old_vm, dict), "The existing VM configuration is not a JSON object.")
        _reject(existing.get("schema_version") != 1 or old_vm.get("uuid") != report["guest_configuration"]["uuid"],
                "The existing configuration identifies a different VM or schema. It was not replaced.")
        old_image = resolve_regular_file(drive / old_vm.get("image", ""), within=drive)
        _reject(not os.path.samefile(old_image, report["disk"]["resolved_path"]),
                "The existing configuration uses a different guest disk. It was not replaced.")
        old_source = old_vm.get("source_libvirt", {})
        _reject(not isinstance(old_source, dict), "The existing source reference is not a JSON object.")
        for key in ("connection", "domain", "host"):
            _reject(old_source.get(key) != report["source"].get(key),
                    "The existing source libvirt reference differs; explicit manual review is required.")
        if isinstance(existing.get("defaults"), dict):
            defaults = existing["defaults"]
    source = report["source"]
    assert_stopped(source["connection"], source["domain"])
    current_xml = virsh(source["connection"], "dumpxml", source["domain"], "--inactive").stdout
    _reject(hashlib.sha256(current_xml.encode()).hexdigest() != report["source_domain_xml_sha256"],
            "The source domain changed during inspection. Run the importer again.")
    disk, relative = resolve_image_identity(drive, report["guest_configuration"]["source_disk"],
                                            report["guest_configuration"]["image"])
    info = disk.stat()
    identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    expected = tuple(report["disk"][key] for key in ("device_id", "inode", "size_bytes", "mtime_ns"))
    _reject(identity != expected, "The guest image changed during inspection. No configuration was written.")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    backups = []
    for path in (config_path, report_path):
        if path.exists():
            backup = path.with_name(path.name + ".backup-" + suffix)
            with path.open("rb") as incoming, backup.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            backups.append(str(backup))
    configuration = {"schema_version": 1, "kit_id": kit_id, "display_name": "DDK Fieldstation",
                     "vm": report["guest_configuration"], "defaults": defaults}
    result = dict(report, report_only=False, configured_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                  configuration_path=str(config_path), backups=backups)
    write_json(report_path, result, replace=report_path.exists())
    write_json(config_path, configuration, replace=config_path.exists())
    return result


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path, required=True)
    parser.add_argument("--domain", default="DDK-FieldStation")
    parser.add_argument("--connection", choices=(SESSION_URI, "qemu:///system"), default=SESSION_URI)
    parser.add_argument("--image-relative", help="Optional exact image path relative to drive; file identity must match")
    parser.add_argument("--report-only", action="store_true", help="Read-only inspection, with no files written")
    parser.add_argument("--overwrite-config", action="store_true", help="Back up and upgrade a configuration of the same VM")
    args = parser.parse_args(arguments)
    try:
        _reject(platform.system() != "Linux", "This host-bound setup must run on the original Linux host.")
        _reject(os.geteuid() == 0, "Run as the original VM's desktop user, without sudo; qemu:///session is user-specific.")
        report = inspect_native(args.drive, args.domain, args.connection, args.image_relative)
        if not args.report_only:
            report = apply_native(report, overwrite=args.overwrite_config)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except (ImportFailure, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "source_vm_modified": False,
                          "note": "The guest disk, source domain, TPM and NVRAM were not copied or changed."}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
