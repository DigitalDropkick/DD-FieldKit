"""Control the source host's existing libvirt VM without redefining it.

The domain's firmware, TPM, controllers, and identity remain managed by libvirt.
Only one-time resource choices and the verified removable-disk path are changed.
"""
from __future__ import annotations

import json
import copy
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import threading
import time
import uuid
import xml.etree.ElementTree as ET

import core


def parse_xml(text):
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise core.FieldstationError("Unexpected XML entity declaration in the source VM.")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise core.FieldstationError(f"Cannot read the source VM definition: {exc}") from exc


def check_binding(config):
    vm = config["vm"]
    source = vm.get("source_libvirt", {})
    if platform.system() != "Linux" or core.native_host_arch() != "x86_64":
        raise core.FieldstationError("This preserved VM configuration currently runs on its prepared Linux host.")
    if source.get("connection") != "qemu:///session":
        raise core.FieldstationError("This libvirt backend supports the existing user's qemu:///session connection only.")
    if source.get("host") != platform.node():
        raise core.FieldstationError("This VM's TPM and firmware state are managed on its original host. Prepare this computer with the same state before using it here.")
    source_uid = source.get("uid")
    if source_uid is not None and (isinstance(source_uid, bool) or not isinstance(source_uid, int) or source_uid != os.getuid()):
        raise core.FieldstationError("Use the original user account for this qemu:///session VM; its recorded user ID differs from this process.")
    if not source.get("domain"):
        raise core.FieldstationError("The source VM name is missing.")
    try:
        uuid.UUID(vm["uuid"])
    except (KeyError, ValueError, AttributeError) as exc:
        raise core.FieldstationError("The source VM UUID is invalid.") from exc


def validate_source_xml(text, config, drive):
    """Check identity and return the source tree plus its one removable disk."""
    root = parse_xml(text)
    vm = config["vm"]
    source = vm["source_libvirt"]
    if root.tag != "domain" or root.get("type") != "kvm":
        raise core.FieldstationError("The existing definition must be a KVM domain; no implicit emulation conversion is made.")
    if root.findtext("name") != source["domain"] or root.findtext("uuid") != vm["uuid"]:
        raise core.FieldstationError("The source VM's name or UUID no longer matches this kit.")
    os_type = root.find("os/type")
    if os_type is None or os_type.get("arch") != "x86_64" or (os_type.text or "").strip() != "hvm":
        raise core.FieldstationError("The source VM must remain an x86_64 full-system guest.")
    if vm.get("machine") and os_type.get("machine") != vm["machine"]:
        raise core.FieldstationError("The source VM machine type changed; review and re-import the configuration.")
    disks = [node for node in root.findall("devices/disk") if node.get("device", "disk") == "disk"]
    if len(disks) != 1:
        raise core.FieldstationError("Expected exactly one normal guest disk; no source disks will be silently omitted.")
    disk = disks[0]
    source_node, driver = disk.find("source"), disk.find("driver")
    if disk.get("type") != "file" or source_node is None or not source_node.get("file"):
        raise core.FieldstationError("The source guest disk is not a normal image file.")
    if driver is None or driver.get("type") != vm.get("format"):
        raise core.FieldstationError("The source guest's disk format changed.")
    configured = core.drive_file(Path(drive), vm["image"], writable=True)
    original = Path(source_node.get("file"))
    if not original.is_absolute():
        raise core.FieldstationError("The source disk path must be absolute.")
    if original.exists():
        if not original.is_file() or not os.path.samefile(original, configured):
            raise core.FieldstationError("The existing VM points to a different disk than this drive. No disk substitution was made.")
    elif str(original) != vm.get("source_disk"):
        raise core.FieldstationError("The original disk path is missing and was not pinned during import. Restore its mount or recheck the source configuration.")
    if root.find("vcpus") is not None or root.find("cpu/numa") is not None:
        raise core.FieldstationError("Custom CPU hotplug maps or NUMA need a separate resource configuration.")
    return root, disk, configured


