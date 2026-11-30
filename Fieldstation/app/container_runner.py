#!/usr/bin/env python3
"""Private libvirt supervisor for one prepared Fieldstation container.

This file is copied from the installed host application into a read-only control
mount. It never imports code from the removable drive. The supervisor stays alive
when management is uncertain; only a verified clean guest stop permits exit.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

CONTROL = Path("/fieldstation-control")
OUTPUT = Path("/fieldstation-status")
DRIVE = Path("/fieldstation-drive")
TOKEN_RE = re.compile(r"[0-9a-f]{32}\Z")
MAXIMUM = 262144


class RunnerError(RuntimeError):
    pass


def read_json(path):
    with Path(path).open("rb") as handle:
        data = handle.read(MAXIMUM + 1)
    if len(data) > MAXIMUM:
        raise RunnerError("Control record is too large")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise RunnerError("Control record must be an object")
    return result


def load_launch():
    launch = read_json(CONTROL / "launch.json")
    if launch.get("schema_version") != 1 or not TOKEN_RE.fullmatch(launch.get("token", "")):
        raise RunnerError("Invalid launch identity")
    if not re.fullmatch(r"[0-9a-f-]{36}", launch.get("uuid", "")):
        raise RunnerError("Invalid domain UUID")
    if launch.get("uid") != os.getuid() or launch.get("gid") != os.getgid() or os.geteuid() == 0:
        raise RunnerError("The container must run as its approved desktop user")
    return launch


def runtime_path(launch):
    # libvirt appends config/libvirt/qemu/lib/domain-<id>-<name>/monitor.sock.
    # Keep that Unix socket below Linux's 108-byte sun_path capacity. Each launch
    # already has a separate container filesystem; the full token still pins
    # control records, callbacks and shutdown authorization.
    return Path("/tmp") / ("fs-" + launch["token"][:12])


def session_uri(launch):
    return "qemu+unix:///session?socket=" + str(runtime_path(launch) / "libvirt/libvirt-sock")


def command(arguments, *, env=None, timeout=12):
    try:
        return subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, env=env, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(arguments, 127, "", str(exc))


def virsh(launch, *arguments, env=None, timeout=12):
    return command(["/usr/bin/virsh", "--connect", session_uri(launch), *arguments],
                   env=env, timeout=timeout)


def required(result):
    if result.returncode:
        raise RunnerError((result.stderr or result.stdout).strip()[-3000:])
    return result.stdout


def emulator_processes(proc_root=Path("/proc")):
    """Any emulator still in this private PID namespace prevents clean exit."""
    found = []
    for directory in proc_root.iterdir():
        if not directory.name.isdigit():
            continue
        try:
            status = (directory / "status").read_text()
            if re.search(r"^State:\s+Z", status, re.M):
                continue
            argv = (directory / "cmdline").read_bytes().split(b"\0")
            if not argv or not argv[0]:
                continue
            name = Path(os.fsdecode(argv[0])).name
            if name.startswith("qemu-system-") or name in {"swtpm", "swtpm_setup"}:
                found.append(int(directory.name))
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise RunnerError("Cannot verify emulator exit in the container") from exc
    return found


class LifecycleEvents:
    """Subscribe before create; a vanished transient domain is not shutdown proof.

    Public libvirt C ABI: lifecycle event 5 is STOPPED and detail 0 is SHUTDOWN.
    Every other stop detail (crash, force destruction, saved state, etc.) is kept
    as unsafe. A missing event or lost event loop also fails closed.
    """
    CALLBACK = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_void_p)

    def __init__(self, uri, expected_uuid):
        self.expected_uuid = expected_uuid
        self.started = False
        self.clean_stop = False
        self.unsafe_stop = None
        self.error = ""
        self.lib = ctypes.CDLL("libvirt.so.0")
        self.lib.virEventRegisterDefaultImpl.argtypes = []
        self.lib.virEventRegisterDefaultImpl.restype = ctypes.c_int
        self.lib.virEventRunDefaultImpl.argtypes = []
        self.lib.virEventRunDefaultImpl.restype = ctypes.c_int
        self.lib.virConnectOpen.argtypes = [ctypes.c_char_p]
        self.lib.virConnectOpen.restype = ctypes.c_void_p
        self.lib.virDomainGetUUIDString.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.lib.virDomainGetUUIDString.restype = ctypes.c_int
        self.lib.virConnectIsAlive.argtypes = [ctypes.c_void_p]
        self.lib.virConnectIsAlive.restype = ctypes.c_int
        self.lib.virConnectDomainEventRegisterAny.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                            ctypes.c_int, self.CALLBACK,
                                                            ctypes.c_void_p, ctypes.c_void_p]
        self.lib.virConnectDomainEventRegisterAny.restype = ctypes.c_int
        if self.lib.virEventRegisterDefaultImpl() < 0:
            raise RunnerError("Could not register the libvirt event loop")
        self.connection = self.lib.virConnectOpen(uri.encode())
        if not self.connection:
            raise RunnerError("Could not open the private libvirt event connection")
        self.callback = self.CALLBACK(self._callback)
        self.registration = self.lib.virConnectDomainEventRegisterAny(
            self.connection, None, 0, self.callback, None, None)
        if self.registration < 0:
            raise RunnerError("Could not subscribe to guest shutdown events")
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def record(self, event, detail):
        if event == 2:  # VIR_DOMAIN_EVENT_STARTED
            self.started = True
        elif event == 5:  # VIR_DOMAIN_EVENT_STOPPED
            if detail == 0:
                self.clean_stop = True
            else:
                self.unsafe_stop = detail
        elif event == 8:  # VIR_DOMAIN_EVENT_CRASHED
            self.unsafe_stop = "crashed"

    def _callback(self, connection, domain, event, detail, opaque):
        try:
            value = ctypes.create_string_buffer(37)
            if self.lib.virDomainGetUUIDString(domain, value) != 0:
                self.error = "A lifecycle event had no verifiable UUID"
            elif value.value.decode() == self.expected_uuid:
                self.record(event, detail)
        except Exception as exc:
            self.error = "Could not process a lifecycle event: " + str(exc)
        return 0

    def _loop(self):
        try:
            while True:
                if self.lib.virEventRunDefaultImpl() < 0:
                    raise RunnerError("The libvirt event loop failed")
        except Exception as exc:
            self.error = str(exc)

    def healthy(self):
        return not self.error and self.thread.is_alive() and self.lib.virConnectIsAlive(self.connection) == 1


def drive_path(value, *, directory=False, size=None):
    path = Path(value)
    if not path.is_absolute() or not path.resolve(strict=True).is_relative_to(DRIVE):
        raise RunnerError("A persistent VM path leaves the mounted drive")
    resolved = path.resolve(strict=True)
    mode = resolved.stat().st_mode
    if directory:
        if not stat.S_ISDIR(mode):
            raise RunnerError("The existing TPM directory is missing")
    elif not stat.S_ISREG(mode) or resolved.stat().st_size <= 0:
        raise RunnerError("An existing VM state file is missing or empty")
    if size is not None and resolved.stat().st_size != size:
        raise RunnerError("Existing NVRAM size changed")
    return resolved


def validate_storage(launch):
    xml = (CONTROL / "domain.xml").read_text()
    if len(xml.encode()) > MAXIMUM or "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise RunnerError("Invalid domain XML")
    root = ET.fromstring(xml)
    if root.findtext("uuid") != launch["uuid"] or root.findtext("name") != launch["domain"]:
        raise RunnerError("Domain identity differs from the approved launch")
    disk = drive_path(launch["disk"])
    code = drive_path(launch["firmware_code"])
    template = drive_path(launch["firmware_template"])
    nvram = drive_path(launch["nvram"], size=launch["nvram_size"])
    tpm = drive_path(launch["tpm_dir"], directory=True)
    drive_path(str(tpm / "tpm2-00.permall"))
    if hashlib.sha256(code.read_bytes()).hexdigest() != launch["firmware_sha256"]:
        raise RunnerError("The approved UEFI firmware bytes changed")
    if root.find("devices/disk/source").get("file") != str(disk):
        raise RunnerError("Domain disk reference changed")
    if root.findtext("os/nvram") != str(nvram) or root.findtext("os/loader") != str(code):
        raise RunnerError("Domain firmware references changed")
    if root.find("os/nvram").get("template") != str(template):
        raise RunnerError("Domain firmware template reference changed")
    backend = root.find("devices/tpm/backend")
    if (backend is None or backend.get("persistent_state") != "yes"
            or backend.find("source").get("path") != str(tpm)):
        raise RunnerError("Domain TPM persistence or state reference changed")
    data = json.loads(required(command(["/usr/bin/qemu-img", "info", "--output=json", str(disk)], timeout=20)))
    if (data.get("format") != "raw" or data.get("backing-filename")
            or data.get("encrypted") or data.get("snapshots")):
        raise RunnerError("The portable disk is not the approved standalone raw image")


class Supervisor:
    def __init__(self, launch):
        self.launch = launch
        self.daemons = []
        self.create_attempted = False
        self.create_confirmed = False
        self.events = None
        self.shutdown_requested = False
        self.signal_requested = False
        self.last_error = ""
        self.env = os.environ.copy()
        self.env.update(LC_ALL="C", LANG="C", XDG_RUNTIME_DIR=str(runtime_path(launch)))

    def status(self, phase, *, safe=False, **extra):
        record = {"schema_version": 1, "token": self.launch["token"],
                  "kit_id": self.launch["kit_id"], "uuid": self.launch["uuid"],
                  "phase": phase, "safe_to_release": safe,
                  "started_confirmed": self.create_confirmed,
                  "shutdown_requested": self.shutdown_requested,
                  "error": self.last_error, "updated_unix": time.time(), **extra}
        temporary = OUTPUT / "status.tmp"
        try:
            with temporary.open("w") as handle:
                json.dump(record, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, OUTPUT / "status.json")
        except OSError as exc:
            # A full host filesystem must not terminate a running guest.
            try:
                print("Status write failed: " + str(exc), file=sys.stderr, flush=True)
            except OSError:
                pass

    def start_daemon(self, name):
        runtime = runtime_path(self.launch)
        log = (OUTPUT / (name + ".log")).open("ab", buffering=0)
        executable = "/usr/sbin/" + name
        if not Path(executable).is_file():
            log.close()
            raise RunnerError("Required runtime daemon is absent: " + name)
        arguments = [executable, "--pid-file", str(runtime / (name + ".pid"))]
        process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   env=self.env, start_new_session=True)
        self.daemons.append((process, log))

    def setup(self):
        runtime = runtime_path(self.launch)
        runtime.mkdir(mode=0o700)
        for key, name in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                          ("XDG_DATA_HOME", "data")):
            directory = runtime / name
            directory.mkdir(mode=0o700)
            self.env[key] = str(directory)
        self.start_daemon("virtlogd")
        if Path("/usr/sbin/virtlockd").is_file():
            self.start_daemon("virtlockd")
        self.start_daemon("libvirtd")
        deadline = time.monotonic() + 20
        sock = runtime / "libvirt/libvirt-sock"
        while time.monotonic() < deadline:
            if any(process.poll() is not None for process, _ in self.daemons):
                raise RunnerError("A private libvirt daemon exited; see the local daemon log")
            if sock.is_socket():
                break
            time.sleep(0.1)
        else:
            raise RunnerError("Private libvirt socket did not appear")
        if required(virsh(self.launch, "list", "--all", "--uuid", env=self.env)).strip():
            raise RunnerError("The new private libvirt session unexpectedly has a domain")
        self.events = LifecycleEvents(session_uri(self.launch), self.launch["uuid"])

    def quiescent(self):
        identifiers = required(virsh(self.launch, "list", "--all", "--uuid", env=self.env)).split()
        return not identifiers and not emulator_processes()

    def stop_daemons(self):
        if emulator_processes():
            raise RunnerError("Refusing to stop supervision while an emulator still exists")
        for process, log in reversed(self.daemons):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    raise RunnerError("A private libvirt daemon did not exit cleanly")
            log.close()
        if emulator_processes():
            raise RunnerError("An emulator appeared while stopping supervision")

    def request_shutdown(self):
        result = virsh(self.launch, "shutdown", self.launch["uuid"], "--mode", "acpi", env=self.env)
        required(result)
        self.shutdown_requested = True

    def run(self):
        self.status("initializing")
        try:
            validate_storage(self.launch)
            self.setup()
            # Check again immediately before the only create operation.
            validate_storage(self.launch)
            self.create_attempted = True
            result = virsh(self.launch, "create", str(CONTROL / "domain.xml"), "--validate", env=self.env, timeout=45)
            if result.returncode:
                self.last_error = "Guest startup was not confirmed: " + (result.stderr or result.stdout).strip()[-2000:]
            else:
                self.create_confirmed = True
        except Exception as exc:
            self.last_error = str(exc)
            if not self.create_attempted:
                try:
                    self.stop_daemons()
                    self.status("failed_before_start", safe=True)
                    return 2
                except Exception as cleanup:
                    self.last_error += "; supervision retained: " + str(cleanup)
        clean_count = 0
        while True:
            try:
                if self.events is not None and self.events.started:
                    self.create_confirmed = True
                request = OUTPUT / "shutdown-request.json"
                if self.signal_requested and not self.shutdown_requested and self.create_confirmed:
                    self.request_shutdown()
                if request.is_file():
                    value = read_json(request)
                    if value.get("token") == self.launch["token"]:
                        self.shutdown_requested = True
                healthy = self.events is not None and self.events.healthy()
                if (healthy and self.events.clean_stop and self.events.unsafe_stop is None
                        and self.create_confirmed and self.quiescent()):
                    clean_count += 1
                    if clean_count >= 2:
                        self.stop_daemons()
                        self.status("stopped", safe=True, clean_shutdown_event=True,
                                    emulators_exited=True)
                        return 0
                else:
                    clean_count = 0
                if not healthy:
                    self.last_error = "Libvirt lifecycle verification is unavailable; keep the drive connected."
                elif self.events.unsafe_stop is not None:
                    self.last_error = "The VM stopped unexpectedly; the drive lock is retained for recovery."
                elif self.create_confirmed and self.events.clean_stop:
                    self.last_error = "Waiting for the VM and TPM processes to exit."
                phase = "uncertain" if self.last_error else ("shutdown_requested" if self.shutdown_requested else "running")
                self.status(phase)
            except Exception as exc:
                self.last_error = "VM management is uncertain; keep the drive connected. " + str(exc)
                self.status("uncertain")
            time.sleep(1)


def shutdown_command(launch, expected_token):
    if expected_token != launch["token"]:
        raise RunnerError("Shutdown request has the wrong launch identity")
    required(virsh(launch, "shutdown", launch["uuid"], "--mode", "acpi"))
    try:
        path = OUTPUT / "shutdown-request.json"
        with path.open("w") as handle:
            json.dump({"token": expected_token}, handle)
    except OSError:
        pass  # ACPI was already delivered; status persistence is best effort.
    print(json.dumps({"requested": True, "uuid": launch["uuid"]}), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "shutdown"))
    parser.add_argument("--token")
    args = parser.parse_args()
    os.umask(0o077)
    launch = load_launch()
    if args.command == "shutdown":
        return shutdown_command(launch, args.token)
    supervisor = Supervisor(launch)
    def request(signum, frame):
        supervisor.signal_requested = True
    signal.signal(signal.SIGTERM, request)
    signal.signal(signal.SIGINT, request)
    return supervisor.run()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Supervisor setup failed: " + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(3)
