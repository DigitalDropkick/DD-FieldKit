#!/usr/bin/env python3
"""Enroll this Linux desktop's verified container runtime for the portable VM."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import sys

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "app"))
sys.path.insert(0, str(KIT / "tools"))
import core
import portable_profile
import container_backend
import install_host_unix


def enroll(drive, *, runtime_manifest=None, start_now=True):
    if platform.system() != "Linux" or os.geteuid() == 0:
        raise core.FieldstationError("Run container host setup as the Linux desktop user without sudo.")
    drive = Path(drive).resolve(strict=True)
    config = core.load_config(drive)
    if config["vm"].get("backend") != "portable-libvirt":
        raise core.FieldstationError("First prepare the canonical portable state on Acer with --portable-source.")
    runtime_manifest = Path(runtime_manifest or
        Path.home() / ".local/share/ddk-fieldstation/runtimes/ubuntu26.04/runtime.json")
    if not runtime_manifest.is_absolute() or runtime_manifest.resolve().is_relative_to(drive):
        raise core.FieldstationError("Use the trusted runtime record stored on this computer.")
    lock = core.DriveLock(drive, config["kit_id"])
    lock.acquire()
    try:
        report = container_backend.enrollment_preflight(config, drive, runtime_manifest, drive_lock=lock)
        binding = {"schema_version": 1, "runtime": "docker", "host": platform.node(),
                   "uid": os.getuid(), "domain": config["vm"]["source_libvirt"]["domain"],
                   "uuid": config["vm"]["uuid"], "kit_id": config["kit_id"],
                   "profile_sha256": config["vm"]["profile"]["sha256"],
                   "layout_sha256": portable_profile.layout_hash(config),
                   "runtime_manifest": str(runtime_manifest)}
        portable_profile.check_binding(config, {"kit_id": config["kit_id"], "portable_binding": binding})
    finally:
        lock.release()
    installed = install_host_unix.install(drive / "Fieldstation", drive,
                                          portable_binding=binding, start_now=start_now)
    return {"ok": True, "host": platform.node(), "runtime": "docker",
            "preflight": report, "helper": installed,
            "next": "Use the resource picker to start the existing VM. The guest was not booted by setup."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path, required=True)
    parser.add_argument("--runtime-manifest", type=Path)
    parser.add_argument("--no-start", action="store_true")
    args = parser.parse_args()
    try:
        result = enroll(args.drive, runtime_manifest=args.runtime_manifest, start_now=not args.no_start)
        print(json.dumps(result, indent=2))
        return 0
    except (core.FieldstationError, install_host_unix.SetupError, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc),
                          "note": "No Fieldstation guest was booted by host setup."}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