def build_runtime_xml(text, config, drive, ram_mib, vcpus):
    """Produce a one-boot definition; preserve every non-resource device subtree."""
    root, disk, configured = validate_source_xml(text, config, drive)
    topology = root.find("cpu/topology")
    if topology is not None:
        product = 1
        try:
            for value in topology.attrib.values():
                product *= int(value)
        except ValueError as exc:
            raise core.FieldstationError("Invalid source CPU topology.") from exc
        if product != vcpus:
            raise core.FieldstationError(f"This guest has a fixed CPU topology; select {product} vCPUs until that topology is deliberately updated.")
    max_memory = root.find("maxMemory")
    if max_memory is not None:
        raise core.FieldstationError("This guest uses an explicit hotplug memory layout; preserve it using its existing VM manager.")
    for tag in ("memory", "currentMemory"):
        node = root.find(tag)
        if node is None:
            node = ET.SubElement(root, tag)
        node.set("unit", "KiB")
        node.text = str(ram_mib * 1024)
    cpu = root.find("vcpu")
    if cpu is None:
        cpu = ET.SubElement(root, "vcpu")
    cpu.text = str(vcpus)
    if "current" in cpu.attrib:
        cpu.set("current", str(vcpus))
    disk.find("source").set("file", str(configured))
    return ET.tostring(root, encoding="unicode")


def parse_dominfo(text):
    return {key.strip().lower(): value.strip().lower()
            for key, value in (line.split(":", 1) for line in text.splitlines() if ":" in line)}


def check_portable_runtime_versions(config):
    """Keep shared TPM state within the explicitly enrolled userspace versions."""
    required = config["vm"].get("runtime_requirements", {})
    packages = {"qemu-system-x86": "qemu", "libvirt0": "libvirt",
                "swtpm": "swtpm", "libtpms0": "libtpms"}
    result = core.run_capture(["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Status}\\n",
                               *packages], timeout=8)
    if result.returncode:
        raise core.FieldstationError("Cannot verify this host's portable VM runtime versions: "
                                     + result.stderr.strip()[-500:])
    found = {}
    for line in result.stdout.splitlines():
        values = line.split("\t")
        if len(values) == 3 and values[2] == "installed":
            found[values[0].split(":", 1)[0]] = values[1]
    for package, key in packages.items():
        expected = required.get(key)
        match = re.match(r"^(?:\d+:)?(\d+\.\d+(?:\.\d+)?)", found.get(package, ""))
        if not isinstance(expected, str) or not match or match[1].split(".")[:len(expected.split("."))] != expected.split("."):
            raise core.FieldstationError(f"The portable state requires {key} {expected}; this host has "
                                         f"{found.get(package, 'an unverified version')}. Review the runtime before booting.")


class _DomainProcess:
    """Compatibility with the UI's subprocess-style liveness check."""
    def __init__(self, manager):
        self.manager = manager
        self.pid = None

    def poll(self):
        return None if self.manager.started and not self.manager.finished.is_set() else 0


