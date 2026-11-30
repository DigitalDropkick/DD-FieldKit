#!/usr/bin/env python3
"""Exercise an isolated Fieldstation runtime; never receives a guest disk.

Run inside the prepared Ubuntu 26.04 probe container as its non-root user.
Only /dev/kvm is supplied by the host. All state made here is disposable.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


MACHINE = "pc-q35-10.2"
REQUIRED_VERSIONS = {
    "qemu-system-x86": (10, 2),
    "qemu-utils": (10, 2),
    "libvirt0": (12, 0),
    "libvirt-clients": (12, 0),
    "libvirt-daemon": (12, 0),
    "libvirt-daemon-driver-qemu": (12, 0),
    "swtpm": (0, 10, 1),
    "swtpm-tools": (0, 10, 1),
    "libtpms0": (0, 10, 2),
}
MAX_DETAIL = 2400


class ProbeError(RuntimeError):
    pass


def executable(name):
    result = shutil.which(name)
    if not result:
        raise ProbeError(f"Required executable is absent: {name}")
    return result


def stop_process(process):
    """Reap the owned process group, including helpers after an error."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    # The leader can exit before its own helpers. These are all disposable,
    # probe-owned processes; none is the user's real VM or a host daemon.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=3)


def run(arguments, *, env=None, timeout=10):
    process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, env=env, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        stop_process(process)
        stdout, stderr = process.communicate(timeout=2)
        raise ProbeError(f"{Path(arguments[0]).name} timed out after {timeout}s: "
                         + (stderr or stdout)[-MAX_DETAIL:]) from exc
    if process.returncode:
        raise ProbeError(f"{Path(arguments[0]).name} exited {process.returncode}: "
                         + (stderr or stdout).strip()[-MAX_DETAIL:])
    return stdout


def upstream_version(version):
    unepoch = version.split(":", 1)[-1]
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?=[+~.-]|$)", unepoch)
    if not match:
        raise ProbeError(f"Unrecognized package version: {version}")
    return tuple(int(part) for part in match.groups())


def package_versions():
    output = run([executable("dpkg-query"), "-W",
                  "-f=${Package}\t${Version}\t${db:Status-Status}\n",
                  *REQUIRED_VERSIONS])
    versions = {}
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) != 3 or parts[2] != "installed":
            raise ProbeError(f"Package is not installed: {line}")
        versions[parts[0].split(":", 1)[0]] = parts[1]
    return versions


def validate_package_versions(versions):
    errors = []
    for package, required in REQUIRED_VERSIONS.items():
        if package not in versions:
            errors.append(f"{package} missing")
        elif upstream_version(versions[package])[:len(required)] != required:
            wanted = ".".join(map(str, required))
            errors.append(f"{package}={versions[package]} (requires {wanted})")
    if errors:
        raise ProbeError("Runtime version mismatch: " + "; ".join(errors))


