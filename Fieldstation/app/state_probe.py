#!/usr/bin/env python3
"""Load and reopen a disposable copy of an existing TPM 2.0 directory.

The original permanent state is only read. No swtpm_setup/manufacturing operation
is used. Persistent test bytes stay on the selected filesystem; sockets and logs
stay in a private directory on the local Linux filesystem.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import struct
import subprocess
import tempfile
import time


PERMANENT = "tpm2-00.permall"
MAX_STATE = 32 * 1024 * 1024


class StateProbeError(RuntimeError):
    pass


def permanent_bytes(directory: Path) -> bytes:
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise StateProbeError("TPM state must be an existing real directory: " + str(directory))
    entries = {entry.name for entry in directory.iterdir()}
    if entries - {PERMANENT, ".lock"}:
        raise StateProbeError("Unexpected TPM state files; saved/volatile state cannot be migrated: "
                              + ", ".join(sorted(entries - {PERMANENT, '.lock'})))
    path = directory / PERMANENT
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= MAX_STATE:
                raise StateProbeError("The existing permanent TPM state is missing, empty, or too large.")
            data = handle.read(MAX_STATE + 1)
            after = os.fstat(handle.fileno())
    except OSError as exc:
        raise StateProbeError("Cannot read existing permanent TPM state: " + str(exc)) from exc
    if len(data) != before.st_size or (before.st_size, before.st_mtime_ns, before.st_ino) != (
            after.st_size, after.st_mtime_ns, after.st_ino):
        raise StateProbeError("TPM state changed while it was read; keep the guest shut off.")
    return data


def read_exact(connection, size):
    data = bytearray()
    deadline = time.monotonic() + 8
    while len(data) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StateProbeError("TPM response timed out.")
        connection.settimeout(remaining)
        piece = connection.recv(size - len(data))
        if not piece:
            raise StateProbeError("TPM closed its connection before completing a response.")
        data.extend(piece)
    return bytes(data)


def tpm_command(connection, command, body=b""):
    connection.sendall(struct.pack(">HII", 0x8001, 10 + len(body), command) + body)
    tag, size, result = struct.unpack(">HII", read_exact(connection, 10))
    if tag != 0x8001 or not 10 <= size <= 1024 * 1024:
        raise StateProbeError("Invalid TPM response header.")
    payload = read_exact(connection, size - 10)
    if result:
        raise StateProbeError(f"TPM command 0x{command:x} failed with 0x{result:x}.")
    return payload


def persistent_identity(connection):
    # Public portions of persistent objects are stable across clean restarts.
    # A valid original TPM can have zero such objects; never manufacture one.
    identities = {}
    start = 0x81000000
    for _ in range(64):
        payload = tpm_command(connection, 0x17A, struct.pack(">III", 1, start, 64))
        if len(payload) < 9:
            raise StateProbeError("Incomplete TPM persistent-handle response.")
        more, capability, count = struct.unpack(">BII", payload[:9])
        if capability != 1 or count > 64 or len(payload) != 9 + 4 * count:
            raise StateProbeError("Invalid TPM persistent-handle response.")
        handles = struct.unpack(">" + "I" * count, payload[9:]) if count else ()
        for handle in handles:
            if not start <= handle <= 0x81FFFFFF or handle in identities:
                raise StateProbeError("Invalid TPM persistent handle.")
            public = tpm_command(connection, 0x173, struct.pack(">I", handle))
            identities[handle] = hashlib.sha256(public).hexdigest()
        if not more:
            return identities
        if not handles or handles[-1] == 0x81FFFFFF:
            raise StateProbeError("Invalid TPM persistent-handle pagination.")
        start = handles[-1] + 1
    raise StateProbeError("The TPM has too many persistent handles for this probe.")


def _stop_owned(process):
    if process.poll() is None:
        try:
            process.terminate()
        except ProcessLookupError:
            process.wait(timeout=3)
            return
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


def _cycle(state, local, cycle, swtpm_path, ioctl_path):
    ctrl, server = local / f"{cycle}.ctrl", local / f"{cycle}.sock"
    if max(len(os.fsencode(ctrl)), len(os.fsencode(server))) > 100:
        raise StateProbeError("The local runtime path is too long for Unix sockets.")
    log = local / f"swtpm-{cycle}.log"
    args = [str(swtpm_path), "socket", "--tpm2", "--tpmstate", f"dir={state}",
            "--ctrl", f"type=unixio,path={ctrl}", "--server", f"type=unixio,path={server}",
            "--flags", "startup-clear"]
    environment = {**os.environ, "LC_ALL": "C", "LANG": "C"}
    with log.open("x+") as output:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                   env=environment, start_new_session=True)
        try:
            deadline = time.monotonic() + 12
            while not (ctrl.is_socket() and server.is_socket()):
                if process.poll() is not None:
                    raise StateProbeError("swtpm exited before opening its test sockets.")
                if time.monotonic() >= deadline:
                    raise StateProbeError("swtpm did not open its test sockets in time.")
                time.sleep(0.05)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(8)
                connection.connect(str(server))
                identity = persistent_identity(connection)
                # TPM2_Shutdown(TPM_SU_CLEAR) affects only the disposable copy.
                tpm_command(connection, 0x145, struct.pack(">H", 0))
            result = subprocess.run([str(ioctl_path), "--unix", str(ctrl), "-s"],
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                    timeout=10, env=environment)
            if result.returncode:
                raise StateProbeError("swtpm_ioctl shutdown failed: " + result.stderr.strip()[-1200:])
            if process.wait(timeout=10):
                raise StateProbeError("swtpm did not exit successfully after shutdown.")
            return identity
        except (OSError, subprocess.TimeoutExpired, StateProbeError) as exc:
            output.flush()
            detail = log.read_text(errors="replace")[-2400:].strip()
            raise StateProbeError(str(exc) + ("\n" + detail if detail else "")
                                  + "\nCheck the swtpm AppArmor denial and the drive's mount permissions; "
                                    "no security policy was changed.") from exc
        finally:
            _stop_owned(process)


def probe_tpm_copy(source_dir, scratch_parent, local_work, *,
                   swtpm_path="/usr/bin/swtpm", ioctl_path="/usr/bin/swtpm_ioctl"):
    source_dir, scratch_parent, local_work = map(Path, (source_dir, scratch_parent, local_work))
    original = permanent_bytes(source_dir)
    if scratch_parent.is_symlink() or not scratch_parent.is_dir():
        raise StateProbeError("The disposable TPM parent must already be a real directory.")
    if local_work.is_symlink() or not local_work.is_dir():
        raise StateProbeError("The local socket parent must already be a real directory.")
    for name in (swtpm_path, ioctl_path):
        if not Path(name).is_absolute() or not os.access(name, os.X_OK):
            raise StateProbeError("A host-installed TPM executable is missing: " + str(name))
    with tempfile.TemporaryDirectory(prefix=".ddk-tpm-probe-", dir=scratch_parent) as temporary, \
            tempfile.TemporaryDirectory(prefix="tpm-", dir=local_work) as local_temporary:
        state, local = Path(temporary), Path(local_temporary)
        target = state / PERMANENT
        with target.open("xb") as handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
        if target.read_bytes() != original:
            raise StateProbeError("TPM test-copy verification failed.")
        first = _cycle(state, local, 1, swtpm_path, ioctl_path)
        first_bytes = permanent_bytes(state)
        # libtpms 0.10.2 increments persistent reset counters on startup-clear.
        # Observing changed bytes proves an actual state write on this filesystem,
        # beyond merely loading an already valid blob twice.
        if first_bytes == original:
            raise StateProbeError("No persistent TPM state write was observed in the disposable copy.")
        second = _cycle(state, local, 2, swtpm_path, ioctl_path)
        if first != second:
            raise StateProbeError("Persistent TPM public identities changed after reopening the copy.")
        if permanent_bytes(state) == first_bytes:
            raise StateProbeError("No persistent TPM state write was observed after reopening the copy.")
        if permanent_bytes(source_dir) != original:
            raise StateProbeError("The original TPM state changed during the disposable probe.")
    return {"ok": True, "existing_state_loaded": True, "disposable_copy_reopened": True,
            "persistent_public_identities_unchanged": True, "persistent_key_count": len(first),
            "persistent_state_writes_observed": True,
            "source_bytes_unchanged": True, "manufactured_tpm": False,
            "state_sha256": hashlib.sha256(original).hexdigest()}


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--scratch-parent", type=Path, required=True)
    parser.add_argument("--local-work", type=Path, required=True)
    args = parser.parse_args(arguments)
    try:
        print(json.dumps(probe_tpm_copy(args.state_dir, args.scratch_parent, args.local_work)))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "manufactured_tpm": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