class LibvirtVMManager:
    def __init__(self, drive, host_config=None):
        self.drive = Path(drive).resolve()
        self.host_config = host_config or {}
        self.guard = threading.RLock()
        self.finished = threading.Event()
        self.finished.set()
        self.process = _DomainProcess(self)
        self.lock = None
        self.started = False
        self.shutdown_requested = False
        self.last_error = ""
        self.last_exit = None
        self.log_path = None
        self.log_handle = None
        self.expected_kit_id = self.host_config.get("kit_id")
        self._config = None
        self._active_config = None
        self._last_state = None
        self._state_time = 0.0
        self._may_be_running = False
        self._create_confirmed = False
        self._virsh_path = None
        try:
            config = core.load_config(self.drive)
            self.expected_kit_id = self.expected_kit_id or config["kit_id"]
        except (OSError, ValueError, core.FieldstationError):
            pass

    def _load(self):
        config = core.load_config(self.drive)
        if not self.expected_kit_id or config["kit_id"] != self.expected_kit_id:
            raise core.FieldstationError("The drive identity changed. Close the launcher and open the correct drive.")
        backend = config.get("vm", {}).get("backend")
        if backend not in {"libvirt", "portable-libvirt"}:
            raise core.FieldstationError("This launcher was opened for the preserved libvirt VM; reopen it after changing backend configuration.")
        if self._active_config is not None and not self.finished.is_set() and config["vm"] != self._active_config["vm"]:
            raise core.FieldstationError("The VM configuration changed during this session. Management remains bound to the original running VM; restore the configuration before another launch.")
        if backend == "portable-libvirt":
            from portable_profile import check_binding as check_portable_binding
            binding = check_portable_binding(config, self.host_config)
            if binding["runtime"] != "native" or binding.get("connection") != "qemu:///session":
                raise core.FieldstationError("This portable VM needs its enrolled native user-session runtime.")
        else:
            check_binding(config)
        self._config = config
        executable = shutil.which("virsh")
        if not executable:
            raise core.FieldstationError("virsh is missing; install libvirt-clients on this prepared host.")
        self._virsh_path = str(Path(executable).resolve())
        return config

    def _validate_xml(self, xml, config):
        if config["vm"].get("backend") == "portable-libvirt":
            from portable_profile import validate_native_definition
            root = validate_native_definition(xml, config, self.drive)
            disk = core.drive_file(self.drive, config["vm"]["image"], writable=True)
            return root, root.find("devices/disk"), disk
        return validate_source_xml(xml, config, self.drive)

    def _runtime_xml(self, xml, config, ram, cpus):
        if config["vm"].get("backend") == "portable-libvirt":
            from portable_profile import render_profile
            self._validate_xml(xml, config)
            return render_profile(config, self.drive, ram, cpus)
        return build_runtime_xml(xml, config, self.drive, ram, cpus)

    def _lifecycle_config(self):
        if self._active_config is not None and not self.finished.is_set():
            return self._active_config
        return self._config

    def _virsh(self, *arguments, timeout=8, input_text=None):
        if self._config is None:
            self._load()
        return core.run_capture([self._virsh_path, "--connect", "qemu:///session", *arguments],
                                timeout=timeout, input_text=input_text)

    def _required(self, *arguments, timeout=8):
        result = self._virsh(*arguments, timeout=timeout)
        if result.returncode:
            raise core.FieldstationError("Cannot verify the existing VM: " + (result.stderr or result.stdout).strip()[-600:])
        return result.stdout

    def _state(self, force=False):
        if not force and time.monotonic() - self._state_time < 1.5:
            return self._last_state
        text = self._required("domstate", self._lifecycle_config()["vm"]["uuid"], timeout=4)
        self._last_state = text.strip().lower()
        self._state_time = time.monotonic()
        return self._last_state

    def _info(self):
        return parse_dominfo(self._required("dominfo", self._lifecycle_config()["vm"]["uuid"], timeout=4))

    def _stopped(self):
        if self._state(force=True) != "shut off":
            raise core.FieldstationError("The existing VM is not shut off. Shut it down normally before starting another session.")
        info = self._info()
        if info.get("persistent") != "yes":
            raise core.FieldstationError("The source must remain an existing persistent libvirt domain.")
        if info.get("managed save") != "no":
            raise core.FieldstationError("The existing VM has a saved state or its absence could not be verified. Resume it in its usual manager, then shut down normally.")

    def _xml(self):
        # Preserve sensitive device fields (for example a display password) too.
        # This XML stays in memory and goes only to libvirt's create stdin; it is
        # never included in logs, readiness JSON, or the import report.
        return self._required("dumpxml", self._lifecycle_config()["vm"]["uuid"], "--inactive", "--security-info")

    def is_running(self):
        # Cached only: UI close/status logic must never block on a daemon timeout.
        return self._may_be_running or self._last_state in {"running", "paused", "idle", "in shutdown", "pmsuspended", "blocked"}

    def readiness(self, force_probe=False):
        resources = core.host_resources()
        status = {"version": core.VERSION, "backend": "libvirt", "host": resources, "drive": str(self.drive),
                  "running": self.is_running(), "shutdown_requested": self.shutdown_requested,
                  "owns_vm": self.started and not self.finished.is_set(),
                  "last_error": self.last_error, "last_exit": self.last_exit, "started": self.started,
                  "cleanup_pending": not self.finished.is_set() and not self.is_running(), "errors": [], "ready": False,
                  "notes": ["Uses this computer's existing VM configuration."]}
        if self.log_path:
            status["log_path"] = str(self.log_path)
        try:
            config = self._load()
            status.update(display_name=config.get("display_name", "DDK Fieldstation"), kit_id=config["kit_id"])
            state = self._state(force=force_probe)
            status["running"] = self.is_running()
            if state != "shut off" and not self.started:
                raise core.FieldstationError("The existing VM is already running or paused in another manager.")
            xml = self._xml()
            root, _, _ = self._validate_xml(xml, config)
            if config["vm"].get("backend") == "portable-libvirt":
                status["backend"] = "portable-libvirt"
                status["runtime"] = "native"
                status["notes"] = ["Uses the same disk, TPM and UEFI state stored on the external drive."]
            kvm_ready = Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK)
            status.update(accelerator="KVM · libvirt", hardware_accelerated=kvm_ready and root.get("type") == "kvm")
            if not kvm_ready:
                raise core.FieldstationError("KVM is not accessible to this user; repair this host's existing virtualization access.")
            saved = {}
            preference_file = core.local_data_dir() / config["kit_id"] / "resources.json"
            if preference_file.is_file():
                saved = core.read_json(preference_file)
            defaults = {**config.get("defaults", {}), **saved}
            status["defaults"] = {"ram_mib": max(1024, min(int(defaults.get("ram_mib", 4096)), resources["max_ram_mib"])),
                                  "vcpus": max(1, min(int(defaults.get("vcpus", 2)), resources["cpu_threads"])),
                                  "mode": defaults.get("mode", "desktop")}
            status["desktop_available"] = bool(shutil.which("virt-viewer"))
            if not status["desktop_available"]:
                status["notes"].append("Desktop mode needs virt-viewer; background mode remains available.")
            if not self.started:
                self._stopped()
                if (self.drive / "Fieldstation/state/vm-running.lock").exists():
                    raise core.FieldstationError("A drive lock already exists. Check the other launcher or recovery instructions.")
            if resources["max_ram_mib"] < 1024 and not self.is_running():
                raise core.FieldstationError("Not enough available memory; close applications before starting.")
            status["ready"] = True
        except (core.FieldstationError, OSError, ValueError, TypeError, KeyError) as exc:
            status["errors"].append(str(exc))
        return status

    def _plan(self, ram, cpus, mode):
        config = self._load()
        if config["vm"].get("backend") == "portable-libvirt":
            check_portable_runtime_versions(config)
        core.validate_resources(ram, cpus, core.host_resources())
        if mode not in {"desktop", "background"}:
            raise core.FieldstationError("Choose desktop or background mode.")
        if mode == "desktop" and not shutil.which("virt-viewer"):
            raise core.FieldstationError("Desktop mode needs virt-viewer. Install it on this host or choose background mode.")
        self._stopped()
        xml = self._xml()
        runtime_xml = self._runtime_xml(xml, config, ram, cpus)
        root = parse_xml(xml)
        emulator = Path(root.findtext("devices/emulator", ""))
        if not emulator.is_absolute() or not emulator.is_file() or not os.access(emulator, os.X_OK):
            raise core.FieldstationError("The source VM's trusted local QEMU executable is missing.")
        if emulator.resolve().is_relative_to(self.drive):
            raise core.FieldstationError("This backend requires the prepared host's QEMU, not executable code from the inserted drive.")
        command = [self._virsh_path, "--connect", "qemu:///session", "create", "/dev/stdin", "--validate"]
        return config, command, runtime_xml, str(emulator)

    def plan(self, ram, cpus, mode, allow_emulation=False):
        config, command, _, _ = self._plan(ram, cpus, mode)
        return config, command

    def _log(self, text):
        if self.log_handle:
            try:
                self.log_handle.write(str(text) + "\n")
                self.log_handle.flush()
            except (OSError, ValueError) as exc:
                # libvirt may already have started the guest. A full log filesystem
                # must never skip starting its lifecycle monitor or release its lock.
                self.last_error = f"VM management continues, but its host log could not be written: {exc}"

    def _release_verified(self):
        if self.lock:
            self.lock.release()
            self.lock = None
        self._may_be_running = False
        self._last_state = "shut off"
        self.last_exit = 0
        self.finished.set()
        self._active_config = None
        if self.log_handle:
            self.log_handle.close()
            self.log_handle = None

    def _monitor(self):
        while not self.finished.is_set():
            try:
                with self.guard:
                    state = self._state(force=True)
                    if state != "shut off":
                        self._create_confirmed = True
                    elif self._create_confirmed:
                        if self._info().get("managed save") != "no":
                            self.last_error = "VM is stopped with a saved state or unverified state. The drive lock is retained; resume and shut down normally."
                        else:
                            self._release_verified()
                            return
            except (core.FieldstationError, OSError, ValueError) as exc:
                self.last_error = "VM status is uncertain; keep the drive connected. " + str(exc)
            self.finished.wait(2)

    def start(self, ram, cpus, mode, allow_emulation=False, remember=False):
        with self.guard:
            if self.is_running() or not self.finished.is_set():
                raise core.FieldstationError("This VM is already running or its shutdown is not yet verified.")
            config, command, xml, emulator = self._plan(ram, cpus, mode)
            lock = core.DriveLock(self.drive, config["kit_id"])
            lock.acquire()
            try:
                core.validate_disk_format(emulator, self.drive, config["vm"])
                core.validate_resources(ram, cpus, core.host_resources())
                self._stopped()
                # Fetch fresh XML immediately before use: no stale device or firmware state.
                xml = self._runtime_xml(self._xml(), config, ram, cpus)
                logs = core.local_data_dir() / config["kit_id"] / "logs"
                logs.mkdir(parents=True, exist_ok=True)
                self.log_path = logs / (time.strftime("libvirt-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6] + ".log")
                self.log_handle = self.log_path.open("w", encoding="utf-8", buffering=1)
            except BaseException:
                lock.release()
                raise
            self.lock = lock
            self._active_config = copy.deepcopy(config)
            self.started = True
            self.finished.clear()
            self._may_be_running = True
            self._create_confirmed = False
            self.shutdown_requested = False
            self.last_error = ""
            self.last_exit = None
            result = core.run_capture(command, timeout=30, input_text=xml)
            self._log(result.stdout)
            self._log(result.stderr)
            self._create_confirmed = result.returncode == 0
            if result.returncode:
                # A timeout/launch uncertainty (127 from run_capture) is never treated as proof
                # of no VM. Keep the lock until activity and a subsequent clean stop are seen.
                if result.returncode != 127:
                    try:
                        if self._state(force=True) == "shut off" and self._info().get("managed save") == "no":
                            self._release_verified()
                            self.last_exit = result.returncode
                    except core.FieldstationError:
                        pass
                if not self.finished.is_set():
                    threading.Thread(target=self._monitor, daemon=True).start()
                self.last_error = "libvirt could not confirm startup. " + (result.stderr or result.stdout).strip()[-600:]
                if self.lock:
                    self.last_error += " The drive lock is retained because startup may still be in progress. Check the existing VM before unplugging."
                raise core.FieldstationError(self.last_error)
            self._last_state = "running"
            threading.Thread(target=self._monitor, daemon=True).start()
            if mode == "desktop":
                try:
                    subprocess.Popen([shutil.which("virt-viewer"), "--connect", "qemu:///session", "--attach", config["vm"]["uuid"]],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
                except OSError as exc:
                    self.last_error = f"The VM started but its viewer could not open: {exc}. Open it in your usual VM manager."
            if remember:
                try:
                    core.write_json(core.local_data_dir() / config["kit_id"] / "resources.json",
                                    {"ram_mib": ram, "vcpus": cpus, "mode": mode})
                except OSError as exc:
                    self.last_error = f"VM started; saving the resource preference failed: {exc}"
            return {"started": True, "domain_uuid": config["vm"]["uuid"], "backend": "libvirt"}

    def shutdown(self):
        with self.guard:
            if not self.started or self.finished.is_set() or self._active_config is None:
                raise core.FieldstationError("This launcher did not start the running VM. Use its existing VM manager to shut it down.")
            # A missing/unplugged/edited drive must not redirect or prevent management
            # of the VM this process already started.
            target = self._lifecycle_config()["vm"]["uuid"]
            result = self._virsh("shutdown", target, "--mode", "acpi")
            if result.returncode:
                raise core.FieldstationError("Could not request graceful shutdown: " + (result.stderr or result.stdout).strip()[-500:])
            self.shutdown_requested = True
            return {"requested": True, "message": "Graceful shutdown requested. Keep the drive connected until the VM is confirmed shut off."}