class Service:
    def __init__(self, arguments, log, env):
        self.arguments = arguments
        self.log = log
        self.env = env
        self.process = None
        self.handle = None

    def __enter__(self):
        self.handle = self.log.open("w+")
        self.process = subprocess.Popen(self.arguments, stdin=subprocess.DEVNULL,
                                        stdout=self.handle, stderr=self.handle,
                                        env=self.env, start_new_session=True)
        return self

    def diagnostic(self):
        self.handle.flush()
        return self.log.read_text(errors="replace")[-MAX_DETAIL:].strip()

    def ensure_alive(self):
        if self.process.poll() is not None:
            raise ProbeError(f"{Path(self.arguments[0]).name} exited "
                             f"{self.process.returncode}: {self.diagnostic()}")

    def wait_socket(self, path, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.ensure_alive()
            try:
                if path.is_socket():
                    return
            except OSError:
                pass
            time.sleep(0.05)
        raise ProbeError(f"{Path(self.arguments[0]).name} did not create its socket: "
                         + self.diagnostic())

    def clean_exit(self, timeout=8):
        try:
            code = self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProbeError(f"{Path(self.arguments[0]).name} did not exit cleanly: "
                             + self.diagnostic()) from exc
        if code != 0:
            raise ProbeError(f"{Path(self.arguments[0]).name} exited {code}: "
                             + self.diagnostic())

    def __exit__(self, exc_type, exc, traceback):
        stop_process(self.process)
        self.handle.close()


class QMP:
    def __init__(self, path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(8)
        self.socket.connect(str(path))
        self.buffer = bytearray()
        self.counter = 0
        try:
            if "QMP" not in self.receive():
                raise ProbeError("QEMU did not send a QMP greeting")
            self.execute("qmp_capabilities")
        except Exception:
            self.socket.close()
            raise

    def receive(self, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + 8
        if time.monotonic() >= deadline:
            raise ProbeError("QMP response deadline exceeded")
        while b"\n" not in self.buffer:
            self.socket.settimeout(max(0.01, deadline - time.monotonic()))
            data = self.socket.recv(65536)
            if not data:
                raise ProbeError("QEMU closed the QMP connection unexpectedly")
            self.buffer.extend(data)
            if len(self.buffer) > 1024 * 1024:
                raise ProbeError("QMP response exceeded the probe's size limit")
        line, _, tail = self.buffer.partition(b"\n")
        self.buffer = bytearray(tail)
        message = json.loads(line)
        if not isinstance(message, dict):
            raise ProbeError("QEMU returned a non-object QMP message")
        return message

    def execute(self, command, arguments=None):
        self.counter += 1
        request = {"execute": command, "id": self.counter}
        if arguments is not None:
            request["arguments"] = arguments
        self.socket.sendall(json.dumps(request).encode() + b"\n")
        deadline = time.monotonic() + 8
        for _ in range(100):
            response = self.receive(deadline)
            if response.get("id") == self.counter:
                if "error" in response:
                    raise ProbeError(f"QMP {command}: {response['error']}")
                if "return" not in response:
                    raise ProbeError(f"QMP {command} returned no result")
                return response["return"]
        raise ProbeError(f"QMP {command} produced excessive unrelated messages")

    def close(self):
        self.socket.close()


def check_kvm(work, env):
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise ProbeError("The container user cannot read/write /dev/kvm")
    sock = work / "qmp.sock"
    args = [executable("qemu-system-x86_64"), "-no-user-config",
            "-machine", f"{MACHINE},smm=on", "-accel", "kvm", "-cpu", "host",
            "-m", "128", "-smp", "1", "-nodefaults", "-display", "none",
            "-monitor", "none", "-serial", "none", "-nic", "none", "-S",
            "-qmp", f"unix:{sock},server=on,wait=off"]
    with Service(args, work / "qemu.log", env) as service:
        service.wait_socket(sock)
        qmp = QMP(sock)
        try:
            kvm = qmp.execute("query-kvm")
            if kvm.get("present") is not True or kvm.get("enabled") is not True:
                raise ProbeError(f"QEMU did not activate KVM: {kvm}")
            smm = qmp.execute("qom-get", {"path": "/machine", "property": "smm"})
            if smm not in ("on", True):
                raise ProbeError(f"QEMU SMM was not enabled: {smm!r}")
            if qmp.execute("query-block"):
                raise ProbeError("The diskless probe unexpectedly has a block device")
            qmp.execute("quit")
        finally:
            qmp.close()
        service.clean_exit()
    return {"machine": MACHINE, "kvm_enabled": True, "smm": "on",
            "guest_disks": 0, "clean_qmp_quit": True}


def check_libvirt(work, env):
    config = work / "libvirtd.conf"
    config.write_text('listen_tls = 0\nlisten_tcp = 0\nauth_unix_rw = "none"\n'
                      'auth_unix_ro = "none"\n')
    runtime = Path(env["XDG_RUNTIME_DIR"])
    sock = runtime / "libvirt" / "libvirt-sock"
    args = [executable("libvirtd"), "--config", str(config),
            "--pid-file", str(work / "libvirtd.pid"), "--timeout", "30"]
    with Service(args, work / "libvirtd.log", env) as service:
        service.wait_socket(sock)
        # Explicit private socket prevents an accidental connection elsewhere.
        uri = f"qemu+unix:///session?socket={sock}"
        virsh = [executable("virsh"), "--connect", uri]
        output = run([*virsh, "list", "--all", "--name"], env=env)
        if output.strip():
            raise ProbeError("The disposable libvirt session unexpectedly contains a VM")
        caps = run([*virsh, "domcapabilities", "--virttype", "kvm",
                    "--arch", "x86_64", "--machine", MACHINE,
                    "--emulatorbin", executable("qemu-system-x86_64")],
                   env=env, timeout=20)
        root = ET.fromstring(caps)
        if root.findtext("domain") != "kvm" or root.findtext("machine") != MACHINE:
            raise ProbeError("Libvirt did not advertise the requested KVM machine")
        tpm = root.find("devices/tpm")
        if tpm is None or tpm.get("supported") != "yes":
            raise ProbeError("Libvirt does not advertise TPM support")
        models = [item.text for item in tpm.findall("enum[@name='model']/value")]
        versions = [item.text for item in tpm.findall("enum[@name='backendVersion']/value")]
        types = [item.text for item in tpm.findall("enum[@name='backendModel']/value")]
        if "tpm-crb" not in models or "2.0" not in versions or "emulator" not in types:
            raise ProbeError("Libvirt lacks the TPM CRB / emulator / 2.0 combination")
    return {"user_session": True, "private_socket": True, "existing_domains": 0,
            "machine": MACHINE, "tpm_crb_emulator_2_0": True}


def read_exact(connection, size):
    result = bytearray()
    deadline = time.monotonic() + 8
    while len(result) < size:
        if time.monotonic() >= deadline:
            raise ProbeError("TPM response deadline exceeded")
        connection.settimeout(max(0.01, deadline - time.monotonic()))
        data = connection.recv(size - len(result))
        if not data:
            raise ProbeError("TPM connection ended before its response was complete")
        result.extend(data)
    return bytes(result)


def tpm_command(connection, command, body=b""):
    connection.sendall(struct.pack(">HII", 0x8001, 10 + len(body), command) + body)
    tag, size, status = struct.unpack(">HII", read_exact(connection, 10))
    if tag != 0x8001 or not 10 <= size <= 1024 * 1024:
        raise ProbeError("TPM returned an invalid response header")
    payload = read_exact(connection, size - 10)
    if status:
        raise ProbeError(f"TPM command 0x{command:x} returned 0x{status:x}")
    return payload


def persistent_identity(connection):
    # TPM2_GetCapability(TPM_CAP_HANDLES, persistent-handle range, count).
    payload = tpm_command(connection, 0x17A, struct.pack(">III", 1, 0x81000000, 32))
    if len(payload) < 9:
        raise ProbeError("TPM returned incomplete persistent-handle capabilities")
    more, capability, count = struct.unpack(">BII", payload[:9])
    if more or capability != 1 or not 1 <= count <= 32 or len(payload) != 9 + 4 * count:
        raise ProbeError("TPM setup did not create the expected persistent key handles")
    identities = {}
    for index in range(count):
        handle = struct.unpack(">I", payload[9 + 4 * index:13 + 4 * index])[0]
        if not 0x81000000 <= handle <= 0x81FFFFFF:
            raise ProbeError("TPM returned a handle outside its persistent range")
        # TPM2_ReadPublic: public area, name and qualified name are stable.
        public = tpm_command(connection, 0x173, struct.pack(">I", handle))
        identities[f"0x{handle:08x}"] = hashlib.sha256(public).hexdigest()
    return identities


def check_tpm(work, env):
    state = work / "tpm-state"
    state.mkdir(mode=0o700)
    run([executable("swtpm_setup"), "--tpm2", "--tpmstate", str(state),
         "--createek", "--config", "/dev/null"], env=env, timeout=40)
    permanent = state / "tpm2-00.permall"
    if not permanent.is_file() or permanent.stat().st_size == 0:
        raise ProbeError("Disposable TPM setup did not write permanent state")
    first_identity = None
    for cycle in (1, 2):
        ctrl, server = work / f"tpm-{cycle}.ctrl", work / f"tpm-{cycle}.sock"
        args = [executable("swtpm"), "socket", "--tpm2", "--tpmstate", f"dir={state}",
                "--ctrl", f"type=unixio,path={ctrl}",
                "--server", f"type=unixio,path={server}", "--flags", "startup-clear"]
        with Service(args, work / f"swtpm-{cycle}.log", env) as service:
            service.wait_socket(ctrl)
            service.wait_socket(server)
            info = json.loads(run([executable("swtpm_ioctl"), "--unix", str(ctrl),
                                   "--info", "1"], env=env))
            if str(info.get("TPMSpecification", {}).get("family")) != "2.0":
                raise ProbeError("Disposable TPM did not report family 2.0")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(8)
                connection.connect(str(server))
                identity = persistent_identity(connection)
                if first_identity is None:
                    first_identity = identity
                elif identity != first_identity:
                    raise ProbeError("TPM persistent public keys changed after reopening state")
                # TPM2_Shutdown(TPM_SU_CLEAR), followed by emulator shutdown.
                tpm_command(connection, 0x145, struct.pack(">H", 0))
            run([executable("swtpm_ioctl"), "--unix", str(ctrl), "-s"], env=env)
            service.clean_exit()
    return {"family": "2.0", "disposable_state_created": True,
            "reopened": True, "persistent_public_keys_unchanged": True,
            "persistent_key_count": len(first_identity), "storage": "container temporary directory"}


def main():
    report = {"schema_version": 1, "ok": False,
              "probe": "fieldstation-isolated-linux-runtime", "checks": {},
              "package_versions": {}, "uid": os.getuid(), "gid": os.getgid(),
              "scope": "Disposable container tests; no guest disk or existing TPM/NVRAM supplied."}
    stage = "environment"
    try:
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            raise ProbeError("The probe requires Linux x86_64")
        if os.geteuid() == 0:
            raise ProbeError("Run the probe as the prepared non-root container user")
        if not Path("/.dockerenv").exists():
            raise ProbeError("Run this probe inside its prepared Docker container")
        os.umask(0o077)
        stage = "package_versions"
        report["package_versions"] = package_versions()
        validate_package_versions(report["package_versions"])
        with tempfile.TemporaryDirectory(prefix="ddk-probe-", dir="/tmp") as temporary:
            work = Path(temporary)
            env = os.environ.copy()
            env["LC_ALL"] = "C"
            for key, dirname in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                                  ("XDG_DATA_HOME", "data")):
                directory = work / dirname
                directory.mkdir(mode=0o700)
                env[key] = str(directory)
            runtime = Path(env.get("XDG_RUNTIME_DIR", "/tmp/runtime-fieldstation"))
            if not runtime.is_absolute() or runtime.is_symlink():
                raise ProbeError("The container runtime directory is invalid")
            runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
            if runtime.stat().st_uid != os.getuid() or runtime.stat().st_mode & 0o077:
                raise ProbeError("The container runtime directory must be private and owned by this user")
            env["XDG_RUNTIME_DIR"] = str(runtime)
            for stage, function in (("kvm_smm", check_kvm), ("libvirt_session", check_libvirt),
                                    ("disposable_tpm", check_tpm)):
                report["checks"][stage] = function(work, env)
        report["ok"] = True
        report["result"] = "PASS"
    except Exception as exc:
        report["result"] = "FAIL"
        report["failed_check"] = stage
        report["error"] = str(exc)[-MAX_DETAIL:]
    print("DDK_FIELDSTATION_PROBE_RESULT=" + json.dumps(report, sort_keys=True), flush=True)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
