#!/usr/bin/env python3
"""Move a stopped source VM's live TPM/UEFI storage onto its external drive.

This is a guarded, one-time source conversion. It never copies or starts the
guest disk, manufactures a replacement TPM, or resets NVRAM. After publication,
the drive's state is authoritative; old local backups must not be restored over
state belonging to a subsequently booted guest.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import copy
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET

APP = Path(__file__).resolve().parents[1] / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))
import core
import libvirt_backend
import portable_profile
import state_probe


URI = "qemu:///session"
REQUIREMENTS = {"qemu": "10.2", "libvirt": "12.0", "swtpm": "0.10.1", "libtpms": "0.10.2"}
PACKAGES = {"qemu-system-x86": "10.2", "qemu-utils": "10.2", "libvirt0": "12.0",
            "libvirt-clients": "12.0", "swtpm": "0.10.1", "swtpm-tools": "0.10.1",
            "libtpms0": "0.10.2"}


class ExportError(RuntimeError):
    pass


def _run(arguments, *, input_text=None, timeout=20):
    try:
        result = subprocess.run([str(x) for x in arguments], input=input_text,
                                capture_output=True, text=True, timeout=timeout,
                                env={**os.environ, "LC_ALL": "C", "LANG": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExportError("Command did not complete: " + str(arguments[0]) + ": " + str(exc)) from exc
    if result.returncode:
        raise ExportError(Path(arguments[0]).name + " failed: "
                          + (result.stderr or result.stdout).strip()[-2400:])
    return result.stdout


def virsh(*arguments, input_text=None):
    return _run(["/usr/bin/virsh", "--connect", URI, *arguments], input_text=input_text)


def stopped(guest_uuid):
    current = virsh("domstate", guest_uuid).strip().lower()
    if current != "shut off":
        raise ExportError("The source VM must be fully shut off; its state is " + repr(current) + ".")
    fields = {key.strip().lower(): value.strip().lower()
              for key, value in (line.split(":", 1) for line in virsh("dominfo", guest_uuid).splitlines()
                                 if ":" in line)}
    if fields.get("managed save") != "no":
        raise ExportError("Managed saved state exists or could not be excluded. Resume the VM and shut it down normally.")
    if fields.get("autostart") not in {"disable", "disabled", "no"}:
        raise ExportError("Disable this VM's libvirt guest autostart before exporting: "
                          "virsh -c qemu:///session autostart " + guest_uuid + " --disable. "
                          "The insertion prompt can remain enabled.")
    return fields


def dump_xml(guest_uuid):
    return virsh("dumpxml", guest_uuid, "--inactive", "--security-info")


def _xml_digest(text):
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ExportError("XML entities are not accepted.")
    try:
        return hashlib.sha256(ET.canonicalize(text, strip_text=True).encode()).hexdigest()
    except ET.ParseError as exc:
        raise ExportError("Invalid source XML.") from exc


def _source_binding(config):
    source = config.get("vm", {}).get("source_libvirt", {})
    if platform.system() != "Linux" or core.native_host_arch() != "x86_64" or os.geteuid() == 0:
        raise ExportError("Run source export on the Acer as its original nonroot Linux desktop user, without sudo.")
    if (source.get("connection") != URI or source.get("host") != platform.node()
            or type(source.get("uid")) is not int or source["uid"] != os.getuid()):
        raise ExportError("Source export must run on the original host and user recorded by the working Acer setup.")
    if not source.get("domain"):
        raise ExportError("The original domain name is missing.")
    return source


def versions():
    text = _run(["/usr/bin/dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Status}\n", *PACKAGES])
    result = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 3 or parts[2] != "installed":
            raise ExportError("An expected virtualization package is not installed: " + line)
        result[parts[0].split(":", 1)[0]] = parts[1]
    for package, wanted in PACKAGES.items():
        value = result.get(package, "").split(":", 1)[-1]
        match = re.match(r"(\d+\.\d+(?:\.\d+)?)", value)
        if not match or match[1].split(".")[:len(wanted.split("."))] != wanted.split("."):
            raise ExportError(f"Source runtime changed: {package}={result.get(package)!r}; expected upstream {wanted}.")
    return result


def _real_directory(path, *, create=False, mode=0o700):
    path = Path(path).absolute()
    for part in [*reversed(path.parents), path]:
        if part.is_symlink():
            raise ExportError("Refusing a symbolic link in a state directory path: " + str(part))
    if create:
        path.mkdir(parents=True, mode=mode, exist_ok=True)
    if not path.is_dir():
        raise ExportError("Expected a real directory: " + str(path))
    return path


def _file_bytes(path, *, maximum=64 * 1024 * 1024, allow_symlink=False):
    path = Path(path)
    if allow_symlink:
        path = path.resolve(strict=True)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= maximum:
                raise ExportError("Expected a nonempty regular firmware/state file: " + str(path))
            data = handle.read(maximum + 1)
            after = os.fstat(handle.fileno())
    except OSError as exc:
        raise ExportError("Cannot read source file " + str(path) + ": " + str(exc)) from exc
    if len(data) != before.st_size or (before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_ino, after.st_size, after.st_mtime_ns):
        raise ExportError("A source firmware/state file changed while being read: " + str(path))
    return data


def _write_new(path, data, *, private=False):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        if private:
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as output:
            fd = None
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
    finally:
        if fd is not None:
            os.close(fd)
    if _file_bytes(path) != data:
        raise ExportError("Copy verification failed: " + str(path))


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_config(path, payload):
    temporary = path.with_name(".fieldstation-portable-" + uuid.uuid4().hex + ".json")
    try:
        _write_new(temporary, payload)
        os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


class TpmDirectoryLock:
    """Match swtpm 0.10.1's F_SETLK write lock on .lock, from byte 0 to EOF."""
    def __init__(self, directory, *, create=False):
        self.directory, self.create, self.fd = Path(directory), create, None

    def __enter__(self):
        _real_directory(self.directory)
        flags = os.O_RDWR | os.O_NOFOLLOW | (os.O_CREAT if self.create else 0)
        try:
            self.fd = os.open(self.directory / ".lock", flags, 0o600)
            info = os.fstat(self.fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size != 0:
                raise ExportError("The TPM .lock is not an ordinary empty lock file.")
            fcntl.lockf(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 0, 0, os.SEEK_SET)
            return self
        except (OSError, ExportError) as exc:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            raise ExportError("Cannot acquire exclusive source/state TPM lock: " + str(exc)) from exc

    def __exit__(self, *unused):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def _disk_identity(path):
    result = path.stat()
    return (result.st_dev, result.st_ino, result.st_size, result.st_mtime_ns, result.st_ctime_ns)


def _native_binding(config):
    return {"schema_version": 1, "runtime": "native", "host": platform.node(), "uid": os.getuid(),
            "domain": config["vm"]["source_libvirt"]["domain"], "uuid": config["vm"]["uuid"],
            "profile_sha256": config["vm"]["profile"]["sha256"], "kit_id": config["kit_id"],
            "layout_sha256": portable_profile.layout_hash(config),
            "connection": URI}


def install_source_helper(drive, binding, no_start):
    from install_host_unix import install
    return install(drive / "Fieldstation", drive, portable_binding=binding, start_now=not no_start)


def _source_files(root, config):
    loader, nvram = root.find("os/loader"), root.find("os/nvram")
    backend = root.find("devices/tpm/backend")
    if loader is None or nvram is None or backend is None:
        raise ExportError("The source must have its existing UEFI CODE, NVRAM and emulator TPM.")
    if loader.get("format", "raw") != "raw" or nvram.get("format", "raw") != "raw":
        raise ExportError("This source export requires the existing explicitly raw UEFI storage.")
    if backend.find("source") is not None:
        raise ExportError("The old source already has an explicit TPM state location. Review the prior migration; do not recopy home state.")
    if backend.find("encryption") is not None:
        raise ExportError("Encrypted TPM backend state requires its own secret-preserving migration.")
    code, variables, template = (loader.text or "").strip(), (nvram.text or "").strip(), nvram.get("template", "")
    if not all(value and Path(value).is_absolute() for value in (code, variables, template)):
        raise ExportError("The existing CODE, NVRAM and NVRAM template need explicit absolute source paths.")
    base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    if not base.is_absolute():
        raise ExportError("XDG_CONFIG_HOME must be an absolute path.")
    tpm_dir = _real_directory(base / "libvirt/qemu/swtpm" / config["vm"]["uuid"] / "tpm2")
    return {"OVMF_CODE.fd": Path(code), "OVMF_VARS.fd": Path(variables),
            "OVMF_VARS_TEMPLATE.fd": Path(template)}, tpm_dir


def _source_resources(root):
    memory = root.find("memory")
    current = root.find("currentMemory")
    cpu = root.find("vcpu")
    if memory is None or current is None or cpu is None:
        raise ExportError("The source has no explicit memory/currentMemory/vCPU allocation.")
    units = {"b": 1, "bytes": 1, "kb": 1000, "kib": 1024, "mb": 1000 ** 2,
             "mib": 1024 ** 2, "gb": 1000 ** 3, "gib": 1024 ** 3}
    try:
        maximum = int(memory.text) * units[memory.get("unit", "KiB").lower()]
        actual = int(current.text) * units[current.get("unit", "KiB").lower()]
        cpus = int(cpu.text)
    except (KeyError, TypeError, ValueError) as exc:
        raise ExportError("Invalid source memory/vCPU allocation.") from exc
    if maximum != actual or actual % (1024 ** 2) or cpus < 1:
        raise ExportError("Source memory balloon/hotplug allocations require manual review before export.")
    return actual // (1024 ** 2), cpus


def export_portable(drive, *, no_start=False, install_helper=True):
    drive = _real_directory(Path(drive).resolve(strict=True))
    if drive == Path("/") or not os.path.ismount(drive):
        raise ExportError("--drive must be the actual mounted external-drive root.")
    config_path = drive / "Fieldstation/fieldstation.json"
    original_config_bytes = _file_bytes(config_path, maximum=core.MAX_CONFIG)
    config = core.load_config(drive)
    _source_binding(config)
    guest_uuid = config["vm"]["uuid"]
    lock = core.DriveLock(drive, config["kit_id"])
    lock.acquire()
    keep_lock = False
    staged = None
    published = False
    define_attempted = False
    backup = None
    result = None
    with ExitStack() as stack:
        try:
            stopped(guest_uuid)
            source_xml = dump_xml(guest_uuid)
            if config.get("schema_version") == 2:
                portable_profile.validate_config(config, drive)
                portable_profile.validate_native_definition(source_xml, config, drive)
                state_dir = core.drive_file(drive, config["vm"]["tpm"]["state_dir"] + "/" + state_probe.PERMANENT).parent
                stack.enter_context(TpmDirectoryLock(state_dir))
                stopped(guest_uuid)
                binding = _native_binding(config)
                result = {"ok": True, "already_portable": True, "source_vm_started": False,
                          "state_recopied": False, "portable_binding": binding}
                if install_helper:
                    result["host_setup"] = install_source_helper(drive, binding, no_start)
                return result
            if config.get("schema_version") != 1 or config["vm"].get("backend") != "libvirt":
                raise ExportError("Start from the working original-host v0.2 libvirt configuration.")
            package_versions = versions()
            root, unused_disk, disk = libvirt_backend.validate_source_xml(source_xml, config, drive)
            # Strictly validate every preserved device before reading any TPM data.
            profile_text = portable_profile.make_profile(source_xml, config)
            resources = _source_resources(root)
            source_paths, source_tpm = _source_files(root, config)
            stack.enter_context(TpmDirectoryLock(source_tpm))
            stopped(guest_uuid)
            if _xml_digest(dump_xml(guest_uuid)) != _xml_digest(source_xml):
                raise ExportError("The source definition changed during preflight.")
            disk_identity = _disk_identity(disk)
            files = {name: _file_bytes(path, allow_symlink=name != "OVMF_VARS.fd")
                     for name, path in source_paths.items()}
            original_tpm = state_probe.permanent_bytes(source_tpm)
            portable_rel = "Fieldstation/state/portable-" + guest_uuid
            state_parent = _real_directory(drive / "Fieldstation/state", create=True)
            final_dir = state_parent / ("portable-" + guest_uuid)
            if final_dir.exists() or final_dir.is_symlink():
                raise ExportError("Portable state already exists but schema2 is not published. "
                                  "Review the interrupted migration; existing state was not overwritten.")
            backup_parent = _real_directory(core.local_data_dir() / config["kit_id"] / "source-exports", create=True)
            if backup_parent.resolve().is_relative_to(drive):
                raise ExportError("Source backups must be on the host's local storage, outside the external drive.")
            backup = Path(tempfile.mkdtemp(prefix=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-"),
                                           dir=backup_parent))
            os.chmod(backup, 0o700)
            _write_new(backup / "source-domain.xml", source_xml.encode(), private=True)
            _write_new(backup / "fieldstation-v02.json", original_config_bytes, private=True)
            for name, content in files.items():
                _write_new(backup / name, content, private=True)
            _write_new(backup / state_probe.PERMANENT, original_tpm, private=True)
            staged = Path(tempfile.mkdtemp(prefix=".portable-stage-", dir=state_parent))
            (staged / "tpm").mkdir(mode=0o700)
            for name, content in files.items():
                _write_new(staged / name, content)
            _write_new(staged / "tpm" / state_probe.PERMANENT, original_tpm)
            _write_new(staged / "domain.xml", profile_text.encode())
            local_parent = Path(tempfile.mkdtemp(prefix="ddk-export-", dir="/tmp"))
            try:
                probe = state_probe.probe_tpm_copy(staged / "tpm", state_parent, local_parent)
            finally:
                shutil.rmtree(local_parent)
            # Holding both TPM locks also blocks direct libvirt starts racing the
            # two-path transition. Renaming the directory preserves its lock inode.
            stack.enter_context(TpmDirectoryLock(staged / "tpm", create=True))
            stopped(guest_uuid)
            if _xml_digest(dump_xml(guest_uuid)) != _xml_digest(source_xml):
                raise ExportError("The source definition changed during the disposable probe.")
            if _disk_identity(disk) != disk_identity or state_probe.permanent_bytes(source_tpm) != original_tpm:
                raise ExportError("The source disk/TPM changed during preflight; no source definition was changed.")
            for name, path in source_paths.items():
                if _file_bytes(path, allow_symlink=name != "OVMF_VARS.fd") != files[name]:
                    raise ExportError("Source UEFI bytes changed during preflight.")
            if _file_bytes(config_path, maximum=core.MAX_CONFIG) != original_config_bytes:
                raise ExportError("Drive configuration changed during preflight.")
            new_config = copy.deepcopy(config)
            new_config["schema_version"] = 2
            vm = new_config["vm"]
            vm["backend"] = "portable-libvirt"
            vm["profile"] = {"path": portable_rel + "/domain.xml", "sha256": portable_profile.profile_hash(profile_text)}
            vm["firmware"] = {"type": "uefi", "secure_boot": True,
                              "code": portable_rel + "/OVMF_CODE.fd",
                              "code_sha256": hashlib.sha256(files["OVMF_CODE.fd"]).hexdigest(),
                              "vars": portable_rel + "/OVMF_VARS.fd", "vars_size": len(files["OVMF_VARS.fd"]),
                              "template": portable_rel + "/OVMF_VARS_TEMPLATE.fd"}
            vm["tpm"] = {"model": "tpm-crb", "version": "2.0", "state_dir": portable_rel + "/tpm",
                         "state_file": state_probe.PERMANENT}
            vm["runtime_requirements"] = REQUIREMENTS.copy()
            if final_dir.exists() or final_dir.is_symlink():
                raise ExportError("The portable state destination appeared during export.")
            os.rename(staged, final_dir)
            staged = final_dir
            _sync_directory(state_parent)
            portable_profile.validate_config(new_config, drive)
            runtime_xml = portable_profile.render_profile(new_config, drive, *resources)
            payload = (json.dumps(new_config, indent=2) + "\n").encode()
            _write_new(backup / "portable-domain.xml", runtime_xml.encode(), private=True)
            _write_new(backup / "fieldstation-v03.json", payload, private=True)
            define_attempted = True
            virsh("define", "/dev/stdin", "--validate", input_text=runtime_xml)
            stopped(guest_uuid)
            portable_profile.validate_native_definition(dump_xml(guest_uuid), new_config, drive)
            # Publication is the commit point. Never restore old home state after
            # this point, even if installing the desktop helper subsequently fails.
            publish_config(config_path, payload)
            published = True
            binding = _native_binding(new_config)
            result = {"ok": True, "already_portable": False, "source_vm_started": False,
                      "disk_copied": False, "existing_tpm_preserved": True, "existing_nvram_preserved": True,
                      "source_definition_updated": True, "canonical_state": str(final_dir),
                      "private_source_backup": str(backup), "portable_binding": binding,
                      "source_package_versions": package_versions, "disposable_state_probe": probe,
                      "note": "The drive now holds live authoritative TPM/NVRAM. After any portable boot, "
                              "never restore old home-state backups against the newer guest disk."}
            if install_helper:
                result["host_setup"] = install_source_helper(drive, binding, no_start)
            return result
        except BaseException as failure:
            # An fsync failure after atomic rename may mean publication succeeded.
            # Read the current config before considering any pre-commit rollback.
            if define_attempted and not published:
                try:
                    current_bytes = config_path.read_bytes()
                    if current_bytes == payload:
                        published = True
                    elif current_bytes != original_config_bytes:
                        keep_lock = True
                        raise ExportError("Configuration changed during publication; retain the maintenance lock for review.")
                except (OSError, ValueError):
                    keep_lock = True
            if published:
                raise ExportError("Portable state was committed; the old state was not restored. "
                                  "Run source setup again to finish helper enrollment. Detail: " + str(failure)) from failure
            if define_attempted:
                try:
                    stopped(guest_uuid)
                    if _disk_identity(disk) != disk_identity or state_probe.permanent_bytes(source_tpm) != original_tpm:
                        raise ExportError("Source disk/TPM changed; rollback to older state is forbidden.")
                    for name, content in files.items():
                        if _file_bytes(source_paths[name], allow_symlink=name != "OVMF_VARS.fd") != content:
                            raise ExportError("Source firmware/state changed; automatic rollback is forbidden.")
                        if _file_bytes(final_dir / name) != content:
                            raise ExportError("Portable firmware/state changed; rollback is forbidden.")
                    if state_probe.permanent_bytes(final_dir / "tpm") != original_tpm:
                        raise ExportError("Portable TPM changed; rollback is forbidden.")
                    observed = dump_xml(guest_uuid)
                    if _xml_digest(observed) != _xml_digest(source_xml):
                        portable_profile.validate_native_definition(observed, new_config, drive)
                        virsh("define", "/dev/stdin", "--validate", input_text=source_xml)
                    stopped(guest_uuid)
                    if _xml_digest(dump_xml(guest_uuid)) != _xml_digest(source_xml):
                        raise ExportError("The original persistent definition could not be verified after rollback.")
                    if _file_bytes(config_path, maximum=core.MAX_CONFIG) != original_config_bytes:
                        raise ExportError("Drive config changed unexpectedly; rollback needs manual review.")
                except BaseException as rollback_error:
                    keep_lock = True
                    raise ExportError("Export was interrupted and safe rollback could not be verified. "
                                      "The drive lock and copied state were retained; do not launch or delete state. "
                                      f"Backup: {backup}. Export: {failure}. Recovery: {rollback_error}") from failure
            if staged is not None and staged.exists() and not keep_lock:
                shutil.rmtree(staged)
            if isinstance(failure, (KeyboardInterrupt, SystemExit)):
                raise
            raise ExportError("Source conversion was not committed; the original permanent state was preserved. "
                              + str(failure)) from failure
        finally:
            # A normal completed transaction or a fully verified pre-commit abort
            # can release the launcher's maintenance lock. Ambiguity fails closed.
            stack.close()
            if not keep_lock:
                lock.release()


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path, required=True)
    parser.add_argument("--no-start", action="store_true", help="Install the helper without starting its insertion watcher now")
    args = parser.parse_args(arguments)
    try:
        result = export_portable(args.drive, no_start=args.no_start)
        print(json.dumps(result, indent=2))
        return 0
    except (ExportError, core.FieldstationError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "guest_started": False}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
