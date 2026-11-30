#!/usr/bin/env python3
"""Install/remove this user's Fieldstation insertion prompt on Linux/macOS.

This program never starts a VM, changes the VM disk, or changes Tailscale.
The app is copied to host storage before a login entry is registered.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid


APP_FILES = ("core.py", "fieldstation.py", "libvirt_backend.py", "portable_profile.py",
             "container_backend.py", "container_runner.py", "state_probe.py", "ui.html")
OWNER = "Digital Dropkick Fieldstation Host"


class SetupError(Exception):
    pass


def canonical_kit_id(value: str) -> str:
    try:
        result = str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise SetupError("The kit_id must be a UUID from the completed VM import.") from exc
    if result != value:
        raise SetupError("kit_id must use the canonical lowercase UUID spelling.")
    return result


def within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def desktop_argument(value: str) -> str:
    """Quote one Desktop Entry Exec argument, including its two escape passes."""
    if any(c in value for c in "\x00\r\n"):
        raise SetupError("A startup path contains a newline or NUL character.")
    value = value.replace("%", "%%")
    value = "".join("\\" + c if c in '\\"$`' else c for c in value)
    return '"' + value.replace("\\", "\\\\") + '"'


def paths_for(kit_id: str, system: str, home: Path | None = None) -> dict[str, Path | str]:
    kit_id = canonical_kit_id(kit_id)
    home = (home or Path.home()).resolve()
    if system == "Linux":
        # Defaults are deliberately stable even if launched from different shells.
        root = home / ".local" / "share" / "ddk-fieldstation" / kit_id
        log_dir = home / ".local" / "state" / "ddk-fieldstation" / kit_id
        startup = home / ".config" / "autostart" / ("ddk-fieldstation-" + kit_id + ".desktop")
        label = "ddk-fieldstation-" + kit_id
    elif system == "Darwin":
        root = home / "Library" / "Application Support" / "DDK Fieldstation" / kit_id
        log_dir = home / "Library" / "Logs" / "DDK Fieldstation" / kit_id
        label = "com.digitaldropkick.fieldstation." + kit_id
        startup = home / "Library" / "LaunchAgents" / (label + ".plist")
    else:
        raise SetupError("This installer supports Linux and macOS only.")
    return {"root": root, "app": root / "app", "config": root / "host.json",
            "stop": root / "host.stop", "manifest": root / "install.json",
            "startup": startup, "label": label, "log_dir": log_dir,
            "log": log_dir / "watcher.log", "runner": root / "run-watcher.sh"}


def write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    if path.is_symlink():
        raise SetupError("Refusing to replace a symbolic link: " + str(path))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".ddk-write-", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, indent=2) + "\n").encode("utf-8")


def read_drive_config(kit: Path, drive: Path) -> dict:
    kit, drive = kit.resolve(), drive.resolve()
    if kit != drive / "Fieldstation":
        raise SetupError("Place this kit in the Fieldstation folder directly on the external drive.")
    path = kit / "fieldstation.json"
    if not path.is_file() or not within(path, drive):
        raise SetupError("fieldstation.json is missing. Import the existing VM on Acer first; see README-Unix.md.")
    if path.stat().st_size > 65536:
        raise SetupError("fieldstation.json is unexpectedly large.")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise SetupError("Could not read fieldstation.json: " + str(exc)) from exc
    if config.get("schema_version") not in (1, 2):
        raise SetupError("Unsupported fieldstation.json schema.")
    canonical_kit_id(config.get("kit_id"))
    vm = config.get("vm")
    image = vm.get("image") if isinstance(vm, dict) else None
    if not isinstance(image, str) or not image or Path(image).is_absolute():
        raise SetupError("The configured guest image must be relative to the external drive.")
    image_path = drive / image
    if not within(image_path, drive) or not image_path.is_file():
        raise SetupError("The configured guest image is missing or outside the selected drive.")
    return config


def find_host_qemu(system: str, drive: Path, explicit: str | None = None) -> Path:
    candidates: list[str] = []
    if explicit:
        if not Path(explicit).expanduser().is_absolute():
            raise SetupError("--qemu must be an absolute path.")
        candidates.append(explicit)
    else:
        found = shutil.which("qemu-system-x86_64")
        if found:
            candidates.append(found)
        if system == "Darwin":
            candidates.extend(["/opt/homebrew/bin/qemu-system-x86_64", "/usr/local/bin/qemu-system-x86_64",
                               "/opt/local/bin/qemu-system-x86_64"])
    for candidate in candidates:
        # Keep the stable executable link (for example /opt/homebrew/bin/qemu-...)
        # so package-manager upgrades do not strand the helper in an old Cellar.
        path = Path(candidate).expanduser().absolute()
        if path.is_file() and os.access(path, os.X_OK) and not within(path, drive):
            return path
    raise SetupError("A host-installed qemu-system-x86_64 is needed for automatic prompts. "
                     "Install the prerequisites described in README-Unix.md, or use the manual launcher.")


def validate_existing_install(paths: dict, kit_id: str) -> None:
    root, marker = paths["root"], paths["manifest"]
    if root.is_symlink() or paths["app"].is_symlink():
        raise SetupError("Refusing to install over a symbolic link in the host application directory.")
    if root.exists() and any(root.iterdir()):
        try:
            record = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SetupError("The host directory already exists without this installer's ownership record: " + str(root)) from exc
        if record.get("owner") != OWNER or record.get("kit_id") != kit_id:
            raise SetupError("The host directory belongs to a different installation.")
    startup = paths["startup"]
    if startup.is_symlink():
        raise SetupError("Refusing to replace a symbolic link at the startup entry.")
    if startup.exists() and not startup_owned(startup, kit_id, paths["label"]):
        raise SetupError("The existing startup entry is not owned by this kit: " + str(startup))


def startup_owned(path: Path, kit_id: str, label: str) -> bool:
    try:
        if path.suffix == ".plist":
            return plistlib.loads(path.read_bytes()).get("Label") == label
        return ("X-DDK-KitId=" + kit_id + "\n") in path.read_text(encoding="utf-8")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def install(kit: Path, drive: Path, *, system: str | None = None, home: Path | None = None,
            python_exe: Path | None = None, qemu_path: str | None = None,
            start_now: bool = True, portable_binding: dict | None = None) -> dict:
    system = system or platform.system()
    kit, drive = kit.resolve(), drive.resolve()
    config = read_drive_config(kit, drive)
    is_native = config.get("vm", {}).get("backend") == "libvirt"
    is_portable = config.get("vm", {}).get("backend") == "portable-libvirt"
    kit_id = config["kit_id"]
    paths = paths_for(kit_id, system, home)
    validate_existing_install(paths, kit_id)
    if is_portable:
        if system != "Linux":
            raise SetupError("This portable TPM/Secure Boot profile currently needs a prepared Linux runtime.")
        if portable_binding is None and paths["config"].is_file():
            previous = json.loads(paths["config"].read_text())
            if previous.get("kit_id") == kit_id:
                portable_binding = previous.get("portable_binding")
        if not isinstance(portable_binding, dict):
            raise SetupError("Enroll this host first: use --portable-source on Acer or --container-host on Flux.")
        sys.path.insert(0, str(kit / "app"))
        from portable_profile import validate_config, check_binding
        try:
            validate_config(config, drive)
            check_binding(config, {"kit_id": kit_id, "portable_binding": portable_binding})
        except Exception as exc:
            raise SetupError("Portable host enrollment could not be verified: " + str(exc)) from exc
    if is_native:
        source = config["vm"].get("source_libvirt", {})
        if system != "Linux" or source.get("host") != platform.node():
            raise SetupError("This configuration uses the original Linux host's libvirt, TPM and UEFI state. "
                             "Prepare it on the original host first; it is not yet portable to this computer.")
        if source.get("connection") != "qemu:///session":
            raise SetupError("The native backend currently supports user-session libvirt only.")
        if source.get("uid") is not None and source["uid"] != os.getuid():
            raise SetupError("Run setup as the original VM's user; qemu:///session is user-specific.")
    python_exe = (python_exe or Path(sys.executable)).absolute()
    if within(python_exe, drive):
        raise SetupError("The Python interpreter is on the removable drive. Install Python on this host "
                         "before enabling a helper that must run while the drive is absent.")
    if not python_exe.is_file() or not os.access(python_exe, os.X_OK):
        raise SetupError("The host Python interpreter is not executable.")
    qemu = None if (is_native or is_portable) else find_host_qemu(system, drive, qemu_path)
    source_bytes = {}
    for name in APP_FILES:
        source = kit / "app" / name
        if not source.is_file() or not within(source, kit):
            raise SetupError("The application kit is incomplete: " + name)
        source_bytes[name] = source.read_bytes()
    validate_existing_install(paths, kit_id)
    updating = paths["manifest"].exists()
    if updating:
        write_atomic(paths["stop"], b"Updating login helper.\n")
        # The watch loop exits on this exact sentinel within three seconds.
        time.sleep(3.5)
    paths["root"].mkdir(mode=0o700, parents=True, exist_ok=True)
    paths["app"].mkdir(mode=0o700, parents=True, exist_ok=True)
    paths["log_dir"].mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, content in source_bytes.items():
        write_atomic(paths["app"] / name, content)
    write_atomic(paths["root"] / "uninstall.py", Path(__file__).read_bytes())
    host = {"schema_version": 1, "kit_id": kit_id, "kit_relpath": "Fieldstation",
            "known_drive": str(drive)}
    if qemu is not None:
        host["qemu_path"] = str(qemu)
    if is_portable:
        host["portable_binding"] = portable_binding
    write_atomic(paths["config"], json_bytes(host))
    arguments = [str(python_exe), str(paths["app"] / "fieldstation.py"),
                 "--watch", "--host-config", str(paths["config"])]
    if system == "Linux":
        runner = "#!/bin/sh\nexec " + " ".join(shlex.quote(x) for x in arguments)
        runner += " >> " + shlex.quote(str(paths["log"])) + " 2>&1\n"
        write_atomic(paths["runner"], runner.encode(), 0o700)
        entry = "\n".join([
            "[Desktop Entry]", "Type=Application", "Name=DDK Fieldstation drive prompt",
            "Comment=Ask to start the portable VM when its drive is mounted",
            "Exec=" + desktop_argument("/bin/sh") + " " + desktop_argument(str(paths["runner"])),
            "Terminal=false", "NoDisplay=true", "X-GNOME-Autostart-enabled=true",
            "X-DDK-KitId=" + kit_id, "",
        ])
        write_atomic(paths["startup"], entry.encode(), 0o644)
    else:
        plist = {"Label": paths["label"], "ProgramArguments": arguments,
                 "RunAtLoad": True, "KeepAlive": False,
                 "StandardOutPath": str(paths["log"]), "StandardErrorPath": str(paths["log"]),
                 "EnvironmentVariables": {"PYTHONUNBUFFERED": "1",
                    "PATH": "/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}}
        write_atomic(paths["startup"], plistlib.dumps(plist), 0o644)
    marker = {"owner": OWNER, "schema_version": 1, "kit_id": kit_id,
              "system": system, "python": str(python_exe), "startup": str(paths["startup"])}
    write_atomic(paths["manifest"], json_bytes(marker))
    paths["stop"].unlink(missing_ok=True)
    status = "Registered for your next desktop login."
    if start_now:
        if system == "Linux":
            if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                status = "No graphical desktop was detected; the prompt will run at your next desktop login."
            else:
                subprocess.Popen(["/bin/sh", str(paths["runner"])], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, close_fds=True)
                status = "Watcher started for this desktop session; future logins are registered."
        else:
            target = "gui/" + str(os.getuid())
            # Unload only our own label on updates; detached VM/UI processes are unaffected.
            if updating:
                subprocess.run(["launchctl", "bootout", target + "/" + paths["label"]],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            started = subprocess.run(["launchctl", "bootstrap", target, str(paths["startup"])],
                                     capture_output=True, text=True, check=False)
            if started.returncode == 0:
                status = "Login agent loaded for this desktop session."
            else:
                status = ("Login agent registered, but could not be started in this session. "
                          "Sign out and back in, or check the macOS login-item settings. "
                          + started.stderr.strip())
    return {"kit_id": kit_id, "host_config": str(paths["config"]),
            "startup_entry": str(paths["startup"]), "log": str(paths["log"]),
            "status": status, "uninstall": [str(python_exe), str(paths["root"] / "uninstall.py"),
                                            "--uninstall", "--kit-id", kit_id]}


def uninstall(kit_id: str, *, system: str | None = None, home: Path | None = None) -> dict:
    system = system or platform.system()
    kit_id = canonical_kit_id(kit_id)
    paths = paths_for(kit_id, system, home)
    if not paths["manifest"].is_file():
        raise SetupError("No installation for this kit was found for the current user.")
    record = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    if record.get("owner") != OWNER or record.get("kit_id") != kit_id:
        raise SetupError("The ownership record does not match; no files were removed.")
    startup = paths["startup"]
    if startup.is_symlink() or (startup.exists() and not startup_owned(startup, kit_id, paths["label"])):
        raise SetupError("The startup entry has changed ownership; no files were removed.")
    # The app notices this marker/config removal. It does not terminate its detached VM UI.
    write_atomic(paths["stop"], b"Insertion prompt disabled by user.\n")
    paths["config"].unlink(missing_ok=True)
    startup.unlink(missing_ok=True)
    return {"kit_id": kit_id, "status": "Automatic prompt disabled. The watcher exits within a few seconds.",
            "preserved": "The VM, external drive, app copies, and logs were left in place. "
                         "Any already-running VM continues until you shut it down normally."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path)
    parser.add_argument("--kit", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--qemu", help="Absolute path of an already installed host QEMU")
    parser.add_argument("--no-start", action="store_true", help="Register login prompt without starting it now")
    parser.add_argument("--uninstall", action="store_true", help="Disable only this kit's automatic prompt")
    parser.add_argument("--kit-id", help="Kit UUID for uninstall when the external drive is absent")
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 10):
            raise SetupError("Python 3.10 or newer is required.")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            raise SetupError("Run this helper installer as your normal desktop user, without sudo.")
        if args.uninstall:
            kit_id = args.kit_id
            if not kit_id:
                kit_id = read_drive_config(args.kit, args.drive or args.kit.parent)["kit_id"]
            result = uninstall(kit_id)
        else:
            result = install(args.kit, args.drive or args.kit.parent, qemu_path=args.qemu,
                             start_now=not args.no_start)
        print(json.dumps(result, indent=2))
        return 0
    except (SetupError, OSError, ValueError) as exc:
        print("Fieldstation setup: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
