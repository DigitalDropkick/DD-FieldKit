"""DDK Fieldstation: validated QEMU planning and a single-writer VM lifecycle.

Python 3.10+; standard library only. No shell command evaluation or guest edits.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import threading
import time
import uuid
from pathlib import Path, PurePosixPath

VERSION = "0.3.1"
MAX_CONFIG = 131072


class FieldstationError(Exception):
    pass


def read_json(path: Path):
    with path.open("rb") as stream:
        content = stream.read(MAX_CONFIG + 1)
    if len(content) > MAX_CONFIG:
        raise FieldstationError(f"Configuration is too large: {path.name}")
    return json.loads(content)


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def local_data_dir():
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        return root / "DigitalDropkick/Fieldstation"
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/DDK Fieldstation"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ddk-fieldstation"


def normalize_arch(arch):
    return {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64"}.get(arch.lower(), arch.lower())


def native_host_arch():
    # A translated process must not mistake an ARM machine for native x86.
    arch = normalize_arch(os.environ.get("PROCESSOR_ARCHITEW6432", platform.machine()))
    if platform.system() == "Darwin":
        result = run_capture(["sysctl", "-n", "hw.optional.arm64"], timeout=3)
        if result.returncode == 0 and result.stdout.strip() == "1":
            arch = "arm64"
    return arch


def run_capture(args, timeout=8, input_text=None):
    kwargs = {"capture_output": True, "text": True, "timeout": timeout, "input": input_text,
              "env": {**os.environ, "LC_ALL": "C", "LANG": "C"}}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        return subprocess.run([str(x) for x in args], **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(args, 127, "", str(exc))


def host_resources():
    total = available = 0
    system = platform.system()
    if system == "Linux":
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            values[parts[0].rstrip(":")] = int(parts[1]) * 1024
        total, available = values.get("MemTotal", 0), values.get("MemAvailable", 0)
    elif system == "Windows":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in
                ("total", "available", "total_page", "available_page", "total_virtual", "available_virtual", "extended")]
        memory = MemoryStatus()
        memory.length = ctypes.sizeof(memory)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            total, available = memory.total, memory.available
    elif system == "Darwin":
        result = run_capture(["sysctl", "-n", "hw.memsize"])
        if result.returncode == 0:
            total = int(result.stdout.strip())
        result = run_capture(["vm_stat"])
        match = re.search(r"page size of (\d+) bytes", result.stdout)
        if match:
            pages = 0
            for label in ("Pages free", "Pages inactive", "Pages speculative"):
                item = re.search(re.escape(label) + r":\s+(\d+)", result.stdout)
                pages += int(item.group(1)) if item else 0
            available = pages * int(match.group(1))
    total_mib, available_mib = total // (1024 * 1024), available // (1024 * 1024)
    # Keep room for the host and the emulator itself. These are limits, not a reservation.
    reserve_mib = max(2048, int(total_mib * 0.15))
    max_mib = max(0, min(int(total_mib * 0.65), available_mib - reserve_mib))
    max_mib = max_mib // 256 * 256
    return {"hostname": platform.node(), "os": system, "architecture": native_host_arch(),
            "cpu_threads": os.cpu_count() or 1, "total_mib": total_mib,
            "available_mib": available_mib, "max_ram_mib": max_mib,
            "reserve_mib": reserve_mib}


def drive_file(drive: Path, relative, *, writable=False):
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative or "\x00" in relative:
        raise FieldstationError("A VM path must be a relative path on this drive.")
    parts = PurePosixPath(relative)
    if parts.is_absolute() or ".." in parts.parts:
        raise FieldstationError("A VM path cannot leave the external drive.")
    root = drive.resolve(strict=True)
    resolved = (root / relative).resolve(strict=True)
    if not resolved.is_relative_to(root) or not stat.S_ISREG(resolved.stat().st_mode):
        raise FieldstationError("Only regular VM files inside the external drive are supported.")
    if not os.access(resolved, os.R_OK) or (writable and not os.access(resolved, os.W_OK)):
        raise FieldstationError(f"File is not accessible with the needed permissions: {relative}")
    return resolved


def load_config(drive: Path):
    path = drive / "Fieldstation/fieldstation.json"
    if not path.is_file():
        raise FieldstationError("First configure the existing VM on Acer using SETUP-Linux.sh. No fieldstation.json was found on this drive.")
    config = read_json(path)
    if not isinstance(config, dict) or config.get("schema_version") not in (1, 2):
        raise FieldstationError("Unsupported configuration schema.")
    try:
        parsed_id = str(uuid.UUID(config["kit_id"]))
        if parsed_id != config["kit_id"]:
            raise ValueError("Use the canonical lowercase UUID spelling.")
    except (KeyError, ValueError, AttributeError) as exc:
        raise FieldstationError("Invalid or missing kit identity.") from exc
    vm = config.get("vm", {})
    if not isinstance(vm, dict) or not isinstance(config.get("defaults", {}), dict):
        raise FieldstationError("VM settings and resource defaults must be JSON objects.")
    backend = vm.get("backend", "qemu")
    if backend not in ("qemu", "libvirt", "portable-libvirt"):
        raise FieldstationError("Unknown VM backend. Run the matching host setup again.")
    if (config["schema_version"] == 2) != (backend == "portable-libvirt"):
        raise FieldstationError("The portable-state backend requires its own configuration schema.")
    if not isinstance(vm.get("source_libvirt", {}), dict):
        raise FieldstationError("The source VM reference must be a JSON object.")
    source = vm.get("source_libvirt", {})
    if source and (source.get("connection") not in ("qemu:///system", "qemu:///session") or
                   not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. +\-]{0,127}", str(source.get("domain", "")))):
        raise FieldstationError("The source VM must reference a local system/user libvirt connection and a normal domain name.")
    if vm.get("architecture") != "x86_64":
        raise FieldstationError("This release supports the existing x86_64 guest only.")
    if vm.get("format") not in ("raw", "qcow2"):
        raise FieldstationError("Supported VM disk formats are raw and qcow2.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", str(vm.get("machine", ""))):
        raise FieldstationError("The imported x86 machine type is invalid or missing.")
    if vm.get("disk_bus") not in ("virtio", "sata", "ide"):
        raise FieldstationError("Unsupported disk controller. Recheck the original VM definition.")
    if vm.get("nic_model") not in ("virtio-net-pci", "e1000", "e1000e", "rtl8139"):
        raise FieldstationError("Unsupported network device model.")
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", str(vm.get("mac", ""))):
        raise FieldstationError("A valid persistent virtual NIC MAC is required.")
    if vm.get("uuid"):
        uuid.UUID(vm["uuid"])
    disk = drive_file(drive, vm.get("image"), writable=True)
    if disk.stat().st_size == 0:
        raise FieldstationError("The guest disk image is empty.")
    firmware = vm.get("firmware", {})
    if not isinstance(firmware, dict):
        raise FieldstationError("Firmware settings must be a JSON object.")
    if firmware.get("type") not in ("bios", "uefi"):
        raise FieldstationError("Firmware must match the imported BIOS or UEFI definition.")
    if backend == "portable-libvirt":
        from portable_profile import validate_config
        return validate_config(config, drive)
    if backend == "libvirt":
        if (source.get("connection") != "qemu:///session" or
                not isinstance(source.get("host"), str) or not source["host"] or
                not vm.get("uuid") or firmware.get("managed_by") != "libvirt"):
            raise FieldstationError("The libvirt profile must identify its original user-session VM and host-managed firmware.")
        source_disk = vm.get("source_disk")
        if not isinstance(source_disk, str) or not source_disk.startswith("/") or "\x00" in source_disk:
            raise FieldstationError("The libvirt profile needs the imported source disk path.")
        return config
    if firmware.get("secure_boot"):
        raise FieldstationError("Secure Boot guests require additional validated setup and are not supported by this importer.")
    if firmware["type"] == "uefi":
        code = drive_file(drive, firmware.get("code"))
        variables = drive_file(drive, firmware.get("vars"), writable=True)
        if code == variables or disk in (code, variables):
            raise FieldstationError("Firmware, variables and guest disk must be separate files.")
        for key, actual in (("code", code), ("vars", variables)):
            expected_size = firmware.get(key + "_size")
            if expected_size and actual.stat().st_size != expected_size:
                raise FieldstationError(f"The imported firmware {key} size has changed.")
    return config


def find_qemu(drive: Path, host_config=None):
    host_config = host_config or {}
    candidates = []
    if host_config.get("qemu_path"):
        candidate = Path(host_config["qemu_path"])
        if not candidate.is_absolute():
            raise FieldstationError("The installed host QEMU path must be absolute.")
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            raise FieldstationError("The prepared host's trusted QEMU runtime is missing. Repair host setup; automatic prompts will not substitute a runtime from the inserted drive.")
        return str(candidate.resolve())
    executable = "qemu-system-x86_64.exe" if os.name == "nt" else "qemu-system-x86_64"
    found = shutil.which(executable)
    if found:
        candidates.append(Path(found))
    if os.name == "nt":
        candidates.extend([Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "qemu" / executable,
                           drive / "Fieldstation/runtime/windows-x86_64/qemu" / executable])
    else:
        tag = "macos" if platform.system() == "Darwin" else "linux"
        candidates.extend([Path("/opt/homebrew/bin") / executable, Path("/usr/local/bin") / executable,
                           drive / f"Fieldstation/runtime/{tag}-{native_host_arch()}/bin" / executable])
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
    raise FieldstationError("QEMU is missing. Prepare this host with the matching SETUP script, or supply the documented portable runtime.")


def preferred_accelerator(system, host_arch):
    if normalize_arch(host_arch) != "x86_64":
        return "tcg"
    return {"Linux": "kvm", "Windows": "whpx", "Darwin": "hvf"}.get(system, "tcg")


def probe_qemu(qemu, machine, resources):
    machines = run_capture([qemu, "-machine", "help"])
    names = {line.split()[0] for line in machines.stdout.splitlines() if line.strip()}
    if machines.returncode or machine not in names:
        raise FieldstationError(f"This QEMU does not provide the imported machine type '{machine}'. Install a compatible QEMU version; the launcher will not silently substitute hardware.")
    accel = preferred_accelerator(resources["os"], resources["architecture"])
    failures = []
    # A stopped, diskless probe actually initializes the backend; no guest is booted.
    for candidate in dict.fromkeys((accel, "tcg")):
        args = [qemu, "-machine", machine, "-accel", candidate, "-cpu", "max" if candidate == "tcg" else "host", "-m", "64", "-S",
                "-nodefaults", "-display", "none", "-monitor", "none", "-serial", "none", "-qmp", "stdio"]
        commands = '{"execute":"qmp_capabilities"}\n{"execute":"quit"}\n'
        result = run_capture(args, timeout=12, input_text=commands)
        if result.returncode == 0 and '"QMP"' in result.stdout:
            return {"accelerator": candidate, "hardware_accelerated": candidate != "tcg",
                    "notes": failures,
                    "architecture_note": "This x86 VM needs slower software emulation on Apple Silicon / ARM hosts." if resources["architecture"] != "x86_64" else ""}
        failures.append(f"{candidate}: {(result.stderr or result.stdout).strip()[-700:]}")
    raise FieldstationError("No usable QEMU accelerator. " + " | ".join(failures))


def check_original_domain(config):
    source = config["vm"].get("source_libvirt", {})
    if source.get("host") != platform.node() or not source.get("domain"):
        return
    virsh = shutil.which("virsh")
    if not virsh:
        raise FieldstationError("Cannot check the original VM on this host because virsh is missing. Install libvirt-clients before starting it here.")
    result = run_capture([virsh, "-c", source.get("connection", "qemu:///system"), "domstate", source["domain"]])
    if result.returncode:
        raise FieldstationError("Cannot verify that the original libvirt VM is shut off. Check its connection/permissions before starting a second instance. " + result.stderr.strip()[-400:])
    if result.stdout.strip().lower() != "shut off":
        raise FieldstationError("The original libvirt VM is not shut off. Shut it down normally first.")
    info = run_capture([virsh, "-c", source.get("connection", "qemu:///system"), "dominfo", source["domain"]])
    if info.returncode or not re.search(r"^Managed save:\s+no\s*$", info.stdout, re.M | re.I):
        raise FieldstationError("Cannot confirm that the original VM has no managed-save state. Resume it with its original manager and shut it down normally before portable launch.")


def validate_resources(ram, cpus, resources):
    if isinstance(ram, bool) or isinstance(cpus, bool) or not isinstance(ram, int) or not isinstance(cpus, int):
        raise FieldstationError("RAM and CPU selections must be whole numbers.")
    if ram < 1024 or ram > resources["max_ram_mib"]:
        raise FieldstationError(f"Select 1024–{resources['max_ram_mib']} MiB, leaving memory for the host. Close other applications if needed.")
    if cpus < 1 or cpus > min(resources["cpu_threads"], 64):
        raise FieldstationError("CPU selection exceeds the host's available logical processors.")


def choose_display(qemu, system):
    result = run_capture([qemu, "-display", "help"])
    available = set(re.findall(r"^\s*([a-z0-9-]+)\s*$", result.stdout, re.M))
    preferences = ("cocoa", "sdl", "gtk") if system == "Darwin" else ("gtk", "sdl")
    for backend in preferences:
        if backend in available:
            return backend + ",window-close=off" if backend in ("gtk", "sdl") else backend
    raise FieldstationError("This QEMU has no supported desktop renderer. Install its GUI package, or choose background mode for configured remote access.")


def validate_disk_format(qemu, drive, vm):
    image_tool = str(Path(qemu).with_name("qemu-img.exe" if os.name == "nt" else "qemu-img"))
    if not Path(image_tool).is_file():
        image_tool = shutil.which("qemu-img")
    if not image_tool:
        raise FieldstationError("qemu-img is required to verify the disk format and backing files before launch.")
    result = run_capture([image_tool, "info", "--output=json", str(drive_file(drive, vm["image"]))], timeout=15)
    if result.returncode:
        raise FieldstationError("Cannot inspect the image. It may already be in use. " + result.stderr.strip()[-500:])
    data = json.loads(result.stdout)
    if data.get("format") != vm["format"]:
        raise FieldstationError("The image's actual format differs from the imported configuration.")
    if data.get("backing-filename") or data.get("full-backing-filename") or data.get("encrypted"):
        raise FieldstationError("Backing chains and QEMU-encrypted images need additional configuration and are not supported in this release.")
    if data.get("format-specific", {}).get("data", {}).get("data-file"):
        raise FieldstationError("An external qcow2 data file is not supported by this self-contained disk configuration.")
    if data.get("snapshots"):
        raise FieldstationError("This image includes saved VM snapshots. Review its current disk state before portable use.")


def build_command(qemu, drive, config, ram, cpus, mode, accelerator, resources):
    if config["vm"].get("backend", "qemu") != "qemu":
        raise FieldstationError("This VM must be started by its existing libvirt backend, which preserves its TPM and firmware.")
    validate_resources(ram, cpus, resources)
    if mode not in ("desktop", "background"):
        raise FieldstationError("Choose desktop or background mode.")
    vm = config["vm"]
    machine = vm["machine"]
    arguments = [qemu, "-name", "DDK-Fieldstation", "-accel", accelerator,
                 "-cpu", "max" if accelerator == "tcg" else "host", "-m", str(ram),
                 "-smp", str(cpus), "-qmp", "stdio", "-monitor", "none", "-serial", "none"]
    # JSON block devices preserve arbitrary spaces/commas in paths without QEMU option injection.
    def block_file(name, filename, driver="raw", read_only=False):
        file_node = {"driver": "file", "filename": str(filename), "node-name": name + "-file"}
        format_node = {"driver": driver, "file": name + "-file", "node-name": name}
        if read_only:
            file_node["read-only"] = True
            format_node["read-only"] = True
        arguments.extend(["-blockdev", json.dumps(file_node), "-blockdev", json.dumps(format_node)])
    firmware = vm["firmware"]
    if firmware["type"] == "uefi":
        block_file("fwcode", drive_file(drive, firmware["code"]), read_only=True)
        block_file("fwvars", drive_file(drive, firmware["vars"], writable=True))
        machine += ",pflash0=fwcode,pflash1=fwvars"
    arguments.extend(["-machine", machine])
    block_file("guestdisk", drive_file(drive, vm["image"], writable=True), vm["format"])
    bus = vm["disk_bus"]
    if bus == "virtio":
        arguments.extend(["-device", "virtio-blk-pci,drive=guestdisk,bootindex=1"])
    elif bus == "sata":
        if "q35" in vm["machine"]:
            arguments.extend(["-device", "ide-hd,drive=guestdisk,bus=ide.0,bootindex=1"])
        else:
            arguments.extend(["-device", "ich9-ahci,id=ahci", "-device", "ide-hd,drive=guestdisk,bus=ahci.0,bootindex=1"])
    elif bus == "ide":
        if "q35" in vm["machine"]:
            raise FieldstationError("IDE import on q35 is ambiguous. Check the original SATA controller configuration.")
        arguments.extend(["-device", "ide-hd,drive=guestdisk,bus=ide.0,bootindex=1"])
    arguments.extend(["-netdev", "user,id=net0", "-device", f"{vm['nic_model']},netdev=net0,mac={vm['mac']}"])
    if vm.get("uuid"):
        arguments.extend(["-uuid", str(uuid.UUID(vm["uuid"]))])
    if mode == "background":
        arguments.extend(["-display", "none"])
    else:
        arguments.extend(["-display", choose_display(qemu, resources["os"]), "-vga", "std"])
    return arguments


class DriveLock:
    def __init__(self, drive, kit_id):
        self.path = drive / "Fieldstation/state/vm-running.lock"
        self.kit_id = kit_id
        self.acquired = False
        self.token = uuid.uuid4().hex

    def acquire(self):
        if not self.path.parent.resolve().is_relative_to(self.path.parents[2].resolve()):
            raise FieldstationError("The VM state directory leaves the external drive.")
        if self.path.is_symlink():
            raise FieldstationError("The VM lock cannot be a symbolic link.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.mkdir()
        except FileExistsError as exc:
            raise FieldstationError("A VM lock already exists. Another launcher may be running, or a previous session ended unexpectedly. Verify the VM is stopped on every host before recovering the lock; never unplug a running VM.") from exc
        self.acquired = True
        try:
            write_json(self.path / "owner.json", {"kit_id": self.kit_id, "host": platform.node(),
                       "launcher_pid": os.getpid(), "token": self.token,
                       "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        except BaseException:
            # The owner record was not published. Remove only our new empty
            # directory; a partial or changed record deliberately retains it.
            try:
                self.path.rmdir()
            except OSError:
                pass
            self.acquired = False
            raise

    def release(self):
        if self.acquired:
            try:
                if self.path.is_symlink():
                    return
                owner = read_json(self.path / "owner.json")
                if not isinstance(owner, dict) or owner.get("token") != self.token or owner.get("kit_id") != self.kit_id:
                    return
                (self.path / "owner.json").unlink()
                self.path.rmdir()
            except (OSError, ValueError, FieldstationError):
                pass  # A disconnected drive must never cause force termination of the VM.
            finally:
                self.acquired = False


class VMManager:
    def __init__(self, drive, host_config=None):
        self.drive = Path(drive).resolve()
        self.host_config = host_config or {}
        if not isinstance(self.host_config, dict):
            raise FieldstationError("Installed host settings must be a JSON object.")
        self.process = None
        self.lock = None
        self.guard = threading.RLock()
        self.qmp_ready = threading.Event()
        self.shutdown_requested = False
        self.last_error = ""
        self.last_exit = None
        self.started = False
        self.probe_cache = None
        self.log_path = None
        self.log_handle = None
        self.finished = threading.Event()
        self.finished.set()
        self.expected_kit_id = self.host_config.get("kit_id")
        if not self.expected_kit_id:
            try:
                self.expected_kit_id = load_config(self.drive)["kit_id"]
            except (OSError, ValueError, FieldstationError):
                pass

    def readiness(self, force_probe=False):
        resources = host_resources()
        status = {"version": VERSION, "host": resources, "drive": str(self.drive),
                  "running": self.process is not None and self.process.poll() is None,
                  "shutdown_requested": self.shutdown_requested, "last_error": self.last_error,
                  "last_exit": self.last_exit, "started": self.started, "errors": [], "ready": False}
        status["cleanup_pending"] = not status["running"] and not self.finished.is_set()
        if self.log_path:
            status["log_path"] = str(self.log_path)
        try:
            config = load_config(self.drive)
            if self.expected_kit_id and config["kit_id"] != self.expected_kit_id:
                raise FieldstationError("This drive does not match the installed host helper's identity.")
            status["display_name"] = str(config.get("display_name", "DDK Fieldstation"))[:100]
            status["kit_id"] = config["kit_id"]
            qemu = find_qemu(self.drive, self.host_config)
            signature = (qemu, config["vm"]["machine"], resources["architecture"])
            if force_probe or self.probe_cache is None or self.probe_cache[0] != signature:
                self.probe_cache = (signature, probe_qemu(qemu, config["vm"]["machine"], resources))
            status.update(self.probe_cache[1])
            status["qemu"] = qemu
            saved = {}
            preferences = local_data_dir() / config["kit_id"] / "resources.json"
            if preferences.is_file():
                try:
                    saved = read_json(preferences)
                except (OSError, ValueError):
                    pass
            defaults = {**config.get("defaults", {}), **saved}
            status["defaults"] = {"ram_mib": max(1024, min(int(defaults.get("ram_mib", 4096)), resources["max_ram_mib"])),
                                  "vcpus": max(1, min(int(defaults.get("vcpus", 2)), resources["cpu_threads"])),
                                  "mode": defaults.get("mode", "desktop")}
            if resources["max_ram_mib"] < 1024:
                raise FieldstationError("Not enough available physical memory to start safely. Close applications and refresh.")
            if (self.drive / "Fieldstation/state/vm-running.lock").exists() and not status["running"]:
                raise FieldstationError("A VM lock already exists. Check the other launcher or the recovery instructions before continuing.")
            status["ready"] = True
        except (FieldstationError, OSError, ValueError, TypeError, KeyError) as exc:
            status["errors"].append(str(exc))
        return status

    def plan(self, ram, cpus, mode, allow_emulation=False):
        config = load_config(self.drive)
        if not self.expected_kit_id or config["kit_id"] != self.expected_kit_id:
            raise FieldstationError("The drive identity changed or was not configured when this launcher opened. Close it and reopen the correct drive's launcher.")
        resources = host_resources()
        qemu = find_qemu(self.drive, self.host_config)
        capability = probe_qemu(qemu, config["vm"]["machine"], resources)
        if capability["accelerator"] == "tcg" and not allow_emulation:
            raise FieldstationError("Hardware acceleration is unavailable. Explicitly select slower software emulation to proceed.")
        return config, build_command(qemu, self.drive, config, ram, cpus, mode, capability["accelerator"], resources)

    def start(self, ram, cpus, mode, allow_emulation=False, remember=False):
        with self.guard:
            if self.process is not None and self.process.poll() is None:
                raise FieldstationError("This VM is already running.")
            if not self.finished.is_set():
                raise FieldstationError("The previous VM is still finishing shutdown cleanup. Wait a moment before starting it again.")
            config, arguments = self.plan(ram, cpus, mode, allow_emulation)
            check_original_domain(config)
            lock = DriveLock(self.drive, config["kit_id"])
            lock.acquire()
            try:
                validate_disk_format(arguments[0], self.drive, config["vm"])
                # Recheck resources after probing, and immediately before allocating guest RAM.
                validate_resources(ram, cpus, host_resources())
                log_dir = local_data_dir() / config["kit_id"] / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                self.log_path = log_dir / (time.strftime("qemu-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6] + ".log")
                self.log_handle = self.log_path.open("w", encoding="utf-8", buffering=1)
                options = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE,
                           "stderr": self.log_handle, "text": True, "bufsize": 1, "cwd": str(self.drive)}
                if os.name == "nt":
                    options["creationflags"] = subprocess.CREATE_NO_WINDOW
                else:
                    options["start_new_session"] = True
                self.finished.clear()
                self.process = subprocess.Popen(arguments, **options)
                self.lock = lock
                self.started = True
                self.last_error = ""
                self.last_exit = None
                self.shutdown_requested = False
                self.qmp_ready.clear()
                threading.Thread(target=self._read_qmp, args=(self.process,), daemon=True).start()
                threading.Thread(target=self._wait, args=(self.process, lock, self.log_handle), daemon=True).start()
                if remember:
                    write_json(local_data_dir() / config["kit_id"] / "resources.json",
                               {"ram_mib": ram, "vcpus": cpus, "mode": mode})
            except BaseException:
                # A successfully spawned child retains its lock even if saving preferences fails.
                if self.process is None or self.process.poll() is not None:
                    lock.release()
                    self.finished.set()
                    if self.log_handle:
                        self.log_handle.close()
                raise
        return {"started": True, "pid": self.process.pid}

    def _read_qmp(self, process):
        try:
            for line in process.stdout:
                if self.process is not process:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if "QMP" in message:
                    self._send_qmp({"execute": "qmp_capabilities", "id": "enable"})
                elif message.get("id") == "enable" and "return" in message:
                    self.qmp_ready.set()
                elif "error" in message:
                    self.last_error = str(message["error"].get("desc", "QEMU management error"))
        except (OSError, ValueError):
            pass
        finally:
            process.stdout.close()

    def _send_qmp(self, message):
        with self.guard:
            if self.process is None or self.process.poll() is not None:
                raise FieldstationError("The VM is not running.")
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()

    def _wait(self, process, lock, logfile):
        code = process.wait()
        with self.guard:
            process.stdin.close()
            logfile.close()
            lock.release()
            self.last_exit = code
            if code:
                self.last_error = f"QEMU exited with code {code}. Review the log shown below."
            self.finished.set()

    def shutdown(self):
        if not self.qmp_ready.wait(5):
            raise FieldstationError("The VM management channel is not ready. Shut down from inside the guest; the launcher will not force-kill it.")
        self._send_qmp({"execute": "system_powerdown", "id": "shutdown"})
        self.shutdown_requested = True
        return {"requested": True, "message": "Graceful shutdown requested. Keep the drive connected until the VM exits."}
