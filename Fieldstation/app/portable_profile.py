"""Validate and render this Fieldstation's preserved portable libvirt profile.

This deliberately supports the observed q35/virtio/UEFI/TPM guest, not arbitrary
libvirt XML. Unknown host paths, devices, overrides and security changes fail
closed. No operation in this module initializes TPM or firmware state.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import stat
import uuid
import xml.etree.ElementTree as ET

import core


MAX_PROFILE = 262144
TOKENS = {"disk": "@DISK@", "code": "@UEFI_CODE@", "vars": "@NVRAM@",
          "template": "@NVRAM_TEMPLATE@", "tpm": "@TPM_DIR@"}
REQUIREMENTS = {"qemu": "10.2", "libvirt": "12.0", "swtpm": "0.10.1", "libtpms": "0.10.2"}
HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_. +\-]{0,127}\Z")


def fail(message):
    raise core.FieldstationError(message)


def parse_xml(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_PROFILE:
        fail("The portable domain profile is missing or too large.")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        fail("XML entity and document type declarations are not supported.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise core.FieldstationError(f"Invalid portable domain XML: {exc}") from exc
    if any(not isinstance(node.tag, str) or "{" in node.tag or
           any("{" in key for key in node.attrib) for node in root.iter()):
        fail("Namespaced XML and QEMU command-line overrides are unsupported.")
    return root


def profile_hash(text):
    """Hash XML semantics with stable attribute order and insignificant spacing."""
    root = parse_xml(text)
    canonical = ET.canonicalize(ET.tostring(root, encoding="unicode"), strip_text=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _serialize(root):
    for node in root.iter():
        node.text = node.text.strip() if node.text and node.text.strip() else None
        node.tail = None
    return ET.tostring(root, encoding="unicode") + "\n"


def _shape(node, attributes=(), children=(), *, text=False):
    unexpected = set(node.attrib) - set(attributes)
    if unexpected:
        fail(f"Unsupported {node.tag} attribute: {sorted(unexpected)[0]}.")
    for child in node:
        if child.tag not in children:
            fail(f"Unsupported guest element {node.tag}/{child.tag}; it would not be preserved safely.")
    if not text and node.text and node.text.strip():
        fail(f"Unexpected text in guest element {node.tag}.")
    if any(child.tail and child.tail.strip() for child in node):
        fail(f"Unexpected text between {node.tag} elements.")


def _single(node, name, *, optional=False):
    matches = node.findall(name)
    if len(matches) != 1:
        if optional and not matches:
            return None
        fail(f"Expected one {name} in {node.tag}.")
    return matches[0]


def _attrs(node, expected):
    for key, value in expected.items():
        if node.get(key) != value:
            fail(f"The preserved {node.tag} must keep {key}={value}.")


def _positive(value, label, maximum=2**31):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value) or not 0 < int(value) <= maximum:
        fail(f"Invalid {label} in the portable domain.")


def _absolute(value, label):
    if (not isinstance(value, str) or not value.startswith("/") or "\x00" in value or
            "@" in value or any(ord(char) < 32 for char in value)):
        fail(f"The source {label} must be an ordinary absolute path.")


def _address(node):
    kind = node.get("type")
    keys = {"pci": {"type", "domain", "bus", "slot", "function", "multifunction"},
            "usb": {"type", "bus", "port"},
            "drive": {"type", "controller", "bus", "target", "unit"}}
    if kind not in keys:
        fail("Unsupported guest device address type.")
    _shape(node, keys[kind])
    for key, value in node.attrib.items():
        if key == "type":
            continue
        if key == "multifunction":
            if value not in ("on", "off"):
                fail("Invalid PCI multifunction setting.")
        elif not re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+(?:\.[0-9]+)*)", value):
            fail("Invalid guest device address.")


def _base_identity(config):
    if not isinstance(config, dict) or not isinstance(config.get("vm"), dict):
        fail("Portable VM settings must be an object.")
    vm = config["vm"]
    source = vm.get("source_libvirt")
    if not isinstance(source, dict) or source.get("connection") != "qemu:///session":
        fail("Portable Fieldstation must preserve its source user-session provenance.")
    if not isinstance(source.get("host"), str) or not source["host"]:
        fail("The portable guest's original host provenance is missing.")
    if not isinstance(source.get("domain"), str) or not NAME_RE.fullmatch(source["domain"]):
        fail("Invalid preserved domain name.")
    for label, value in (("kit", config.get("kit_id")), ("guest", vm.get("uuid"))):
        try:
            if not isinstance(value, str) or str(uuid.UUID(value)) != value:
                raise ValueError()
        except (ValueError, AttributeError) as exc:
            raise core.FieldstationError(f"Invalid canonical {label} UUID.") from exc
    if vm.get("architecture") != "x86_64" or vm.get("machine") != "pc-q35-10.2" or vm.get("format") != "raw":
        fail("This portable profile requires the existing x86_64 pc-q35-10.2 raw-disk guest.")
    if vm.get("disk_bus") != "virtio" or vm.get("nic_model") != "virtio-net-pci":
        fail("This portable guest must retain its virtio disk and network devices.")
    if not isinstance(vm.get("mac"), str) or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", vm["mac"]):
        fail("The portable guest MAC address is invalid.")
    return vm


def _validate_tree(root, config, *, tokenized=False):
    vm = _base_identity(config)
    if root.tag != "domain":
        fail("The portable XML root must be a domain.")
    _shape(root, ("type",), ("name", "uuid", "memory", "currentMemory", "vcpu", "os", "features",
                            "cpu", "clock", "on_poweroff", "on_reboot", "on_crash", "pm", "devices"))
    _attrs(root, {"type": "kvm"})
    for tag, value in (("name", vm["source_libvirt"]["domain"]), ("uuid", vm["uuid"])):
        node = _single(root, tag)
        _shape(node, text=True)
        if node.text != value:
            fail(f"The preserved guest {tag} no longer matches this kit.")
    for tag in ("memory", "currentMemory"):
        node = _single(root, tag)
        _shape(node, ("unit",), text=True)
        _attrs(node, {"unit": "KiB"})
        _positive(node.text, tag)
    if int(root.findtext("currentMemory")) > int(root.findtext("memory")):
        fail("Current memory exceeds maximum guest memory.")
    cpu_count = _single(root, "vcpu")
    _shape(cpu_count, ("placement",), text=True)
    _attrs(cpu_count, {"placement": "static"})
    _positive(cpu_count.text, "vCPU count", 4096)
    operating = _single(root, "os")
    _shape(operating, ("firmware",), ("type", "firmware", "loader", "nvram", "boot"))
    if operating.get("firmware") not in (None, "efi"):
        fail("The source guest must retain EFI firmware.")
    kind = _single(operating, "type")
    _shape(kind, ("arch", "machine"), text=True)
    _attrs(kind, {"arch": "x86_64", "machine": vm["machine"]})
    if kind.text != "hvm":
        fail("The guest must remain a full-system VM.")
    selection = _single(operating, "firmware", optional=True)
    if selection is not None:
        _shape(selection, children=("feature",))
        names = []
        for feature in selection:
            _shape(feature, ("enabled", "name"))
            if feature.get("name") not in ("enrolled-keys", "secure-boot") or feature.get("enabled") != "yes":
                fail("Unsupported or disabled source firmware security feature.")
            names.append(feature.get("name"))
        if len(names) != len(set(names)):
            fail("Duplicate firmware feature selectors.")
    loader, nvram = _single(operating, "loader"), _single(operating, "nvram")
    _shape(loader, ("readonly", "secure", "type", "format"), text=True)
    _attrs(loader, {"readonly": "yes", "secure": "yes", "type": "pflash", "format": "raw"})
    _shape(nvram, ("template", "templateFormat", "format"), text=True)
    _attrs(nvram, {"format": "raw", "templateFormat": "raw"})
    boot = _single(operating, "boot")
    _shape(boot, ("dev",))
    _attrs(boot, {"dev": "hd"})
    features = _single(root, "features")
    _shape(features, children=("acpi", "apic", "smm"))
    for feature in ("acpi", "apic"):
        _shape(_single(features, feature))
    smm = _single(features, "smm")
    _shape(smm, ("state",))
    _attrs(smm, {"state": "on"})
    cpu = _single(root, "cpu")
    _shape(cpu, ("mode", "check"))
    _attrs(cpu, {"mode": "host-model", "check": "partial"})
    clock = _single(root, "clock", optional=True)
    if clock is not None:
        _shape(clock, ("offset",), ("timer",))
        _attrs(clock, {"offset": "utc"})
        for timer in clock:
            _shape(timer, ("name", "tickpolicy", "present"))
            expected = {"rtc": {"name": "rtc", "tickpolicy": "catchup"},
                        "pit": {"name": "pit", "tickpolicy": "delay"},
                        "hpet": {"name": "hpet", "present": "no"}}.get(timer.get("name"))
            if expected is None or timer.attrib != expected:
                fail("Unsupported source clock configuration.")
    for tag, value in (("on_poweroff", "destroy"), ("on_reboot", "restart"), ("on_crash", "destroy")):
        node = _single(root, tag, optional=True)
        if node is not None:
            _shape(node, text=True)
            if node.text != value:
                fail(f"Unsupported guest lifecycle policy: {tag}.")
    pm = _single(root, "pm", optional=True)
    if pm is not None:
        _shape(pm, children=("suspend-to-mem", "suspend-to-disk"))
        for node in pm:
            _shape(node, ("enabled",))
            _attrs(node, {"enabled": "no"})
    devices = _single(root, "devices")
    _shape(devices, children=("emulator", "disk", "controller", "interface", "serial", "console", "input",
                             "tpm", "graphics", "audio", "video", "watchdog", "memballoon"))
    emulator = _single(devices, "emulator")
    _shape(emulator, text=True)
    if emulator.text != "/usr/bin/qemu-system-x86_64":
        fail("The portable profile requires the trusted installed QEMU emulator path.")
    disks = devices.findall("disk")
    if len(disks) != 2 or sorted(node.get("device", "") for node in disks) != ["cdrom", "disk"]:
        fail("Expected one raw guest disk and one empty optical drive.")
    disk_source = None
    for disk in disks:
        _shape(disk, ("type", "device"), ("driver", "source", "target", "readonly", "address"))
        _attrs(disk, {"type": "file"})
        driver, target = _single(disk, "driver"), _single(disk, "target")
        _shape(driver, ("name", "type"))
        _attrs(driver, {"name": "qemu", "type": "raw"})
        _shape(target, ("dev", "bus"))
        if disk.get("device") == "disk":
            _attrs(target, {"dev": "vda", "bus": "virtio"})
            if disk.find("readonly") is not None:
                fail("The source guest disk unexpectedly became read-only.")
            disk_source = _single(disk, "source")
            _shape(disk_source, ("file",))
        else:
            _attrs(target, {"dev": "sda", "bus": "sata"})
            _shape(_single(disk, "readonly"))
            if disk.find("source") is not None:
                fail("Remove the source VM's attached optical media before export.")
        for address in disk.findall("address"):
            _address(address)
    for controller in devices.findall("controller"):
        _shape(controller, ("type", "index", "model"), ("model", "target", "master", "address"))
        kind, model = controller.get("type"), controller.get("model")
        if (kind == "pci" and model in ("pcie-root", "pcie-root-port")) or (kind == "sata" and model is None):
            pass
        elif kind != "usb" or model not in ("ich9-ehci1", "ich9-uhci1", "ich9-uhci2", "ich9-uhci3"):
            fail("Unsupported guest controller.")
        if not re.fullmatch(r"[0-9]+", controller.get("index", "")):
            fail("Invalid guest controller index.")
        for child in controller:
            if child.tag == "address":
                _address(child)
            elif child.tag == "model":
                _shape(child, ("name",))
                _attrs(child, {"name": "pcie-root-port"})
            elif child.tag == "target":
                _shape(child, ("chassis", "port"))
                if any(not re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", value) for value in child.attrib.values()):
                    fail("Invalid root-port target.")
            else:
                _shape(child, ("startport",))
                if child.get("startport") not in ("0", "2", "4"):
                    fail("Unsupported USB controller master port.")
    interface = _single(devices, "interface")
    _shape(interface, ("type",), ("mac", "model", "address"))
    _attrs(interface, {"type": "user"})
    mac, model = _single(interface, "mac"), _single(interface, "model")
    _shape(mac, ("address",))
    if mac.get("address", "").lower() != vm["mac"].lower():
        fail("The preserved network identity changed.")
    _shape(model, ("type",))
    _attrs(model, {"type": "virtio"})
    for address in interface.findall("address"):
        _address(address)
    for tag in ("serial", "console"):
        for device in devices.findall(tag):
            _shape(device, ("type",), ("target",))
            _attrs(device, {"type": "pty"})
            target = _single(device, "target")
            _shape(target, ("type", "port"), ("model",) if tag == "serial" else ())
            _attrs(target, {"type": "isa-serial" if tag == "serial" else "serial", "port": "0"})
            for model in target:
                _shape(model, ("name",))
                _attrs(model, {"name": "isa-serial"})
    for device in devices.findall("input"):
        _shape(device, ("type", "bus"), ("address",))
        if (device.get("type"), device.get("bus")) not in (("tablet", "usb"), ("mouse", "ps2"), ("keyboard", "ps2")):
            fail("Unsupported guest input device.")
        for address in device:
            _address(address)
    tpm = _single(devices, "tpm")
    _shape(tpm, ("model",), ("backend",))
    _attrs(tpm, {"model": "tpm-crb"})
    backend = _single(tpm, "backend")
    _shape(backend, ("type", "version", "persistent_state"), ("source",))
    _attrs(backend, {"type": "emulator", "version": "2.0"})
    if backend.get("persistent_state") not in (None, "yes"):
        fail("The TPM state must persist after guest shutdown.")
    tpm_source = _single(backend, "source", optional=not tokenized)
    if tpm_source is not None:
        _shape(tpm_source, ("type", "path"))
        _attrs(tpm_source, {"type": "dir"})
    graphics = _single(devices, "graphics")
    _shape(graphics, ("type", "port", "autoport", "listen"), ("listen",))
    _attrs(graphics, {"type": "vnc", "port": "-1", "autoport": "yes", "listen": "127.0.0.1"})
    listener = _single(graphics, "listen", optional=True)
    if listener is not None:
        _shape(listener, ("type", "address"))
        _attrs(listener, {"type": "address", "address": "127.0.0.1"})
    for audio in devices.findall("audio"):
        _shape(audio, ("id", "type"))
        _attrs(audio, {"id": "1", "type": "none"})
    for video in devices.findall("video"):
        _shape(video, children=("model", "address"))
        model = _single(video, "model")
        _shape(model, ("type", "heads", "primary"))
        _attrs(model, {"type": "virtio", "heads": "1", "primary": "yes"})
        for address in video.findall("address"):
            _address(address)
    for tag, attrs in (("watchdog", {"model": "itco", "action": "reset"}),
                       ("memballoon", {"model": "virtio"})):
        for device in devices.findall(tag):
            _shape(device, attrs, ("address",))
            _attrs(device, attrs)
            for address in device:
                _address(address)
    paths = {"disk": disk_source.get("file"), "code": loader.text, "vars": nvram.text,
             "template": nvram.get("template"), "tpm": tpm_source.get("path") if tpm_source is not None else None}
    for label, value in paths.items():
        if tokenized:
            if value != TOKENS[label]:
                fail(f"The portable profile's {label} token is invalid.")
        elif label != "tpm" or value is not None:
            _absolute(value, label)
    if tokenized:
        if operating.get("firmware") is not None or selection is not None or backend.get("persistent_state") != "yes":
            fail("The portable profile must use explicit firmware and persistent TPM state.")
        expected = set(TOKENS.values())
        for node in root.iter():
            for value in list(node.attrib.values()) + ([node.text] if node.text else []):
                if "@" in value and value not in expected:
                    fail("Unexpected substitution token in the portable profile.")
    return paths


def _normalize(root):
    operating = root.find("os")
    operating.attrib.pop("firmware", None)
    selection = operating.find("firmware")
    if selection is not None:
        operating.remove(selection)
    operating.find("loader").text = TOKENS["code"]
    nvram = operating.find("nvram")
    nvram.text, nvram.attrib["template"] = TOKENS["vars"], TOKENS["template"]
    root.find("devices/disk[@device='disk']/source").set("file", TOKENS["disk"])
    backend = root.find("devices/tpm/backend")
    backend.set("persistent_state", "yes")
    source = backend.find("source")
    if source is None:
        source = ET.SubElement(backend, "source")
    source.attrib = {"type": "dir", "path": TOKENS["tpm"]}
    graphics = root.find("devices/graphics")
    if graphics.find("listen") is None:
        ET.SubElement(graphics, "listen", {"type": "address", "address": "127.0.0.1"})
    return root


def make_profile(source_xml, config):
    root = parse_xml(source_xml)
    paths = _validate_tree(root, config)
    if paths["disk"] != config["vm"].get("source_disk"):
        fail("The source disk path differs from the exact path pinned during import.")
    root = _normalize(root)
    _validate_tree(root, config, tokenized=True)
    return _serialize(root)


def _relative(value, label):
    if (not isinstance(value, str) or not value or "\\" in value or ":" in value or
            any(ord(char) < 32 for char in value)):
        fail(f"Invalid drive-relative {label} path.")
    parts = PurePosixPath(value)
    if parts.is_absolute() or ".." in parts.parts or str(parts) != value:
        fail(f"The {label} path must remain on this drive without aliases.")
    return parts


def _drive_path(drive, relative, label, *, directory=False, writable=False):
    parts = _relative(relative, label)
    try:
        root = Path(drive).resolve(strict=True)
        candidate = root
        for part in parts.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                fail(f"The portable {label} path contains a symbolic link.")
        result = candidate.resolve(strict=True)
        if not result.is_relative_to(root) or result == root:
            fail(f"The portable {label} path leaves its drive.")
        mode = result.stat().st_mode
        if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
            fail(f"The portable {label} is not a regular {'directory' if directory else 'file'}.")
        access = os.R_OK | (os.W_OK if writable else 0) | (os.X_OK if directory else 0)
        if not os.access(result, access):
            fail(f"The portable {label} is inaccessible to this user.")
        return result
    except OSError as exc:
        raise core.FieldstationError(f"The portable {label} is missing or inaccessible; no fresh state will be created.") from exc


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _config_paths(config, drive):
    vm = _base_identity(config)
    if config.get("schema_version") != 2 or vm.get("backend") != "portable-libvirt":
        fail("Expected a version 2 portable-libvirt configuration.")
    firmware, profile, tpm = vm.get("firmware"), vm.get("profile"), vm.get("tpm")
    if not all(isinstance(value, dict) for value in (firmware, profile, tpm)):
        fail("Portable firmware, profile and TPM settings are required.")
    if firmware.get("type") != "uefi" or firmware.get("secure_boot") is not True:
        fail("Portable Fieldstation must retain UEFI Secure Boot.")
    if tpm.get("model") != "tpm-crb" or tpm.get("version") != "2.0" or tpm.get("state_file") != "tpm2-00.permall":
        fail("Portable Fieldstation must retain its original TPM 2.0 CRB state.")
    if vm.get("runtime_requirements") != REQUIREMENTS:
        fail("The portable runtime requirements differ from the validated source stack.")
    for label, value in (("profile", profile.get("sha256")), ("firmware code", firmware.get("code_sha256"))):
        if not isinstance(value, str) or not HASH_RE.fullmatch(value):
            fail(f"The immutable {label} checksum is invalid.")
    size = firmware.get("vars_size")
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= 16 * 1024 * 1024:
        fail("The imported NVRAM size is invalid.")
    paths = {"disk": _drive_path(drive, vm.get("image"), "guest disk", writable=True),
             "profile": _drive_path(drive, profile.get("path"), "domain profile"),
             "code": _drive_path(drive, firmware.get("code"), "firmware code"),
             "vars": _drive_path(drive, firmware.get("vars"), "NVRAM", writable=True),
             "template": _drive_path(drive, firmware.get("template"), "NVRAM template"),
             "tpm": _drive_path(drive, tpm.get("state_dir"), "TPM directory", directory=True, writable=True)}
    paths["permanent"] = _drive_path(drive, tpm["state_dir"] + "/" + tpm["state_file"], "existing permanent TPM state", writable=True)
    for label in ("disk", "code", "template", "permanent", "profile"):
        if not paths[label].stat().st_size:
            fail(f"The portable {label} file is empty; no fresh state will be created.")
    if paths["vars"].stat().st_size != size or paths["template"].stat().st_size != size:
        fail("The imported NVRAM or its template has an unexpected size.")
    if paths["code"].stat().st_size > 32 * 1024 * 1024 or paths["profile"].stat().st_size > MAX_PROFILE:
        fail("The portable firmware or profile is unexpectedly large.")
    files = [path for name, path in paths.items() if name != "tpm"]
    for index, path in enumerate(files):
        if any(os.path.samefile(path, other) for other in files[:index]):
            fail("Guest disk, firmware, profile and TPM files must be distinct.")
    if any(path.is_relative_to(paths["tpm"]) for key, path in paths.items() if key not in ("tpm", "permanent")):
        fail("The TPM directory must contain only its own state.")
    for entry in paths["tpm"].iterdir():
        if entry.is_symlink() or not entry.is_file():
            fail("The TPM directory contains an unsupported link or non-file entry.")
    if _sha(paths["code"]) != firmware["code_sha256"]:
        fail("The portable firmware code differs from the imported immutable copy.")
    return paths


def _read_profile(config, paths):
    try:
        text = paths["profile"].read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise core.FieldstationError("Cannot read the portable domain profile.") from exc
    if profile_hash(text) != config["vm"]["profile"]["sha256"]:
        fail("The portable domain profile changed after enrollment.")
    _validate_tree(parse_xml(text), config, tokenized=True)
    return text


def validate_config(config, drive):
    paths = _config_paths(config, drive)
    _read_profile(config, paths)
    return config


def load_profile(config, drive):
    return _read_profile(config, _config_paths(config, drive))


def layout_hash(config):
    """Pin immutable identities and paths locally, without pinning mutable state.

    The tokenized XML hash alone cannot distinguish a different disk/state path
    or a substituted firmware image whose checksum was also edited on the USB.
    This digest belongs in the trusted per-host binding, not another USB field.
    """
    vm = _base_identity(config)
    if config.get("schema_version") != 2 or vm.get("backend") != "portable-libvirt":
        fail("Only the version 2 portable layout can be enrolled.")
    selected = {"schema_version": 2, "kit_id": config["kit_id"],
                "vm": {key: vm.get(key) for key in
                       ("backend", "uuid", "architecture", "format", "machine", "disk_bus", "nic_model",
                        "image", "source_disk", "source_libvirt", "runtime_requirements")}}
    selected["vm"]["mac"] = vm["mac"].lower()
    groups = {"profile": ("path", "sha256"),
              "firmware": ("type", "secure_boot", "code", "code_sha256", "vars", "vars_size", "template"),
              "tpm": ("model", "version", "state_dir", "state_file")}
    for group, keys in groups.items():
        original = vm.get(group)
        if not isinstance(original, dict) or any(key not in original for key in keys):
            fail(f"The portable {group} layout is incomplete.")
        selected["vm"][group] = {key: original[key] for key in keys}
    for label, relative in (("image", vm["image"]), ("profile", vm["profile"]["path"]),
                            ("firmware", vm["firmware"]["code"]), ("NVRAM", vm["firmware"]["vars"]),
                            ("template", vm["firmware"]["template"]), ("TPM", vm["tpm"]["state_dir"])):
        _relative(relative, label)
    for value in (vm["profile"]["sha256"], vm["firmware"]["code_sha256"]):
        if not isinstance(value, str) or not HASH_RE.fullmatch(value):
            fail("Invalid immutable checksum in the portable layout.")
    try:
        encoded = json.dumps(selected, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise core.FieldstationError("Invalid value in the portable layout.") from exc
    return hashlib.sha256(encoded).hexdigest()


def render_profile(config, drive, ram_mib, vcpus, *, guest_root=None, container=False):
    paths = _config_paths(config, drive)
    root = parse_xml(_read_profile(config, paths))
    for value, label, maximum in ((ram_mib, "RAM", 2**21), (vcpus, "vCPU", 4096)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= maximum:
            fail(f"Invalid selected {label} amount.")
    if container:
        if str(guest_root) != "/fieldstation-drive":
            fail("Container storage must use the prepared /fieldstation-drive mount.")
        vm, firmware, tpm = config["vm"], config["vm"]["firmware"], config["vm"]["tpm"]
        paths = {key: PurePosixPath(guest_root) / relative for key, relative in
                 (("disk", vm["image"]), ("code", firmware["code"]), ("vars", firmware["vars"]),
                  ("template", firmware["template"]), ("tpm", tpm["state_dir"]))}
    elif guest_root is not None and Path(guest_root).resolve() != Path(drive).resolve():
        fail("Native storage must use the verified external-drive mount.")
    for tag in ("memory", "currentMemory"):
        root.find(tag).text = str(ram_mib * 1024)
    root.find("vcpu").text = str(vcpus)
    root.find("devices/disk[@device='disk']/source").set("file", str(paths["disk"]))
    root.find("os/loader").text = str(paths["code"])
    nvram = root.find("os/nvram")
    nvram.text = str(paths["vars"])
    nvram.set("template", str(paths["template"]))
    root.find("devices/tpm/backend/source").set("path", str(paths["tpm"]))
    if container:
        graphics = root.find("devices/graphics")
        graphics.set("port", "5900")
        graphics.set("autoport", "no")
        graphics.set("listen", "0.0.0.0")
        graphics.find("listen").set("address", "0.0.0.0")
    return _serialize(root)


def validate_native_definition(xml, config, drive):
    paths = _config_paths(config, drive)
    expected = parse_xml(_read_profile(config, paths))
    root = parse_xml(xml)
    actual = _validate_tree(root, config)
    if root.find("devices/tpm/backend").get("persistent_state") != "yes":
        fail("The native definition does not preserve portable TPM state.")
    for label, value in actual.items():
        try:
            if value is None or not os.path.samefile(value, paths[label]):
                fail(f"The native VM still references different {label} state. Re-enroll this host before starting it.")
        except OSError as exc:
            raise core.FieldstationError(f"The native VM's canonical {label} state is missing.") from exc
    normalized = _normalize(copy.deepcopy(root))
    for tag in ("memory", "currentMemory", "vcpu"):
        normalized.find(tag).text = expected.findtext(tag)
    if profile_hash(_serialize(normalized)) != profile_hash(_serialize(expected)):
        fail("The native VM's non-resource hardware differs from the enrolled portable profile.")
    return root


def check_binding(config, host_config):
    vm = _base_identity(config)
    if platform.system() != "Linux" or core.native_host_arch() != "x86_64":
        fail("This preserved portable guest currently requires a prepared Linux x86_64 host.")
    if not isinstance(host_config, dict):
        fail("This host has not been enrolled for the portable guest.")
    binding = host_config.get("portable_binding")
    if (not isinstance(binding, dict) or type(binding.get("schema_version")) is not int or
            binding.get("schema_version") != 1):
        fail("This host has not been enrolled for the portable guest.")
    common = {"schema_version", "runtime", "host", "uid", "domain", "uuid", "profile_sha256", "layout_sha256", "kit_id"}
    runtime = binding.get("runtime")
    allowed = common | ({"connection"} if runtime == "native" else {"runtime_manifest"})
    if runtime not in ("native", "docker") or set(binding) != allowed:
        fail("The local portable-runtime binding is invalid.")
    expected = {"host": platform.node(), "domain": vm["source_libvirt"]["domain"], "uuid": vm["uuid"],
                "kit_id": config["kit_id"], "profile_sha256": vm.get("profile", {}).get("sha256"),
                "layout_sha256": layout_hash(config)}
    if host_config.get("kit_id") != config["kit_id"] or any(binding.get(key) != value for key, value in expected.items()):
        fail("This host's approved guest/profile identity no longer matches the drive. Re-enroll it.")
    uid = binding.get("uid")
    if isinstance(uid, bool) or not isinstance(uid, int) or uid != os.getuid():
        fail("Use the desktop user account that prepared this portable VM host.")
    if runtime == "native":
        if binding.get("connection") != "qemu:///session":
            fail("Only the enrolled native user-session libvirt connection is supported.")
    else:
        _absolute(binding.get("runtime_manifest"), "host runtime manifest")
    return copy.deepcopy(binding)
