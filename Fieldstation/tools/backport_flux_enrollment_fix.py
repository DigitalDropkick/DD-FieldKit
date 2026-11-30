#!/usr/bin/env python3
"""Apply the one-line Flux enrollment fix to the published 0.3.0 Acer drive.

This deliberately leaves VERSION at 0.3.0. The complete 0.3.1 release also
contains this correction. No guest configuration or state file is written.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile

KIT_ID = "d26b2b8c-8dba-462c-a880-275b1cb702cb"
VM_ID = "38820cc9-5b2c-4e88-a051-8e17e44d4297"
OLD_HASH = "6ed4b8b8f81a9bf5c42f98b76a3452445ace1347a9d3aceec1ffd8e522a74a03"
NEW_HASH = "f433412f5fe391953bd335e4acc4e274c9514c87c27c5f7e51a461058fd68fab"
OLD_MANIFEST = "e144cc51475852c2f17b9d3161bfebfa657763a5d94b9049ec6d1bbb664d5e6f"
NEW_MANIFEST = "426b090482970404a6bb75eccd0965ced594e573cf5b1446a0a0ec4e6c3794c8"
OLD_LINE = b'base = private_root(core.local_data_dir() / config["kit_id"] / "containers", drive)'
NEW_LINE = b'base = private_root(core.local_data_dir() / "enrollment-probes", drive)'


def apply_fix(drive, backup_parent):
    kit = (Path(drive) / "Fieldstation").resolve(strict=True)
    backup_parent = Path(backup_parent)
    if backup_parent.resolve().is_relative_to(Path(drive).resolve()):
        raise RuntimeError("Code backups must be on the host, outside the drive.")
    specs = [
        (kit / "app/container_backend.py", OLD_HASH, NEW_HASH, OLD_LINE, NEW_LINE),
        (kit / "MANIFEST.sha256", OLD_MANIFEST, NEW_MANIFEST,
         (OLD_HASH + "  app/container_backend.py\n").encode(),
         (NEW_HASH + "  app/container_backend.py\n").encode()),
    ]
    jobs = []
    for path, old_hash, new_hash, old, new in specs:
        if path.is_symlink() or not path.resolve(strict=True).is_relative_to(kit):
            raise RuntimeError("Unexpected code path: " + str(path))
        before = path.read_bytes()
        digest = hashlib.sha256(before).hexdigest()
        if digest not in (old_hash, new_hash):
            raise RuntimeError("Unrecognized file; nothing changed: " + str(path))
        if digest == new_hash:
            continue
        if before.count(old) != 1:
            raise RuntimeError("Expected replacement was not unique: " + str(path))
        after = before.replace(old, new)
        if hashlib.sha256(after).hexdigest() != new_hash:
            raise RuntimeError("Patched checksum mismatch: " + str(path))
        if path.suffix == ".py":
            compile(after, str(path), "exec")
        jobs.append((path, before, after))
    if not jobs:
        return None

    backup_parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="flux-enrollment-", dir=backup_parent))
    for path, before, _ in jobs:
        with (backup / path.name).open("xb") as handle:
            handle.write(before)
            handle.flush()
            os.fsync(handle.fileno())

    staged = []
    try:
        for path, _, after in jobs:
            fd, temporary = tempfile.mkstemp(prefix=".ddk-enrollment-fix-", dir=path.parent)
            temporary = Path(temporary)
            staged.append((path, temporary))
            with os.fdopen(fd, "wb") as handle:
                handle.write(after)
                handle.flush()
                os.fsync(handle.fileno())
        for path, temporary in staged:
            os.replace(temporary, path)
    finally:
        for _, temporary in staged:
            temporary.unlink(missing_ok=True)
    return backup


def main():
    if socket.gethostname() != "Acer-U26" or os.getuid() != 1000:
        raise SystemExit("Run this as astro on Acer-U26.")
    os.umask(0o077)
    drive = Path("/run/media/astro/Ventoy")
    if not drive.is_mount():
        raise SystemExit("Ventoy is not mounted at the expected location.")
    config = json.loads((drive / "Fieldstation/fieldstation.json").read_text())
    if config.get("kit_id") != KIT_ID or config.get("vm", {}).get("uuid") != VM_ID:
        raise SystemExit("This is not the expected Fieldstation drive.")
    state = subprocess.check_output(
        ["virsh", "-c", "qemu:///session", "domstate", VM_ID],
        text=True, timeout=10, env={**os.environ, "LC_ALL": "C"},
    ).strip()
    if state != "shut off" or os.path.lexists(drive / "Fieldstation/state/vm-running.lock"):
        raise SystemExit("Keep the guest shut off and wait for its launcher lock to release.")
    backup = apply_fix(drive, Path.home() / ".local/share/ddk-fieldstation" / KIT_ID / "code-backups")
    print("0.3.0 enrollment fix applied." if backup else "0.3.0 enrollment fix already applied.")
    if backup:
        print("Original code backup:", backup)
    print("Guest disk, TPM, NVRAM and host enrollment were not changed.")


if __name__ == "__main__":
    main()
