#!/usr/bin/env python3
"""Check or assemble the single-file runtime preparer from its audited sources.

No code from the template or embedded probe is executed. With no arguments,
compare the assembled bytes with Fieldstation/tools/prepare_container_runtime.py.
Use --write deliberately after editing development/runtime/ source files.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


TARGET = "Fieldstation/tools/prepare_container_runtime.py"
PLACEHOLDER = "__PROBE_SOURCE__"


class AssemblyError(ValueError):
    pass


def source_text(root, relative):
    path = root
    for part in Path(relative).parts:
        path = path / part
        if path.is_symlink():
            raise AssemblyError("Refusing a symbolic link in assembly input: " + relative)
    data = path.read_bytes()
    if b"\r" in data or b"\0" in data:
        raise AssemblyError("Assembly inputs must be UTF-8 text with LF line endings: " + relative)
    return data.decode("utf-8")


def assemble(root):
    root = Path(root).resolve(strict=True)
    template = source_text(root, "development/runtime/prepare_template.py")
    probe = source_text(root, "development/runtime/runtime_probe.py")
    if template.count(PLACEHOLDER) != 1 or "RUNTIME_PROBE = " + PLACEHOLDER not in template:
        raise AssemblyError("The template must contain exactly one RUNTIME_PROBE placeholder")
    # Preserve the original plain-text representation; no eval or template execution.
    if "'''" in probe or not probe.endswith("\n"):
        raise AssemblyError("The embedded probe must end with LF and cannot contain triple single quotes")
    result = template.replace(PLACEHOLDER, "r'''" + probe + "'''")
    tree = ast.parse(result, filename=TARGET)
    values = [node.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "RUNTIME_PROBE" for target in node.targets)]
    if len(values) != 1 or ast.literal_eval(values[0]) != probe:
        raise AssemblyError("The assembled literal does not preserve the probe's exact source bytes")
    return result.encode("utf-8")


def check_or_write(root, *, write=False):
    root = Path(root).resolve(strict=True)
    assembled = assemble(root)
    target = root / TARGET
    current = source_text(root, TARGET).encode("utf-8")
    if current != assembled:
        if not write:
            raise AssemblyError("The canonical preparer differs; review the source changes, then run with --write")
        descriptor, temporary = tempfile.mkstemp(prefix=".ddk-preparer-", dir=target.parent)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(assembled)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o644)
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return {"file": TARGET, "matches": True, "written": bool(write and current != assembled),
            "sha256": hashlib.sha256(assembled).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check only; this is also the default")
    mode.add_argument("--write", action="store_true", help="Replace the canonical preparer after deliberate source edits")
    args = parser.parse_args()
    try:
        print(json.dumps(check_or_write(args.root, write=args.write), indent=2))
    except (AssemblyError, OSError, ValueError, SyntaxError) as exc:
        print("Runtime preparer assembly failed: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
