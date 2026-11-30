#!/usr/bin/env python3
"""Inspect/import one existing, stopped libvirt Linux guest without copying its disk.

Only the Python standard library is required. virsh must be available on the source
Linux host; qemu-img is used when installed. --report-only never writes files.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET


class ImportFailure(RuntimeError):
    """An unsupported or unsafe import, with a user-facing explanation."""


CONNECTIONS = ("qemu:///system", "qemu:///session")
NIC_MODELS = {"virtio": "virtio-net-pci", "e1000": "e1000", "e1000e": "e1000e", "rtl8139": "rtl8139"}


def run_command(arguments: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess:
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        return subprocess.run(arguments, capture_output=True, text=True, timeout=timeout,
                              check=False, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ImportFailure(f"Could not run {arguments[0]}: {exc}") from exc


def virsh(connection: str, *arguments: str, required: bool = True) -> subprocess.CompletedProcess:
    result = run_command(["virsh", "--connect", connection, *arguments])
    if required and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "unknown error"
        raise ImportFailure(f"virsh {arguments[0]} on {connection} failed: {detail}")
    return result


def select_domain(domain: str, connection: str | None) -> tuple[str, list[str]]:
    """Find a single domain; a failed connection cannot establish uniqueness."""
    candidates = (connection,) if connection else CONNECTIONS
    found: list[str] = []
    failures: list[str] = []
    for uri in candidates:
        result = virsh(uri, "list", "--all", "--name", required=False)
        if result.returncode:
            failures.append(f"{uri}: {result.stderr.strip() or 'connection failed'}")
        elif domain in result.stdout.splitlines():
            found.append(uri)
    if failures:
        raise ImportFailure("Could not inspect all selected libvirt connections. "
                            "Check permissions, or specify --connection for the known source. "
                            + " | ".join(failures))
    if not found:
        raise ImportFailure(f"Domain {domain!r} was not found in {', '.join(candidates)}.")
    if len(found) != 1:
        raise ImportFailure(f"Domain {domain!r} exists in more than one connection. "
                            "Specify --connection qemu:///system or qemu:///session explicitly.")
    return found[0], []


def assert_stopped(connection: str, domain: str) -> dict:
    state = virsh(connection, "domstate", domain).stdout.strip().lower()
    if state != "shut off":
        raise ImportFailure(f"{domain} must be fully shut off; libvirt reports {state!r}. "
                            "Shut down the guest normally before importing.")
    info = virsh(connection, "dominfo", domain).stdout
    fields = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
    normalized = {key.strip().lower(): value.strip().lower() for key, value in fields.items()}
    if normalized.get("managed save") != "no":
        raise ImportFailure("A managed saved state exists, or its absence could not be verified. "
                            "Resume the source VM and shut it down normally; this importer never deletes saved state.")
    return {"state": state, "managed_save": False,
            "autostart": normalized.get("autostart", "unknown")}


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ImportFailure(message)


def parse_domain_xml(xml: str, expected_name: str | None = None) -> dict:
    """Return supported VM configuration and original paths; perform no I/O."""
    _reject("<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper(),
            "XML declarations/entities are not supported.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ImportFailure(f"Invalid domain XML: {exc}") from exc
    _reject(root.tag != "domain" or root.get("type") not in {"kvm", "qemu"},
            "Only local QEMU/KVM domain XML is supported.")
    name = root.findtext("name", "").strip()
    _reject(not name or (expected_name is not None and name != expected_name),
            "Domain XML name does not match the selected domain.")
    try:
        guest_uuid = str(uuid.UUID(root.findtext("uuid", "").strip()))
    except ValueError as exc:
        raise ImportFailure("Domain must have a valid, explicit guest UUID.") from exc
    os_node = root.find("os")
    os_type = root.find("os/type")
    _reject(os_type is None or os_type.get("arch") != "x86_64" or (os_type.text or "").strip() != "hvm",
            "Only x86_64 full-system guests are supported.")
    machine = os_type.get("machine", "")
    _reject(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+\-]*", machine),
            "An explicit, valid source QEMU machine type is required.")
    _reject(any(root.find(f"os/{tag}") is not None for tag in ("kernel", "initrd", "cmdline", "dtb", "acpi")),
            "Direct kernel/initrd/command-line boot and custom ACPI tables are unsupported.")
    _reject(root.find("launchSecurity") is not None, "Confidential/encrypted guest launch is unsupported.")
    for element in root.iter():
        _reject(element.tag.startswith("{http://libvirt.org/schemas/domain/qemu/"),
                "Custom QEMU command-line/override XML cannot be safely imported.")
    for device in ("hostdev", "tpm", "filesystem", "redirdev", "smartcard", "shmem", "crypto"):
        _reject(root.find(f"devices/{device}") is not None,
                f"Guest device '{device}' is unsupported; it would not be preserved by this launcher.")
    _reject(any(rom.get("file") for rom in root.findall(".//rom")), "Custom device ROM files are unsupported.")
    _reject(root.find("features/smm") is not None and root.find("features/smm").get("state", "on") != "off",
            "SMM-enabled firmware is unsupported by this portable configuration.")
    for feature in root.findall("cpu/feature"):
        _reject(feature.get("policy", "require") in {"require", "force", "forbid"},
                "The source guest has explicit CPU feature requirements; portable CPU compatibility needs manual review.")
    _reject(root.find("cpu/numa") is not None, "Custom guest NUMA topology is unsupported.")
    for controller in root.findall("devices/controller"):
        kind, model = controller.get("type"), controller.get("model", "")
        allowed = {
            "pci": {"", "pci-root", "pcie-root", "pcie-root-port", "pci-bridge", "pcie-to-pci-bridge"},
            "sata": {"", "ahci", "ich9-ahci"},
            "ide": {"", "piix3", "piix4"},
            "usb": {"", "none", "qemu-xhci", "nec-xhci", "piix3-uhci", "piix4-uhci", "ich9-ehci1",
                    "ich9-uhci1", "ich9-uhci2", "ich9-uhci3"},
            "virtio-serial": {"", "virtio"},
        }
        _reject(kind not in allowed or model not in allowed[kind],
                f"Unsupported controller: type={kind!r}, model={model!r}.")
        _reject(kind in {"sata", "ide"} and controller.get("index", "0") != "0",
                "Multiple storage controllers require manual review.")

    disks = root.findall("devices/disk")
    guest_disks = [disk for disk in disks if disk.get("device", "disk") == "disk"]
    _reject(len(guest_disks) != 1, "Exactly one ordinary guest disk is supported; no disks are silently omitted.")
    for other in disks:
        if other not in guest_disks:
            _reject(other.get("device") != "cdrom" or other.find("source") is not None,
                    "Attached secondary media is unsupported. Detach it from the stopped source VM before importing.")
    disk = guest_disks[0]
    driver, source, target = disk.find("driver"), disk.find("source"), disk.find("target")
    _reject(disk.get("type") != "file" or source is None or set(source.attrib) - {"file", "startupPolicy"},
            "The guest disk must be a normal file-backed image.")
    _reject(driver is None or driver.get("name", "qemu") != "qemu" or driver.get("type") != "raw",
            "This importer supports explicitly declared raw guest disks only; it will not convert or clone the disk.")
    for tag in ("readonly", "shareable", "transient", "auth", "encryption", "reservations", "dataStore", "mirror"):
        _reject(disk.find(f".//{tag}") is not None, f"Unsupported disk property: {tag}.")
    for backing in disk.findall(".//backingStore"):
        _reject(bool(backing.attrib) or len(backing) > 0, "Disk backing chains are unsupported.")
    bus = target.get("bus") if target is not None else None
    _reject(bus not in {"virtio", "sata", "ide"}, f"Unsupported disk bus: {bus!r}.")
    _reject(bus == "ide" and "q35" in machine, "IDE on a q35 machine needs manual controller review.")
    disk_path = source.get("file", "")
    _reject(not disk_path or not Path(disk_path).is_absolute(), "Disk source must be an absolute local file path.")
    _reject(any(boot.get("dev") not in {"hd", "cdrom"} for boot in root.findall("os/boot")),
            "Network or other non-disk boot configurations are unsupported.")

    interfaces = root.findall("devices/interface")
    _reject(len(interfaces) != 1, "Exactly one ordinary virtual network interface is supported.")
    interface = interfaces[0]
    _reject(interface.get("type") not in {"network", "bridge", "user"},
            "Passthrough/direct/other specialized network interfaces are unsupported.")
    _reject(any(interface.find(tag) is not None for tag in ("virtualport", "vlan", "team", "backenddomain")),
            "Specialized virtual-network configuration needs manual review.")
    model = interface.find("model")
    nic_model = NIC_MODELS.get(model.get("type") if model is not None else "")
    _reject(nic_model is None, "An explicit supported NIC model is required (virtio/e1000/e1000e/rtl8139).")
    mac_node = interface.find("mac")
    mac = (mac_node.get("address", "") if mac_node is not None else "").lower()
    _reject(not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac), "A valid existing NIC MAC address is required.")
    _reject(bool(int(mac[:2], 16) & 1), "A multicast MAC address is not a supported guest NIC identity.")

    firmware: dict = {"type": "bios"}
    firmware_sources: dict = {}
    loader, nvram = root.find("os/loader"), root.find("os/nvram")
    for feature in root.findall("os/firmware/feature"):
        _reject(feature.get("name") in {"secure-boot", "enrolled-keys"} and feature.get("enabled") == "yes",
                "Secure Boot/enrolled-key firmware is unsupported by this portable configuration.")
    if loader is None:
        _reject(nvram is not None or (os_node is not None and os_node.get("firmware") == "efi"),
                "UEFI firmware was selected but explicit loader and variable-store paths are missing.")
    else:
        _reject(loader.get("type") != "pflash" or loader.get("readonly", "yes") != "yes",
                "Only a read-only pflash UEFI code file with a separate writable variable store is supported.")
        _reject(loader.get("secure") == "yes" or loader.get("format", "raw") != "raw",
                "Secure Boot or non-raw UEFI firmware is unsupported.")
        _reject(nvram is None, "UEFI guest has no existing variable store; a fresh template cannot preserve its state.")
        _reject(nvram.get("type", "file") != "file" or nvram.get("format", "raw") != "raw",
                "Only file-backed raw UEFI variable stores are supported.")
        code = (loader.text or "").strip()
        nv_source = nvram.find("source")
        variables = (nvram.text or "").strip()
        if nv_source is not None:
            _reject(bool(variables) or set(nv_source.attrib) != {"file"}, "Ambiguous UEFI variable-store source.")
            variables = nv_source.get("file", "")
        _reject(not Path(code).is_absolute() or not Path(variables).is_absolute(),
                "UEFI code and existing NVRAM need absolute file paths.")
        _reject(any(term in Path(code).name.lower() for term in ("secboot", "secureboot", ".ms.")),
                "The source firmware filename indicates a Secure Boot build; manual firmware review is required.")
        firmware = {"type": "uefi", "code": "Fieldstation/state/OVMF_CODE.fd",
                    "vars": "Fieldstation/state/OVMF_VARS.fd", "secure_boot": False}
        firmware_sources = {"code": code, "vars": variables}

    return {"domain": name, "vm": {"format": "raw", "architecture": "x86_64", "machine": machine,
            "disk_bus": bus, "firmware": firmware, "nic_model": nic_model, "mac": mac, "uuid": guest_uuid},
            "disk_source": disk_path, "firmware_sources": firmware_sources,
            "source_network": ET.tostring(interface, encoding="unicode"),
            "source_cpu": ET.tostring(root.find("cpu"), encoding="unicode") if root.find("cpu") is not None else None,
            "notes": ["The launcher uses user-mode NAT; original host bridges, libvirt networks and network filters are not reproduced.",
                      "Guest PCI addresses/display devices can differ; verify desktop and networking on the first launch.",
                      "Only the persistent disk is reused; no saved CPU/RAM state is imported."]}


def resolve_regular_file(path: str | Path, *, within: Path | None = None) -> Path:
    path = Path(path)
    try:
        resolved = path.resolve(strict=True)
        info = resolved.stat()
    except OSError as exc:
        raise ImportFailure(f"Cannot access {path}: {exc}") from exc
    _reject(not stat.S_ISREG(info.st_mode), f"Expected a regular file, not a device/directory: {path}")
    if within is not None:
        root = within.resolve(strict=True)
        _reject(not resolved.is_relative_to(root), f"File escapes the selected external drive: {path}")
        _reject(info.st_dev != root.stat().st_dev, f"File is on a different mounted filesystem: {path}")
    return resolved


def validate_qemu_info(payload: object, path: Path) -> dict:
    chain = payload if isinstance(payload, list) else [payload]
    _reject(len(chain) != 1 or not isinstance(chain[0], dict), f"Unexpected image chain for {path}.")
    data = chain[0]
    _reject(data.get("format") != "raw", f"qemu-img identifies {path} as {data.get('format')!r}, not raw.")
    _reject(any(data.get(key) for key in ("backing-filename", "full-backing-filename", "backing-filename-format", "encrypted")),
            f"Backing/encrypted image is unsupported: {path}")
    _reject(not isinstance(data.get("virtual-size"), int) or data["virtual-size"] <= 0,
            f"Invalid image size from qemu-img: {path}")
    return data


def inspect_image(path: Path) -> dict:
    executable = shutil.which("qemu-img")
    if not executable:
        with path.open("rb") as handle:
            _reject(handle.read(4) == b"QFI\xfb", f"QCOW image found where raw was declared: {path}")
        return {"verified_by_qemu_img": False, "warning": "qemu-img is unavailable; raw format is based on the explicit libvirt definition.",
                "file_size_bytes": path.stat().st_size}
    result = run_command([executable, "info", "--output=json", "--backing-chain", str(path)])
    _reject(result.returncode != 0,
            f"qemu-img could not safely inspect {path}: {result.stderr.strip()}. A running image is not imported.")
    try:
        data = validate_qemu_info(json.loads(result.stdout), path)
    except json.JSONDecodeError as exc:
        raise ImportFailure(f"qemu-img returned invalid JSON for {path}.") from exc
    return {"verified_by_qemu_img": True, "image": data}


def file_evidence(source: str | Path) -> dict:
    resolved = resolve_regular_file(source)
    _reject(resolved.stat().st_size < 512 or resolved.stat().st_size > 64 * 1024 * 1024,
            f"Unexpected firmware size (must be 512 bytes–64 MiB): {resolved}")
    before = resolved.stat()
    digest = hashlib.sha256()
    with resolved.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    after = resolved.stat()
    _reject((before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino),
            f"Firmware source changed during inspection: {resolved}")
    return {"original_path": str(source), "resolved_path": str(resolved), "size_bytes": after.st_size,
            "sha256": digest.hexdigest(), "mtime_ns": after.st_mtime_ns, "image_inspection": inspect_image(resolved)}


def safe_destination(drive: Path, relative: str) -> Path:
    _reject(Path(relative).is_absolute() or ".." in Path(relative).parts, "Destination must be a safe relative path.")
    path = drive / relative
    _reject(not path.resolve().is_relative_to(drive.resolve()), f"Destination escapes the drive: {path}")
    _reject(path.is_symlink(), f"Refusing to write through a destination symlink: {path}")
    parent = path.parent
    while not parent.exists():
        parent = parent.parent
    _reject(not parent.is_dir() or parent.stat().st_dev != drive.stat().st_dev,
            f"Destination is not on the selected drive's filesystem: {path}")
    if path.exists():
        _reject(not path.is_file(), f"Destination is not a regular file: {path}")
    return path


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def preflight_firmware_destination(destination: Path, evidence: dict) -> bool:
    """Existing state is reused only when identical; never overwrite NVRAM."""
    if destination.exists():
        _reject(_hash_file(destination) != evidence["sha256"],
                f"Existing firmware/state differs: {destination}. It was not overwritten. "
                "Use the existing configured kit or review the two states manually.")
        return False
    return True


def copy_verified_firmware(destination: Path, evidence: dict) -> bool:
    if not preflight_firmware_destination(destination, evidence):
        return False
    source = resolve_regular_file(evidence["resolved_path"])
    _reject(_hash_file(source) != evidence["sha256"], f"Firmware source changed since inspection: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".firmware-", dir=destination.parent, delete=False) as output:
            temporary = Path(output.name)
            with source.open("rb") as input_file:
                shutil.copyfileobj(input_file, output)
            output.flush()
            os.fsync(output.fileno())
        _reject(_hash_file(temporary) != evidence["sha256"], "Firmware changed during copying; no configuration was written.")
        # O_EXCL prevents replacing any file created since the preflight check.
        with destination.open("xb") as output, temporary.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
            output.flush()
            os.fsync(output.fileno())
        return True
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def inspect_import(drive: Path, domain: str, connection: str | None) -> dict:
    _reject(not drive.exists() or not drive.is_dir(), "--drive must be an existing mounted drive directory.")
    drive = drive.resolve(strict=True)
    _reject(drive == Path("/"), "The filesystem root cannot be selected as the external drive.")
    selected, notes = select_domain(domain, connection)
    status = assert_stopped(selected, domain)
    xml = virsh(selected, "dumpxml", domain, "--inactive").stdout
    parsed = parse_domain_xml(xml, expected_name=domain)
    disk = resolve_regular_file(parsed["disk_source"], within=drive)
    _reject(disk.stat().st_size < 512, "The guest image is empty or too small to be a disk.")
    relative_image = disk.relative_to(drive).as_posix()
    _reject(any(character in relative_image for character in ("\\", ":", "\x00")),
            "The image path contains characters unsupported by the cross-platform launcher.")
    parsed["vm"]["image"] = relative_image
    parsed["vm"]["source_libvirt"] = {"connection": selected, "domain": domain, "host": socket.gethostname()}
    firmware_evidence = {kind: file_evidence(source) for kind, source in parsed["firmware_sources"].items()}
    identities = {(disk.stat().st_dev, disk.stat().st_ino)}
    for kind, evidence in firmware_evidence.items():
        firmware_stat = Path(evidence["resolved_path"]).stat()
        identity = (firmware_stat.st_dev, firmware_stat.st_ino)
        _reject(identity in identities, "Guest disk, UEFI code and UEFI variables must be distinct source files.")
        identities.add(identity)
        parsed["vm"]["firmware"][kind + "_size"] = evidence["size_bytes"]
    image_evidence = inspect_image(disk)
    return {"schema_version": 1, "report_only": True, "inspected_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "drive": str(drive), "source": parsed["vm"]["source_libvirt"], "source_status": status,
            "source_domain_xml": xml, "source_domain_xml_sha256": hashlib.sha256(xml.encode()).hexdigest(),
            "guest_configuration": parsed["vm"], "disk": {"original_path": parsed["disk_source"],
            "resolved_path": str(disk), "size_bytes": disk.stat().st_size, "device_id": disk.stat().st_dev,
            "image_inspection": image_evidence}, "firmware_sources": firmware_evidence,
            "notes": parsed["notes"] + notes, "disk_copied": False, "guest_modified": False,
            "tested_on_source_host": False}


def write_json(path: Path, data: dict, *, replace: bool = False) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if not replace:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        return
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".import-", dir=path.parent,
                                         delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def apply_import(report: dict, *, overwrite: bool = False) -> dict:
    drive = Path(report["drive"])
    config_path = safe_destination(drive, "Fieldstation/fieldstation.json")
    report_path = safe_destination(drive, "Fieldstation/import-report.json")
    _reject((config_path.exists() or report_path.exists()) and not overwrite,
            "A configuration/report already exists. No files changed. Review it first; "
            "--overwrite-config explicitly backs it up before replacement (never overwrites differing NVRAM).")
    kit_id = str(uuid.uuid4())
    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
            kit_id = str(uuid.UUID(existing["kit_id"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ImportFailure("Existing configuration has no valid kit_id; preserve/review it manually before importing.") from exc
    firmware_destinations: dict[str, Path] = {}
    for kind, evidence in report["firmware_sources"].items():
        relative = report["guest_configuration"]["firmware"][kind]
        destination = safe_destination(drive, relative)
        preflight_firmware_destination(destination, evidence)
        firmware_destinations[kind] = destination
    source = report["source"]
    assert_stopped(source["connection"], source["domain"])
    current_xml = virsh(source["connection"], "dumpxml", source["domain"], "--inactive").stdout
    _reject(hashlib.sha256(current_xml.encode()).hexdigest() != report["source_domain_xml_sha256"],
            "The source domain definition changed since inspection. Run the importer again.")
    # All known conflicts are checked before any directories, backups or copies.
    config_path.parent.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for kind, destination in firmware_destinations.items():
        if copy_verified_firmware(destination, report["firmware_sources"][kind]):
            copied.append(str(destination))
    assert_stopped(source["connection"], source["domain"])
    for kind, evidence in report["firmware_sources"].items():
        _reject(_hash_file(Path(evidence["resolved_path"])) != evidence["sha256"],
                "Source NVRAM/firmware changed during import; configuration was not written.")
    backups: list[str] = []
    suffix = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    for path in (config_path, report_path):
        if path.exists():
            backup = path.with_name(path.name + ".backup-" + suffix)
            with path.open("rb") as input_file, backup.open("xb") as output:
                shutil.copyfileobj(input_file, output)
                output.flush()
                os.fsync(output.fileno())
            backups.append(str(backup))
    config = {"schema_version": 1, "kit_id": kit_id, "display_name": "DDK Fieldstation",
              "vm": report["guest_configuration"], "defaults": {"ram_mib": 4096, "vcpus": 2, "mode": "desktop"}}
    result = dict(report, report_only=False, configured_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                  configuration_path=str(config_path), firmware_files_created=copied, backups=backups)
    write_json(report_path, result, replace=report_path.exists())
    write_json(config_path, config, replace=config_path.exists())
    return result


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path, required=True, help="Mounted external-drive root, not the Fieldstation subdirectory")
    parser.add_argument("--domain", default="DDK-FieldStation")
    parser.add_argument("--connection", choices=CONNECTIONS, help="Omit to check both connections and reject ambiguous names")
    parser.add_argument("--report-only", action="store_true", help="Read-only inspection; writes no files")
    parser.add_argument("--overwrite-config", action="store_true", help="Back up and replace existing config/report; never replace differing NVRAM")
    args = parser.parse_args(arguments)
    try:
        report = inspect_import(args.drive, args.domain, args.connection)
        if not args.report_only:
            report = apply_import(report, overwrite=args.overwrite_config)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except (ImportFailure, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "source_vm_modified": False,
                          "note": "No guest disk was copied or modified. An interrupted setup can leave new firmware copies; existing NVRAM is never overwritten."}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
