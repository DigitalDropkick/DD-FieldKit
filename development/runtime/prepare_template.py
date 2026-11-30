#!/usr/bin/env python3
"""Prepare Fieldstation's isolated VM tools on a native Linux Docker host.

Run as the normal desktop user: python3 DDK-Fieldstation-Prepare-Flux.py
This installs a local Docker image and a per-user runtime manifest. It does not
enroll the portable VM or install its insertion prompt. No host directory,
physical drive, guest disk, existing TPM, or NVRAM is mounted into the probe.

Official base: Canonical Ubuntu 26.04 amd64, verified 2026-11-28.
https://hub.docker.com/_/ubuntu
https://docs.docker.com/engine/containers/run/
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import uuid


VERSION = "0.3.0-runtime.1"
OWNER = "Digital Dropkick Fieldstation Runtime"
LABEL_OWNER = "com.digitaldropkick.fieldstation.owner"
LABEL_RECIPE = "com.digitaldropkick.fieldstation.recipe"
LABEL_PROBE = "com.digitaldropkick.fieldstation.probe"
DOCKER_ENDPOINT = "unix:///var/run/docker.sock"
BASE_IMAGE = ("docker.io/library/ubuntu@sha256:"
              "0d5255be560e2d2ddcfbfda88549e9e815ef29e7cd7fc62183d5709e6e2963c6")
RESULT_PREFIX = "DDK_FIELDSTATION_PROBE_RESULT="
IMAGE_ID_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
CONTAINER_ID_RE = re.compile(r"[0-9a-f]{64}\Z")


DOCKERFILE = "ARG BASE_IMAGE=" + BASE_IMAGE + "\n" + r'''FROM ${BASE_IMAGE}
ARG FIELDSTATION_UID
ARG FIELDSTATION_GID
ARG RECIPE_SHA256
ARG PREPARER_VERSION
LABEL com.digitaldropkick.fieldstation.owner="Digital Dropkick Fieldstation Runtime"
LABEL com.digitaldropkick.fieldstation.recipe="${RECIPE_SHA256}"
LABEL com.digitaldropkick.fieldstation.preparer="${PREPARER_VERSION}"
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 HOME=/home/fieldstation XDG_RUNTIME_DIR=/tmp/runtime-fieldstation
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates python3 qemu-system-x86 qemu-utils libvirt-clients libvirt0 \
    libvirt-daemon libvirt-daemon-driver-qemu swtpm swtpm-tools libtpms0 \
    ovmf gnutls-bin tini passwd \
    && rm -rf /var/lib/apt/lists/*
COPY create_user.py /usr/local/lib/ddk-fieldstation/create_user.py
COPY runtime_probe.py /usr/local/lib/ddk-fieldstation/runtime_probe.py
RUN python3 /usr/local/lib/ddk-fieldstation/create_user.py "${FIELDSTATION_UID}" "${FIELDSTATION_GID}" \
    && chmod 0644 /usr/local/lib/ddk-fieldstation/*.py
USER ${FIELDSTATION_UID}:${FIELDSTATION_GID}
WORKDIR /home/fieldstation
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["/usr/bin/python3", "/usr/local/lib/ddk-fieldstation/runtime_probe.py"]
'''


CREATE_USER = r'''import grp
import os
from pathlib import Path
import pwd
import subprocess
import sys

uid, gid = map(int, sys.argv[1:])
if not (1000 <= uid < 2147483647 and 1 <= gid < 2147483647):
    raise SystemExit("Invalid unprivileged runtime UID/GID")
try:
    grp.getgrgid(gid)
except KeyError:
    subprocess.run(["groupadd", "--gid", str(gid), "fieldstation"], check=True)
try:
    named = pwd.getpwnam("fieldstation")
except KeyError:
    named = None
if named is not None and named.pw_uid != uid:
    raise SystemExit("Unexpected fieldstation user in base image")
try:
    current = pwd.getpwuid(uid)
except KeyError:
    current = None
if current is None:
    subprocess.run(["useradd", "--uid", str(uid), "--gid", str(gid),
                    "--home-dir", "/home/fieldstation", "--shell", "/bin/sh",
                    "fieldstation"], check=True)
else:
    # The official base has an ubuntu account at UID1000. Rename only that
    # image-local account instead of creating two names for the same UID.
    command = ["usermod", "--gid", str(gid), "--groups", "", "--home",
               "/home/fieldstation", "--shell", "/bin/sh"]
    if current.pw_name != "fieldstation":
        command += ["--login", "fieldstation"]
    subprocess.run(command + [current.pw_name], check=True)
home = Path("/home/fieldstation")
home.mkdir(mode=0o700, exist_ok=True)
os.chown(home, uid, gid)
os.chmod(home, 0o700)
'''


# Replaced by the audited, plain-text container probe when this artifact is built.
RUNTIME_PROBE = __PROBE_SOURCE__


class PreparationError(RuntimeError):
    pass


def progress(message):
    print(message, flush=True)


def clean_environment():
    env = os.environ.copy()
    for key in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS", "DOCKER_TLS_VERIFY",
                "DOCKER_CERT_PATH", "BUILDX_BUILDER", "BUILDKIT_HOST",
                "DOCKER_BUILDKIT", "DOCKER_DEFAULT_PLATFORM", "DOCKER_API_VERSION"):
        env.pop(key, None)
    env["DOCKER_BUILDKIT"] = "1"
    env["LC_ALL"] = "C"
    return env


def terminate_client(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


class Docker:
    def __init__(self, executable):
        self.executable = executable
        self.env = clean_environment()

    def run(self, *arguments, timeout=20, live=False, check=True):
        command = [self.executable, "--host", DOCKER_ENDPOINT, *map(str, arguments)]
        process = subprocess.Popen(command, env=self.env, stdin=subprocess.DEVNULL,
                                   stdout=None if live else subprocess.PIPE,
                                   stderr=None if live else subprocess.PIPE,
                                   text=True, start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            terminate_client(process)
            raise PreparationError(f"Docker {' '.join(map(str, arguments[:2]))} "
                                   f"timed out after {timeout} seconds.") from exc
        except KeyboardInterrupt:
            terminate_client(process)
            raise
        result = subprocess.CompletedProcess(command, process.returncode,
                                             stdout or "", stderr or "")
        if check and result.returncode:
            detail = (result.stderr or result.stdout).strip()[-6000:]
            raise PreparationError(f"Docker {' '.join(map(str, arguments[:2]))} failed "
                                   f"(exit {result.returncode}).\n{detail}")
        return result

    def object(self, *arguments, timeout=20):
        result = self.run(*arguments, timeout=timeout)
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise PreparationError("Docker returned unexpected structured output.") from exc


def check_host():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise PreparationError("This preparation script requires a Linux x86_64 host.")
    if os.geteuid() == 0 or os.getuid() < 1000 or os.getgid() == 0:
        raise PreparationError("Run this as the normal desktop user, without sudo.")
    executable = shutil.which("docker")
    if not executable:
        raise PreparationError("Docker is not installed on this host.")
    kvm = Path("/dev/kvm")
    if not kvm.exists() or not stat.S_ISCHR(kvm.stat().st_mode):
        raise PreparationError("/dev/kvm is not a character device on this host.")
    if not os.access(kvm, os.R_OK | os.W_OK):
        raise PreparationError("This user cannot access /dev/kvm.")
    daemon_socket = Path("/var/run/docker.sock")
    if not daemon_socket.exists() or not stat.S_ISSOCK(daemon_socket.stat().st_mode):
        raise PreparationError("The native Docker socket /var/run/docker.sock is absent.")
    docker = Docker(executable)
    info = docker.object("info", "--format", "{{json .}}", timeout=15)
    validate_daemon(info, socket.gethostname())
    # Explicit default builder plus an explicit Unix daemon endpoint prevents
    # an unrelated remote buildx selection from receiving this build.
    builder = docker.run("buildx", "inspect", "default").stdout
    drivers = re.findall(r"^Driver:\s*([^\r\n]+)", builder, re.MULTILINE)
    if [value.strip() for value in drivers] != ["docker"]:
        raise PreparationError("The default buildx builder is not the native Docker driver.")
    return docker, info, kvm.stat().st_gid


def validate_daemon(info, hostname):
    if not isinstance(info, dict):
        raise PreparationError("Docker engine metadata is invalid.")
    if info.get("OSType") != "linux" or info.get("Architecture") not in {"x86_64", "amd64"}:
        raise PreparationError("The selected local Docker engine is not Linux x86_64.")
    if info.get("Name") not in {hostname, hostname.split(".", 1)[0]}:
        raise PreparationError("Docker's engine hostname does not match this computer.")
    if "docker desktop" in info.get("OperatingSystem", "").lower():
        raise PreparationError("This script requires native Docker Engine, not Docker Desktop.")
    security = " ".join(info.get("SecurityOptions", [])).lower()
    if "rootless" in security or "name=userns" in security:
        raise PreparationError("Rootless/user-namespace-remapped Docker needs a separate KVM setup.")


def private_directory(path):
    """Create only user-owned directories, rejecting redirection through symlinks."""
    home = Path.home().resolve()
    try:
        relative = path.relative_to(home)
    except ValueError as exc:
        raise PreparationError("Runtime metadata must be inside this user's home.") from exc
    current = home
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise PreparationError(f"A runtime metadata directory is a symlink: {current}")
        if not current.exists():
            current.mkdir(mode=0o700)
        if not current.is_dir() or current.stat().st_uid != os.getuid():
            raise PreparationError(f"A runtime metadata directory is not owned by this user: {current}")
    return path


def existing_manifest(path):
    if path.is_symlink():
        raise PreparationError("The existing runtime manifest is a symbolic link.")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_size > 131072:
        raise PreparationError("The existing runtime manifest is not an owned regular file.")
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise PreparationError("The existing runtime manifest cannot be verified.") from exc
    if not isinstance(data, dict) or data.get("owner") != OWNER or data.get("host_uid") != os.getuid():
        raise PreparationError("The existing runtime manifest belongs to another installation.")
    return data


def atomic_json(path, data):
    if path.is_symlink():
        raise PreparationError("Refusing to replace a symbolic-link runtime manifest.")
    descriptor, temporary = tempfile.mkstemp(prefix=".ddk-runtime-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def recipe_hash(uid, gid):
    payload = json.dumps({"base": BASE_IMAGE, "uid": uid, "gid": gid,
                          "dockerfile": DOCKERFILE, "create_user": CREATE_USER,
                          "probe": RUNTIME_PROBE, "version": VERSION}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def inspect_owned_image(docker, image_id, recipe):
    if not IMAGE_ID_RE.fullmatch(image_id):
        raise PreparationError("Docker did not return an immutable image ID.")
    data = docker.object("image", "inspect", image_id)
    if not isinstance(data, list) or len(data) != 1:
        raise PreparationError("Could not inspect the built image.")
    item = data[0]
    labels = item.get("Config", {}).get("Labels", {}) or {}
    if (item.get("Id") != image_id or item.get("Architecture") != "amd64"
            or item.get("Os") != "linux" or labels.get(LABEL_OWNER) != OWNER
            or labels.get(LABEL_RECIPE) != recipe):
        raise PreparationError("The built image identity or ownership did not match this recipe.")


def build_image(docker, work, recipe):
    (work / "Dockerfile").write_text(DOCKERFILE)
    (work / "create_user.py").write_text(CREATE_USER)
    (work / "runtime_probe.py").write_text(RUNTIME_PROBE)
    identifier = work.parent / "image-id"
    progress("Building the Ubuntu 26.04 runtime. Package downloads may take several minutes.")
    docker.run("build", "--builder", "default", "--platform", "linux/amd64",
               "--pull", "--no-cache", "--progress", "plain", "--iidfile", identifier,
               "--build-arg", "BASE_IMAGE=" + BASE_IMAGE,
               "--build-arg", "FIELDSTATION_UID=" + str(os.getuid()),
               "--build-arg", "FIELDSTATION_GID=" + str(os.getgid()),
               "--build-arg", "RECIPE_SHA256=" + recipe,
               "--build-arg", "PREPARER_VERSION=" + VERSION,
               work, timeout=1800, live=True)
    if not identifier.is_file():
        raise PreparationError("Docker completed without returning the built image ID.")
    image_id = identifier.read_text().strip()
    inspect_owned_image(docker, image_id, recipe)
    return image_id


def validate_probe_output(stdout, uid, gid):
    lines = [line[len(RESULT_PREFIX):] for line in stdout.splitlines()
             if line.startswith(RESULT_PREFIX)]
    if len(lines) != 1:
        raise PreparationError("The probe did not return exactly one structured result.\n"
                               + stdout[-6000:])
    try:
        report = json.loads(lines[0])
    except ValueError as exc:
        raise PreparationError("The probe result was not valid JSON.") from exc
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        raise PreparationError("The probe result has an unsupported format.")
    if report.get("ok") is not True:
        raise PreparationError(f"Probe failed at {report.get('failed_check', 'unknown')}: "
                               + str(report.get("error", report))[-6000:])
    if report.get("uid") != uid or report.get("gid") != gid:
        raise PreparationError("The probe did not run as this desktop user's UID/GID.")
    checks = report.get("checks", {})
    if not isinstance(checks, dict):
        raise PreparationError("The probe's checks are malformed.")
    kvm, libvirt, tpm = (checks.get(name, {}) for name in
                        ("kvm_smm", "libvirt_session", "disposable_tpm"))
    if not all(isinstance(value, dict) for value in (kvm, libvirt, tpm)):
        raise PreparationError("The probe's individual checks are malformed.")
    if not (kvm.get("machine") == "pc-q35-10.2" and kvm.get("kvm_enabled") is True
            and kvm.get("smm") == "on" and kvm.get("guest_disks") == 0
            and kvm.get("clean_qmp_quit") is True
            and libvirt.get("user_session") is True
            and libvirt.get("tpm_crb_emulator_2_0") is True
            and tpm.get("reopened") is True
            and tpm.get("persistent_public_keys_unchanged") is True):
        raise PreparationError("The probe did not pass all required runtime checks.")
    if not isinstance(report.get("package_versions"), dict) or not report["package_versions"]:
        raise PreparationError("The probe omitted the runtime package versions.")
    return report


def run_probe(docker, image_id, kvm_gid):
    token = uuid.uuid4().hex
    name = "ddk-fieldstation-probe-" + token
    container_id = None
    progress("Testing pc-q35-10.2 + KVM + SMM, user-session libvirt, and disposable TPM state.")
    try:
        created = docker.run("create", "--name", name, "--label", LABEL_OWNER + "=" + OWNER,
                             "--label", LABEL_PROBE + "=" + token,
                             "--user", f"{os.getuid()}:{os.getgid()}",
                             "--group-add", str(kvm_gid),
                             "--device", "/dev/kvm:/dev/kvm:rw",
                             "--network", "none", "--cap-drop", "ALL",
                             "--security-opt", "no-new-privileges=true",
                             "--pids-limit", "256", "--memory", "1g", image_id)
        container_id = created.stdout.strip()
        if not CONTAINER_ID_RE.fullmatch(container_id):
            raise PreparationError("Docker returned an unexpected probe container ID.")
        result = docker.run("start", "--attach", container_id, timeout=180, check=False)
        info = docker.object("container", "inspect", container_id)[0]
        if info.get("State", {}).get("Running"):
            raise PreparationError("The disposable runtime probe did not finish.")
        progress(result.stdout.strip())
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr, flush=True)
        report = validate_probe_output(result.stdout, os.getuid(), os.getgid())
        if result.returncode or info.get("State", {}).get("ExitCode") != 0:
            raise PreparationError("The probe container exited unsuccessfully despite its report.")
        return report
    finally:
        # A timeout or Ctrl-C can interrupt create/start after daemon-side work.
        # Resolve only our unique name, then verify both ID and ownership labels.
        try:
            candidate = container_id if container_id and CONTAINER_ID_RE.fullmatch(container_id) else name
            inspected = docker.run("container", "inspect", candidate, check=False)
            if inspected.returncode == 0:
                items = json.loads(inspected.stdout)
                item = items[0]
                labels = item.get("Config", {}).get("Labels", {}) or {}
                actual_id = item.get("Id", "")
                if (CONTAINER_ID_RE.fullmatch(actual_id) and labels.get(LABEL_OWNER) == OWNER
                        and labels.get(LABEL_PROBE) == token
                        and item.get("Config", {}).get("Image") == image_id):
                    removed = docker.run("rm", "--force", actual_id, check=False)
                    if removed.returncode:
                        progress("Cleanup needs attention: " + removed.stderr.strip()[-1200:])
                else:
                    progress("Probe cleanup stopped: container ownership could not be verified.")
        except (PreparationError, OSError, ValueError, KeyError, IndexError) as exc:
            progress("Probe cleanup needs attention: " + str(exc))


def publish_runtime(docker, image_id, recipe, report, info, manifest):
    tag = f"ddk-fieldstation-runtime:ubuntu26.04-u{os.getuid()}-{uuid.uuid4().hex[:12]}"
    docker.run("tag", image_id, tag)
    data = {"schema_version": 1, "owner": OWNER, "preparer_version": VERSION,
            "backend": "linux-docker-libvirt", "status": "runtime-probe-passed",
            "host": socket.gethostname(), "host_uid": os.getuid(), "host_gid": os.getgid(),
            "docker_endpoint": DOCKER_ENDPOINT, "docker_server_version": info["ServerVersion"],
            "base_image": BASE_IMAGE, "image_id": image_id, "image_tag": tag,
            "recipe_sha256": recipe,
            "prepared_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "required_machine": "pc-q35-10.2", "probe": report,
            "vm_enrolled": False, "insertion_helper_installed": False}
    atomic_json(manifest, data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.parse_args()
    os.umask(0o077)
    progress(f"DDK Fieldstation runtime preparation {VERSION}")
    progress("This prepares the VM tools only. Keep the Fieldstation drive on the Acer.")
    lock_handle = None
    try:
        docker, info, kvm_gid = check_host()
        progress(f"Verified local Docker on {info['Name']} as UID {os.getuid()}.")
        destination = private_directory(Path.home().resolve() / ".local/share/ddk-fieldstation/runtimes/ubuntu26.04")
        manifest = destination / "runtime.json"
        existing_manifest(manifest)
        lock_path = destination / "prepare.lock"
        descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        lock_handle = os.fdopen(descriptor, "r+")
        if not stat.S_ISREG(os.fstat(descriptor).st_mode) or os.fstat(descriptor).st_uid != os.getuid():
            raise PreparationError("Runtime preparation lock is not an owned regular file.")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PreparationError("Another runtime preparation is already running.") from exc
        recipe = recipe_hash(os.getuid(), os.getgid())
        with tempfile.TemporaryDirectory(prefix="ddk-fieldstation-build-") as temporary:
            work = Path(temporary) / "context"
            work.mkdir(mode=0o700)
            image_id = build_image(docker, work, recipe)
            report = run_probe(docker, image_id, kvm_gid)
            saved = publish_runtime(docker, image_id, recipe, report, info, manifest)
        progress("\nFIELDSTATION RUNTIME: PASS")
        progress("KVM + pc-q35-10.2 + SMM: PASS")
        progress("User-session libvirt + TPM capabilities: PASS")
        progress("Disposable TPM identity after reopening: PASS")
        for package in ("qemu-system-x86", "libvirt0", "swtpm", "libtpms0"):
            progress(f"{package}: {report['package_versions'].get(package, '(missing)')}")
        progress("Runtime image: " + saved["image_id"])
        progress("Runtime record: " + str(manifest))
        progress("VM enrollment and the insertion prompt are the next step.")
        return 0
    except KeyboardInterrupt:
        progress("\nPreparation interrupted. The existing Fieldstation VM was not involved.")
        return 130
    except (PreparationError, OSError, ValueError, KeyError) as exc:
        progress("\nFIELDSTATION RUNTIME: NOT READY")
        progress(str(exc))
        progress("The existing Fieldstation VM was not supplied to this setup.")
        progress("Copy the error above back into the conversation.")
        return 1
    finally:
        if lock_handle is not None:
            lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
