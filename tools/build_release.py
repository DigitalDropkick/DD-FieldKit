#!/usr/bin/env python3
"""Build a deterministic, source-only Fieldstation install ZIP.

Only packaging/kit-files.txt is included. The archive manifest is recomputed
without changing Fieldstation/MANIFEST.sha256 in the checkout. ZIP_STORED avoids
compression-library differences; file order, timestamps, and modes are fixed.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import zipfile


MANIFEST = "Fieldstation/MANIFEST.sha256"
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
MAX_SOURCE_BYTES = 4 * 1024 * 1024
CRLF_FILES = {"Fieldstation/SETUP-Windows.cmd", "Fieldstation/START-Windows.cmd"}
LIVE_PARTS = {"state", "vm", "swtpm", "nvram", "source-exports", "containers",
              "enrollment-probes", ".ssh", ".aws", ".azure", ".gnupg"}
LIVE_NAMES = {"fieldstation.json", "host.json", "install.json", "runtime.json", "resources.json",
              "container-session.json", "session.json", "shutdown-request.json", "owner.json", "status.json",
              "host.stop", "credentials", "credentials.json", "secrets.json", "authorized_keys",
              "known_hosts"}
LIVE_SUFFIXES = (".raw", ".qcow", ".qcow2", ".vmdk", ".vdi", ".vhd", ".vhdx", ".img", ".iso",
                 ".fd", ".nvram", ".permall", ".volatilestate", ".savestate", ".save", ".sav", ".tpm",
                 ".pid", ".sock", ".lock", ".log", ".env", ".pem", ".key", ".p12", ".pfx", ".kdbx")
LIVE_PREFIXES = (".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".portable-stage-",
                 ".ddk-enrollment-", ".ddk-tpm-probe-", "tailscaled.state")
CACHES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


class BuildError(ValueError):
    pass


def forbidden_path(value):
    parts = PurePosixPath(value).parts
    return (any(part.lower() in LIVE_PARTS for part in parts)
            or any(part.lower().startswith(LIVE_PREFIXES) for part in parts)
            or parts[-1].lower() in LIVE_NAMES or parts[-1].lower().endswith(LIVE_SUFFIXES))


def safe_relative(value):
    path = PurePosixPath(value)
    if (not re.fullmatch(r"[A-Za-z0-9_./-]+", value) or path.is_absolute()
            or path.as_posix() != value or len(path.parts) < 2
            or path.parts[0] != "Fieldstation" or any(part in {".", ".."} for part in path.parts)):
        raise BuildError("Unsafe allowlist path: " + value)
    if forbidden_path(value):
        raise BuildError("Operational state or credentials cannot be packaged: " + value)
    return path


def read_allowlist(path):
    entries, seen = {}, set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 2 or fields[0] not in {"0644", "0755"}:
            raise BuildError(f"Invalid allowlist entry at line {number}")
        name = str(safe_relative(fields[1]))
        if name.lower() in seen:
            raise BuildError("Duplicate or case-colliding allowlist path: " + name)
        seen.add(name.lower())
        entries[name] = int(fields[0], 8)
    if MANIFEST not in entries or not entries:
        raise BuildError("The allowlist must include the generated " + MANIFEST)
    if entries[MANIFEST] != 0o644:
        raise BuildError("The generated manifest must use mode 0644")
    return entries


def checked_file(root, relative):
    path = root
    for part in PurePosixPath(relative).parts:
        path = path / part
        if path.is_symlink():
            raise BuildError("Symbolic links cannot be packaged: " + relative)
    try:
        if not path.resolve(strict=True).is_relative_to(root) or not path.is_file():
            raise BuildError("Source path is not a regular file inside the repository: " + relative)
    except OSError as exc:
        raise BuildError("Missing source file: " + relative) from exc
    return path


def check_kit_tree(root):
    kit = root / "Fieldstation"
    if kit.is_symlink() or not kit.is_dir():
        raise BuildError("Fieldstation must be a real directory in the repository")

    def walk_error(error):
        raise BuildError("Cannot inspect the kit source tree: " + str(error))

    for directory, directories, files in os.walk(kit, followlinks=False, onerror=walk_error):
        for name in directories + files:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise BuildError("Symbolic links are not allowed in the kit source tree: " + relative)
            if forbidden_path(relative):
                raise BuildError("Remove live state or credentials from the source checkout before packaging: " + relative)
        directories[:] = [name for name in directories if name not in CACHES]


def release_payload(root, allowlist=None):
    root = Path(root).resolve(strict=True)
    check_kit_tree(root)
    entries = read_allowlist(Path(allowlist) if allowlist else root / "packaging/kit-files.txt")
    payload = {}
    for name in sorted(entries):
        path = checked_file(root, name)
        if name == MANIFEST:
            continue  # The tracked manifest must exist, but its archive bytes are generated below.
        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise BuildError("Unexpectedly large source file: " + name)
        data = path.read_bytes()
        try:
            data.decode("utf-8")
        except UnicodeError as exc:
            raise BuildError("The install kit contains only UTF-8 source text: " + name) from exc
        if b"\0" in data:
            raise BuildError("Binary data is not allowed in the source-only install kit: " + name)
        if name in CRLF_FILES:
            remainder = data.replace(b"\r\n", b"")
            if b"\r" in remainder or b"\n" in remainder:
                raise BuildError("Preserve the published CRLF line endings in " + name)
        elif b"\r" in data:
            raise BuildError("Expected LF line endings in " + name)
        payload[name] = data
    payload[MANIFEST] = "".join(
        hashlib.sha256(data).hexdigest() + "  " + name.removeprefix("Fieldstation/") + "\n"
        for name, data in sorted(payload.items())).encode("utf-8")
    return entries, payload


def source_version(payload):
    try:
        tree = ast.parse(payload["Fieldstation/app/core.py"].decode("utf-8"))
        values = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "VERSION" for target in node.targets)
                  and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)]
    except (KeyError, SyntaxError, UnicodeError) as exc:
        raise BuildError("Cannot read the release VERSION from app/core.py") from exc
    if len(values) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?", values[0]):
        raise BuildError("app/core.py must define one literal release VERSION")
    return values[0]


def build_release(root, output=None, *, allowlist=None, check=False):
    root = Path(root).resolve(strict=True)
    entries, payload = release_payload(root, allowlist)
    version = source_version(payload)
    if check:
        if (root / MANIFEST).read_bytes() != payload[MANIFEST]:
            raise BuildError("The tracked manifest differs from the current source payload")
        return {"checked": True, "version": version, "files": len(payload), "manifest_matches": True}
    output = Path(output).absolute() if output else root / "dist" / f"DDK-Fieldstation-Install-Kit-{version}.zip"
    if output.is_symlink() or output.resolve().is_relative_to(root / "Fieldstation"):
        raise BuildError("The release output must not overwrite the kit tree or a symbolic link")
    if output.suffix.lower() != ".zip":
        raise BuildError("The release output must be a .zip file")
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".ddk-release-", suffix=".tmp", dir=output.parent)
    try:
        with os.fdopen(descriptor, "w+b") as handle:
            with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
                for name in sorted(payload):
                    info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
                    info.create_system = 3
                    info.create_version = 20
                    info.extract_version = 20
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = (stat.S_IFREG | entries[name]) << 16
                    info.internal_attr = 1  # All allowlisted payloads are text.
                    archive.writestr(info, payload[name])
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"archive": str(output), "version": version, "files": len(payload),
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Repository root (defaults to this script's repository)")
    parser.add_argument("--output", type=Path, help="ZIP destination; defaults to dist/ under the repository")
    parser.add_argument("--check", action="store_true", help="Verify source paths and the tracked manifest without writing a ZIP")
    args = parser.parse_args()
    if args.check and args.output:
        parser.error("--check and --output cannot be combined")
    try:
        print(json.dumps(build_release(args.root, args.output, check=args.check), indent=2))
    except (BuildError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print("Release build failed: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
