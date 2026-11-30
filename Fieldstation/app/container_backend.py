"""Prepared Docker/libvirt runtime for the preserved portable Fieldstation VM.

The desktop owns resource selection and a durable local launch journal. A
detached, non-root container owns the guest lifecycle; losing the desktop UI
cannot implicitly kill the VM. Uncertain/crashed guests retain the USB lock.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import time

import core
import portable_profile

OWNER = "Digital Dropkick Fieldstation Runtime"
ENDPOINT = "unix:///var/run/docker.sock"
LABEL_OWNER = "com.digitaldropkick.fieldstation.owner"
LABEL_RECIPE = "com.digitaldropkick.fieldstation.recipe"
LABEL_KIT = "com.digitaldropkick.fieldstation.kit"
LABEL_UUID = "com.digitaldropkick.fieldstation.uuid"
LABEL_TOKEN = "com.digitaldropkick.fieldstation.launch"
SHA_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
ID_RE = re.compile(r"[0-9a-f]{64}\Z")
TOKEN_RE = re.compile(r"[0-9a-f]{32}\Z")


def docker_environment():
    env = os.environ.copy()
    for name in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY",
                 "DOCKER_CERT_PATH", "DOCKER_API_VERSION", "DOCKER_DEFAULT_PLATFORM",
                 "BUILDX_BUILDER", "BUILDKIT_HOST"):
        env.pop(name, None)
    env.update(LC_ALL="C", LANG="C")
    return env


class DockerClient:
    def __init__(self, executable=None):
        self.executable = executable or shutil.which("docker")
        if not self.executable:
            raise core.FieldstationError("Docker is missing on this prepared host.")
        self.env = docker_environment()

    def run(self, *args, timeout=15):
        command = [self.executable, "--host", ENDPOINT, *map(str, args)]
        try:
            return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, env=self.env, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(command, 127, "", str(exc))

    def required(self, *args, timeout=15):
        result = self.run(*args, timeout=timeout)
        if result.returncode:
            raise core.FieldstationError("Docker could not complete " + " ".join(map(str, args[:2]))
                                         + ": " + (result.stderr or result.stdout).strip()[-2500:])
        return result.stdout

    def object(self, *args, timeout=15):
        try:
            return json.loads(self.required(*args, timeout=timeout))
        except ValueError as exc:
            raise core.FieldstationError("Docker returned invalid structured output.") from exc


def private_file(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise core.FieldstationError("The prepared runtime record must be a local regular file.")
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise core.FieldstationError("The prepared runtime record has unsafe ownership or write permissions.")
    return path


def validate_runtime(manifest_path, *, docker=None):
    """Verify the installed runtime and its immutable image; do not start a VM."""
    if platform.system() != "Linux" or core.native_host_arch() != "x86_64" or os.getuid() == 0:
        raise core.FieldstationError("Use this prepared runtime as the Linux x86_64 desktop user.")
    runtime = core.read_json(private_file(manifest_path))
    if not isinstance(runtime, dict):
        raise core.FieldstationError("The prepared runtime record is invalid.")
    expected = {"schema_version": 1, "owner": OWNER, "backend": "linux-docker-libvirt",
                "status": "runtime-probe-passed", "host": platform.node(),
                "host_uid": os.getuid(), "host_gid": os.getgid(), "docker_endpoint": ENDPOINT}
    if any(runtime.get(key) != value for key, value in expected.items()):
        raise core.FieldstationError("The runtime was not prepared for this computer and user.")
    if not SHA_RE.fullmatch(runtime.get("image_id", "")) or not ID_RE.fullmatch(runtime.get("recipe_sha256", "")):
        raise core.FieldstationError("The prepared image identity is invalid.")
    if runtime.get("required_machine") != "pc-q35-10.2" or runtime.get("probe", {}).get("ok") is not True:
        raise core.FieldstationError("The required VM runtime tests have not passed.")
    docker = docker or DockerClient()
    info = docker.object("info", "--format", "{{json .}}")
    if (not isinstance(info, dict) or info.get("OSType") != "linux"
            or info.get("Architecture") not in {"amd64", "x86_64"}
            or info.get("Name") not in {socket.gethostname(), socket.gethostname().split(".")[0]}
            or "docker desktop" in info.get("OperatingSystem", "").lower()):
        raise core.FieldstationError("The local native Docker engine no longer matches this host.")
    security = " ".join(info.get("SecurityOptions", [])).lower()
    if "rootless" in security or "name=userns" in security:
        raise core.FieldstationError("This runtime requires the prepared native Docker UID mapping.")
    images = docker.object("image", "inspect", runtime["image_id"])
    if not isinstance(images, list) or len(images) != 1:
        raise core.FieldstationError("The prepared runtime image is unavailable.")
    image = images[0]
    labels = image.get("Config", {}).get("Labels", {}) or {}
    if (image.get("Id") != runtime["image_id"] or image.get("Architecture") != "amd64"
            or image.get("Os") != "linux" or labels.get(LABEL_OWNER) != OWNER
            or labels.get(LABEL_RECIPE) != runtime["recipe_sha256"]):
        raise core.FieldstationError("The runtime image does not match its approved preparation record.")
    return runtime


def bind_mount(source, target, *, readonly=False):
    # Docker --mount uses comma-separated CSV. Refuse commas instead of letting
    # a path become another mount option; spaces do not need shell quoting.
    source = str(Path(source).resolve(strict=True))
    if any(char in source for char in (",", "\n", "\r", "\0")):
        raise core.FieldstationError("Docker host paths cannot contain commas or newlines.")
    return "type=bind,src=" + source + ",dst=" + target + (",readonly" if readonly else "")


def private_root(path, drive):
    path = Path(path)
    if path.resolve().is_relative_to(Path(drive).resolve()):
        raise core.FieldstationError("Container control files must be on the local host.")
    if path.is_symlink():
        raise core.FieldstationError("The local control directory cannot be a symbolic link.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise core.FieldstationError("The local control directory has unsafe ownership or permissions.")
    return path


def approved_source(name, drive, *, installer=False):
    source = Path(__file__).resolve().with_name(name)
    if not source.is_file() or (not installer and source.is_relative_to(Path(drive).resolve())):
        raise core.FieldstationError("Use the locally installed launcher; runtime code is never loaded from the inserted drive.")
    return source


def existing_containers(docker, config):
    text = docker.required("ps", "--all", "--no-trunc", "--filter", "label=" + LABEL_UUID + "=" + config["vm"]["uuid"],
                           "--format", "{{.ID}}")
    identifiers = text.split()
    if any(not ID_RE.fullmatch(value) for value in identifiers):
        raise core.FieldstationError("Docker returned an invalid existing-container identity.")
    return identifiers


def assert_no_native_collision(config):
    """Keep a host-managed VM with this identity out of a second private session."""
    executable = shutil.which("virsh")
    if not executable:
        raise core.FieldstationError("Install libvirt-clients so setup can verify the host's existing user-session VMs.")
    base = [executable, "--readonly", "--connect", "qemu:///session", "list", "--all"]
    identifiers = core.run_capture([*base, "--uuid"], timeout=10)
    names = core.run_capture([*base, "--name"], timeout=10)
    if identifiers.returncode or names.returncode:
        detail = (identifiers.stderr or names.stderr).strip()[-1200:]
        raise core.FieldstationError("Cannot verify existing host-session VM identities before enrollment. " + detail)
    expected_name = config["vm"]["source_libvirt"]["domain"]
    if (config["vm"]["uuid"] in identifiers.stdout.split()
            or expected_name in [name.strip() for name in names.stdout.splitlines()]):
        raise core.FieldstationError("This host already has a native user-session VM named " + expected_name
                                     + " or using its UUID. Review that definition before enrolling the container runtime.")


def enrollment_preflight(config, drive, manifest_path, *, drive_lock=None):
    """Load a disposable copy of this TPM on its actual USB filesystem.

    Only the original TPM directory (read-only) and a disposable scratch
    directory are mounted into this short-lived container. The guest disk and
    NVRAM are not mounted or changed. Caller invokes this during explicit setup.
    """
    drive = Path(drive).resolve()
    portable_profile.validate_config(config, drive)
    docker = DockerClient()
    runtime = validate_runtime(manifest_path, docker=docker)
    if existing_containers(docker, config):
        raise core.FieldstationError("A previous Fieldstation container remains on this host; inspect it before enrollment.")
    assert_no_native_collision(config)
    own_lock = drive_lock is None
    lock = drive_lock or core.DriveLock(drive, config["kit_id"])
    if own_lock:
        lock.acquire()
    owner = core.read_json(drive / "Fieldstation/state/vm-running.lock/owner.json")
    if (not lock.acquired or owner.get("kit_id") != config["kit_id"]
            or owner.get("token") != lock.token):
        raise core.FieldstationError("TPM enrollment requires the acquired maintenance lock.")
    container_id = None
    token = lock.token
    name = "ddk-fieldstation-state-probe-" + token
    scratch = None
    local = None
    try:
        portable_profile.validate_config(config, drive)
        base = private_root(core.local_data_dir() / "enrollment-probes", drive)
        local = Path(tempfile.mkdtemp(prefix="state-probe-", dir=base))
        source = approved_source("state_probe.py", drive, installer=True)
        shutil.copyfile(source, local / "state_probe.py")
        scratch = Path(tempfile.mkdtemp(prefix=".ddk-enrollment-", dir=drive / "Fieldstation/state"))
        state = (drive / config["vm"]["tpm"]["state_dir"]).resolve(strict=True)
        arguments = ["create", "--name", name, "--label", LABEL_OWNER + "=" + OWNER,
                     "--label", LABEL_TOKEN + "=" + token,
                     "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none",
                     "--cap-drop", "ALL", "--security-opt", "no-new-privileges=true",
                     "--pids-limit", "128", "--memory", "512m",
                     "--mount", bind_mount(local, "/fieldstation-probe-code", readonly=True),
                     "--mount", bind_mount(state, "/fieldstation-tpm-source", readonly=True),
                     "--mount", bind_mount(scratch, "/fieldstation-tpm-scratch"), runtime["image_id"],
                     "/usr/bin/python3", "/fieldstation-probe-code/state_probe.py",
                     "--state-dir", "/fieldstation-tpm-source", "--scratch-parent", "/fieldstation-tpm-scratch",
                     "--local-work", "/tmp"]
        container_id = docker.required(*arguments).strip()
        if not ID_RE.fullmatch(container_id):
            raise core.FieldstationError("Docker returned an invalid state-probe container ID.")
        result = docker.run("start", "--attach", container_id, timeout=120)
        if result.returncode:
            raise core.FieldstationError("The existing TPM state could not be reopened on this drive: "
                                         + (result.stdout or result.stderr).strip()[-4000:])
        report = json.loads(result.stdout)
        if (not isinstance(report, dict) or report.get("ok") is not True
                or report.get("source_bytes_unchanged") is not True
                or report.get("disposable_copy_reopened") is not True
                or report.get("persistent_state_writes_observed") is not True
                or report.get("manufactured_tpm") is not False):
            raise core.FieldstationError("The existing TPM compatibility probe did not pass.")
        return {"ok": True, "runtime": runtime, "tpm_probe": report}
    finally:
        cleaned = False
        candidate = container_id if container_id and ID_RE.fullmatch(container_id) else name
        result = docker.run("container", "inspect", candidate)
        if result.returncode == 0:
            try:
                item = json.loads(result.stdout)[0]
                labels = item.get("Config", {}).get("Labels", {}) or {}
                if (ID_RE.fullmatch(item.get("Id", "")) and labels.get(LABEL_OWNER) == OWNER
                        and labels.get(LABEL_TOKEN) == token and item.get("Image") == runtime["image_id"]):
                    # Only a disposable-copy probe may be force-removed.
                    cleaned = docker.run("rm", "--force", item["Id"]).returncode == 0
            except (ValueError, KeyError, IndexError, TypeError):
                pass
        elif result.returncode != 127 and "No such" in result.stderr:
            cleaned = True
        if cleaned:
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            if local:
                shutil.rmtree(local, ignore_errors=True)
            if own_lock:
                lock.release()
        else:
            # An unverified live copy process must finish before drive removal.
            lock.acquired = False  # Keep the on-disk lock even if caller uses finally.release().
            raise core.FieldstationError("The state probe could not be cleaned up; keep the drive connected and inspect container " + candidate)


def container_arguments(runtime, config, drive, work, token, kvm_gid):
    return ["create", "--name", "ddk-fieldstation-" + token,
            "--label", LABEL_OWNER + "=" + OWNER,
            "--label", LABEL_KIT + "=" + config["kit_id"],
            "--label", LABEL_UUID + "=" + config["vm"]["uuid"],
            "--label", LABEL_TOKEN + "=" + token,
            "--user", f"{os.getuid()}:{os.getgid()}", "--group-add", str(kvm_gid),
            "--device", "/dev/kvm:/dev/kvm:rw", "--network", "bridge",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges=true",
            "--pids-limit", "512", "--restart", "no",
            "--publish", "127.0.0.1::5900/tcp",
            "--mount", bind_mount(drive, "/fieldstation-drive"),
            "--mount", bind_mount(work / "control", "/fieldstation-control", readonly=True),
            "--mount", bind_mount(work / "status", "/fieldstation-status"),
            runtime["image_id"], "/usr/bin/python3", "/fieldstation-control/container_runner.py", "run"]


def validate_container(item, record):
    labels = item.get("Config", {}).get("Labels", {}) or {}
    if (not ID_RE.fullmatch(item.get("Id", ""))
            or (record.get("container_id") is not None and item["Id"] != record["container_id"])
            or item.get("Image") != record["image_id"]
            or labels.get(LABEL_OWNER) != OWNER or labels.get(LABEL_TOKEN) != record["token"]
            or labels.get(LABEL_KIT) != record["kit_id"] or labels.get(LABEL_UUID) != record["uuid"]):
        raise core.FieldstationError("The container identity differs from this launch; management was not redirected.")
    return item


class _ContainerProcess:
    def __init__(self, manager):
        self.manager = manager
        self.pid = None

    def poll(self):
        return None if self.manager.started and not self.manager.finished.is_set() else self.manager.last_exit or 0


class ContainerVMManager:
    def __init__(self, drive, host_config=None):
        self.drive = Path(drive).resolve()
        self.host_config = copy.deepcopy(host_config or {})
        self.expected_kit_id = self.host_config.get("kit_id")
        self.guard = threading.RLock()
        self.finished = threading.Event()
        self.finished.set()
        self.process = _ContainerProcess(self)
        self.started = False
        self.shutdown_requested = False
        self.last_error = ""
        self.last_exit = None
        self.log_path = None
        self.lock = None
        self._docker = None
        self._runtime = None
        self._runtime_checked = 0.0
        self._active_config = None
        self._record = None
        self._status = {}
        self._running = False
        self._adoption_checked = False
        self._monitor_started = False

    def _journal_path(self, kit_id):
        return core.local_data_dir() / kit_id / "container-session.json"

    def _load(self):
        config = core.load_config(self.drive)
        if config.get("schema_version") != 2 or config["vm"].get("backend") != "portable-libvirt":
            raise core.FieldstationError("This launcher requires the portable libvirt configuration.")
        if self.expected_kit_id and config["kit_id"] != self.expected_kit_id:
            raise core.FieldstationError("The inserted drive identity changed.")
        self.expected_kit_id = config["kit_id"]
        if self._active_config is not None and config["vm"] != self._active_config["vm"]:
            raise core.FieldstationError("The drive configuration changed during this launch; management remains pinned to its original VM.")
        binding = portable_profile.check_binding(config, self.host_config)
        if binding.get("runtime") != "docker":
            raise core.FieldstationError("This host is not enrolled for the Docker runtime.")
        manifest = Path(binding["runtime_manifest"])
        if manifest.resolve().is_relative_to(self.drive):
            raise core.FieldstationError("The approved runtime record must stay on this host.")
        if self._docker is None:
            self._docker = DockerClient()
        if self._runtime is None or time.monotonic() - self._runtime_checked > 15:
            self._runtime = validate_runtime(manifest, docker=self._docker)
            self._runtime_checked = time.monotonic()
        if not self._adoption_checked:
            self._adoption_checked = True
            self._adopt(config)
        return config

    def _inspect(self):
        reference = self._record.get("container_id") or self._record["name"]
        data = self._docker.object("container", "inspect", reference, timeout=8)
        if not isinstance(data, list) or len(data) != 1:
            raise core.FieldstationError("The active container could not be identified.")
        return validate_container(data[0], self._record)

    def _adopt(self, config):
        path = self._journal_path(config["kit_id"])
        if not path.exists():
            return
        record = core.read_json(private_file(path))
        if not isinstance(record, dict):
            raise core.FieldstationError("The unfinished launch record is invalid.")
        if record.get("completed") is True:
            return
        if (record.get("schema_version") != 1 or record.get("host_uid") != os.getuid()
                or record.get("host") != platform.node() or record.get("kit_id") != config["kit_id"]
                or record.get("uuid") != config["vm"]["uuid"]
                or record.get("profile_sha256") != config["vm"]["profile"]["sha256"]
                or not TOKEN_RE.fullmatch(record.get("token", ""))):
            raise core.FieldstationError("An unfinished launch record needs review before another VM can start.")
        owner = core.read_json(self.drive / "Fieldstation/state/vm-running.lock/owner.json")
        if owner.get("token") != record["token"] or owner.get("kit_id") != config["kit_id"]:
            raise core.FieldstationError("The unfinished container does not own the current drive lock.")
        work = Path(record.get("work", ""))
        expected_parent = (core.local_data_dir() / config["kit_id"] / "containers").resolve()
        if not work.is_absolute() or work.is_symlink() or not work.resolve().is_relative_to(expected_parent):
            raise core.FieldstationError("The unfinished launch's local control path is invalid.")
        if record.get("config", {}).get("vm") != config["vm"]:
            raise core.FieldstationError("Restore the launch's approved configuration before reconnecting its management.")
        self._record = record
        self._inspect()
        self._active_config = copy.deepcopy(record["config"])
        self.lock = core.DriveLock(self.drive, config["kit_id"])
        self.lock.token = record["token"]
        self.lock.acquired = True
        self.started = True
        self.finished.clear()
        self._running = True
        self.log_path = Path(record["work"]) / "status/libvirtd.log"
        self._start_monitor()

    def is_running(self):
        return self._running

    def _read_status(self):
        path = Path(self._record["work"]) / "status/status.json"
        if not path.exists():
            return {}
        status = core.read_json(private_file(path))
        if (not isinstance(status, dict) or status.get("schema_version") != 1 or status.get("token") != self._record["token"]
                or status.get("kit_id") != self._record["kit_id"] or status.get("uuid") != self._record["uuid"]):
            raise core.FieldstationError("The supervisor status has the wrong launch identity.")
        return status

    def _complete(self, status):
        # The supervisor exited only after its clean-stop proof. Never force a
        # container here; a failed removal keeps the journal/lock for retry.
        self._docker.required("rm", self._record["container_id"], timeout=10)
        self._record["completed"] = True
        self._record["final_status"] = status
        core.write_json(self._journal_path(self._record["kit_id"]), self._record)
        if self.lock:
            self.lock.release()
            self.lock = None
        self._running = False
        self.last_exit = 0 if status["phase"] == "stopped" else 2
        self.finished.set()
        self._active_config = None

    def _refresh(self):
        item = self._inspect()
        self._record["container_id"] = item["Id"]
        status = self._read_status()
        self._status = status
        self.shutdown_requested = self.shutdown_requested or status.get("shutdown_requested", False)
        if status.get("error"):
            self.last_error = status["error"]
        state = item.get("State", {})
        self._running = bool(state.get("Running"))
        if self._running:
            return
        clean = (state.get("ExitCode") == 0 and status.get("phase") == "stopped"
                 and status.get("safe_to_release") is True and status.get("clean_shutdown_event") is True
                 and status.get("emulators_exited") is True)
        no_start = (state.get("ExitCode") == 2 and status.get("phase") == "failed_before_start"
                    and status.get("safe_to_release") is True and status.get("started_confirmed") is False)
        if clean or no_start:
            self._complete(status)
        else:
            self.last_error = "The container exited without a verified clean VM shutdown. The drive lock is retained for recovery."

    def _start_monitor(self):
        if not self._monitor_started:
            self._monitor_started = True
            threading.Thread(target=self._monitor, args=(self._record["token"],), daemon=True).start()

    def _monitor(self, token):
        while not self.finished.is_set() and self._record and self._record["token"] == token:
            try:
                with self.guard:
                    if self._record["token"] != token or self.finished.is_set():
                        return
                    self._refresh()
            except (core.FieldstationError, OSError, ValueError, KeyError, TypeError) as exc:
                self.last_error = "VM status is uncertain; keep the drive connected. " + str(exc)
            self.finished.wait(2)

    def readiness(self, force_probe=False):
        resources = core.host_resources()
        result = {"version": core.VERSION, "backend": "portable-libvirt", "runtime": "docker", "host": resources,
                  "drive": str(self.drive), "running": self.is_running(), "started": self.started,
                  "owns_vm": self.started and not self.finished.is_set(), "shutdown_requested": self.shutdown_requested,
                  "last_error": self.last_error, "last_exit": self.last_exit, "ready": False, "errors": [],
                  "cleanup_pending": not self.finished.is_set() and not self.is_running(),
                  "accelerator": "KVM · isolated libvirt", "hardware_accelerated": False,
                  "notes": ["Uses this host's prepared runtime and the VM's existing portable TPM/UEFI state."]}
        if self.log_path:
            result["log_path"] = str(self.log_path)
        try:
            config = self._load()
            result.update(display_name=config.get("display_name", "DDK Fieldstation"), kit_id=config["kit_id"])
            defaults = dict(config.get("defaults", {}))
            preferences = core.local_data_dir() / config["kit_id"] / "resources.json"
            if preferences.is_file():
                defaults.update(core.read_json(preferences))
            result["defaults"] = {"ram_mib": max(1024, min(int(defaults.get("ram_mib", 4096)), resources["max_ram_mib"])),
                                  "vcpus": max(1, min(int(defaults.get("vcpus", 2)), resources["cpu_threads"])),
                                  "mode": defaults.get("mode", "desktop")}
            result["desktop_available"] = bool(shutil.which("remote-viewer"))
            if not result["desktop_available"]:
                result["notes"].append("Desktop mode requires remote-viewer from the virt-viewer package.")
            if not os.access("/dev/kvm", os.R_OK | os.W_OK):
                raise core.FieldstationError("KVM is not accessible to this desktop user.")
            result["hardware_accelerated"] = True
            if not self.started:
                if (self.drive / "Fieldstation/state/vm-running.lock").exists():
                    raise core.FieldstationError("A drive lock already exists; verify the previous VM shutdown.")
                if existing_containers(self._docker, config):
                    raise core.FieldstationError("A previous Fieldstation container remains; inspect it before another launch.")
            result["running"] = self.is_running()
            result["owns_vm"] = self.started and not self.finished.is_set()
            result["ready"] = True
        except (core.FieldstationError, OSError, ValueError, KeyError, TypeError) as exc:
            result["errors"].append(str(exc))
        return result

    def _plan(self, ram, cpus, mode):
        config = self._load()
        core.validate_resources(ram, cpus, core.host_resources())
        if mode not in {"desktop", "background"}:
            raise core.FieldstationError("Choose desktop or background mode.")
        if mode == "desktop" and not shutil.which("remote-viewer"):
            raise core.FieldstationError("Desktop mode requires remote-viewer; install virt-viewer or choose background mode.")
        if self.started and not self.finished.is_set():
            raise core.FieldstationError("This VM is already running or its shutdown has not been verified.")
        if existing_containers(self._docker, config):
            raise core.FieldstationError("A previous Fieldstation container remains; inspect it before another launch.")
        if not os.access("/dev/kvm", os.R_OK | os.W_OK):
            raise core.FieldstationError("KVM is not available to this user.")
        xml = portable_profile.render_profile(config, self.drive, ram, cpus,
                                               guest_root="/fieldstation-drive", container=True)
        return config, xml

    def plan(self, ram, cpus, mode, allow_emulation=False):
        config, _ = self._plan(ram, cpus, mode)
        return config, [self._docker.executable, "--host", ENDPOINT, "create", "--network", "bridge",
                        "--publish", "127.0.0.1::5900/tcp", self._runtime["image_id"],
                        "/usr/bin/python3", "/fieldstation-control/container_runner.py", "run"]

    def start(self, ram, cpus, mode, allow_emulation=False, remember=False):
        with self.guard:
            config, xml = self._plan(ram, cpus, mode)
            lock = core.DriveLock(self.drive, config["kit_id"])
            lock.acquire()
            attempted = False
            try:
                portable_profile.validate_config(config, self.drive)
                base = private_root(core.local_data_dir() / config["kit_id"] / "containers", self.drive)
                work = Path(tempfile.mkdtemp(prefix="run-", dir=base))
                (work / "control").mkdir(mode=0o700)
                (work / "status").mkdir(mode=0o700)
                shutil.copyfile(approved_source("container_runner.py", self.drive), work / "control/container_runner.py")
                (work / "control/domain.xml").write_text(xml)
                vm, firmware = config["vm"], config["vm"]["firmware"]
                prefix = "/fieldstation-drive/"
                launch = {"schema_version": 1, "token": lock.token, "kit_id": config["kit_id"],
                          "uuid": vm["uuid"], "domain": vm["source_libvirt"]["domain"],
                          "uid": os.getuid(), "gid": os.getgid(), "disk": prefix + vm["image"],
                          "firmware_code": prefix + firmware["code"], "firmware_sha256": firmware["code_sha256"],
                          "firmware_template": prefix + firmware["template"],
                          "nvram": prefix + firmware["vars"], "nvram_size": firmware["vars_size"],
                          "tpm_dir": prefix + vm["tpm"]["state_dir"]}
                core.write_json(work / "control/launch.json", launch)
                record = {"schema_version": 1, "host": platform.node(), "host_uid": os.getuid(),
                          "kit_id": config["kit_id"], "uuid": vm["uuid"], "token": lock.token,
                          "profile_sha256": vm["profile"]["sha256"], "image_id": self._runtime["image_id"],
                          "container_id": None, "name": "ddk-fieldstation-" + lock.token,
                          "work": str(work), "config": copy.deepcopy(config), "completed": False}
                core.write_json(self._journal_path(config["kit_id"]), record)
                self.lock = lock
                self._active_config = copy.deepcopy(config)
                self._record = record
                self.started = True
                self.finished.clear()
                self._running = True
                self._monitor_started = False
                self.last_error = ""
                self.last_exit = None
                self.shutdown_requested = False
                self.log_path = work / "status/libvirtd.log"
                arguments = container_arguments(self._runtime, config, self.drive, work,
                                                lock.token, Path("/dev/kvm").stat().st_gid)
                attempted = True
                created = self._docker.run(*arguments, timeout=20)
                if created.returncode:
                    raise core.FieldstationError("Container creation was not confirmed. " + created.stderr.strip()[-2000:])
                record["container_id"] = created.stdout.strip()
                if not ID_RE.fullmatch(record["container_id"]):
                    raise core.FieldstationError("Docker returned an invalid container ID.")
                self._inspect()
                core.write_json(self._journal_path(config["kit_id"]), record)
                self._docker.required("start", record["container_id"], timeout=20)
            except BaseException:
                if not attempted:
                    lock.release()
                    self.lock = None
                    self.finished.set()
                    self._running = False
                else:
                    self.last_error = "Startup is uncertain; the drive lock is retained. Keep the drive connected."
                    self._start_monitor()
                raise
            self._start_monitor()
        if mode == "desktop":
            threading.Thread(target=self._open_viewer, args=(self._record["token"],), daemon=True).start()
        if remember:
            try:
                core.write_json(core.local_data_dir() / config["kit_id"] / "resources.json",
                                {"ram_mib": ram, "vcpus": cpus, "mode": mode})
            except OSError as exc:
                self.last_error = "Startup requested; saving resource preferences failed: " + str(exc)
        return {"started": True, "startup_requested": True, "backend": "portable-libvirt-docker", "domain_uuid": config["vm"]["uuid"]}

    def _open_viewer(self, token):
        deadline = time.monotonic() + 60
        while (time.monotonic() < deadline and not self.finished.is_set()
               and self._record and self._record["token"] == token):
            try:
                with self.guard:
                    if self._record["token"] != token or self.finished.is_set():
                        return
                    item = self._inspect()
                    status = self._read_status()
                    if not status.get("started_confirmed"):
                        raise core.FieldstationError("Waiting for guest startup")
                    ports = item.get("NetworkSettings", {}).get("Ports", {}).get("5900/tcp") or []
                    if len(ports) != 1 or ports[0].get("HostIp") != "127.0.0.1":
                        raise core.FieldstationError("The VM console was not published exclusively on localhost.")
                    port = int(ports[0]["HostPort"])
                    if not 1 <= port <= 65535:
                        raise core.FieldstationError("Invalid VM console port")
                subprocess.Popen([shutil.which("remote-viewer"), f"vnc://127.0.0.1:{port}"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                return
            except (core.FieldstationError, OSError, ValueError, KeyError) as exc:
                if time.monotonic() + 2 >= deadline:
                    self.last_error = "The VM console could not open: " + str(exc)
            self.finished.wait(1)

    def shutdown(self):
        with self.guard:
            if not self.started or self.finished.is_set() or not self._record:
                raise core.FieldstationError("This launcher has no active owned VM to shut down.")
            # This uses the pinned local journal; missing/edited USB JSON cannot
            # retarget or prevent management of the already running guest.
            item = self._inspect()
            if not item.get("State", {}).get("Running"):
                raise core.FieldstationError("The container is stopped; shutdown verification or recovery is still pending.")
            self._docker.required("exec", item["Id"], "/usr/bin/python3",
                                  "/fieldstation-control/container_runner.py", "shutdown",
                                  "--token", self._record["token"], timeout=15)
            self.shutdown_requested = True
            return {"requested": True, "message": "Graceful shutdown requested. Keep the drive connected until shutdown is verified."}
