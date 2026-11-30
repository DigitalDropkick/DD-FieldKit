#!/usr/bin/env python3
"""Install only this user's trusted, local Fieldstation insertion prompt.

No VM disk is copied or started by this installer. QEMU, Python and Windows
Hypervisor Platform are not downloaded or installed. A deliberately supplied
portable runtime can be copied into the local helper directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid


class SetupError(Exception):
    pass


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SetupError(f"Could not read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise SetupError(f"Expected a JSON object in {path}")
    return value


def kit_identity(kit: Path) -> str:
    config = read_json(kit / "fieldstation.json")
    if config.get("schema_version") != 1:
        raise SetupError("Unsupported fieldstation.json schema_version")
    try:
        identifier = str(uuid.UUID(config["kit_id"]))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SetupError("fieldstation.json must contain a valid UUID kit_id") from exc
    if identifier != config["kit_id"]:
        raise SetupError("kit_id must use the canonical lowercase UUID form")
    return identifier


def inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def powershell_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def startup_shortcut_script(shortcut: Path, pythonw: Path,
                            app: Path, host_config: Path) -> str:
    arguments = subprocess.list2cmdline([
        str(app), "--watch", "--host-config", str(host_config)
    ])
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        "$link = $shell.CreateShortcut(" + powershell_literal(str(shortcut)) + ")",
        "$link.TargetPath = " + powershell_literal(str(pythonw)),
        "$link.Arguments = " + powershell_literal(arguments),
        "$link.WorkingDirectory = " + powershell_literal(str(app.parent.parent)),
        "$link.Description = 'Digital Dropkick Fieldstation insertion prompt'",
        "$link.WindowStyle = 7",
        "$link.Save()",
    ])


def run_powershell(script: str) -> None:
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    executable = system_root / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not executable.is_file():
        raise SetupError("Built-in Windows PowerShell could not be found")
    try:
        completed = subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-Command", "-"],
            input=script, text=True, capture_output=True, timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError(f"Could not create the login shortcut: {exc}") from exc
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise SetupError(f"Windows refused the login shortcut: {detail}")


def atomic_json(path: Path, value: dict) -> None:
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temp_path.replace(path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def portable_python_directory(interpreter: Path, drive: Path) -> Path | None:
    if not inside(interpreter, drive):
        return None
    directory = interpreter.parent
    if not list(directory.glob("python*._pth")) or not list(directory.glob("python3*.zip")):
        raise SetupError(
            "Python is on this external drive but is not a recognized embeddable "
            "runtime. Use the official Windows embeddable package or a host-installed Python."
        )
    if not (directory / "pythonw.exe").is_file():
        raise SetupError("The supplied Python runtime is missing pythonw.exe")
    return directory


def find_qemu(explicit: str | None, kit: Path, drive: Path) -> tuple[Path, bool]:
    bundled_dir = kit / "runtime/windows-x86_64/qemu"
    bundled_executable = bundled_dir / "qemu-system-x86_64.exe"
    candidates: list[Path] = []
    if explicit:
        candidates = [Path(explicit).expanduser()]
    else:
        on_path = shutil.which("qemu-system-x86_64.exe")
        if on_path:
            candidates.append(Path(on_path))
        for variable in ("ProgramFiles", "ProgramW6432"):
            value = os.environ.get(variable)
            if value:
                candidates.append(Path(value) / "qemu/qemu-system-x86_64.exe")
        candidates.append(bundled_executable)
    for candidate in candidates:
        if not candidate.is_file():
            continue
        candidate = candidate.resolve()
        if inside(candidate, drive):
            if candidate != bundled_executable.resolve():
                raise SetupError(
                    "QEMU is on the external drive outside its expected runtime folder. "
                    "Place its complete distribution in Fieldstation/runtime/windows-x86_64/qemu."
                )
            return candidate, True
        return candidate, False
    raise SetupError(
        "QEMU was not found. Install a Windows x64 build, pass --qemu with its full "
        "path, or supply the complete portable QEMU directory. See README-Windows.md."
    )


def copy_tree(source: Path, target: Path) -> None:
    # Setup is an explicit trust decision; the installed watcher will use this
    # local snapshot, not new application files encountered on future inserts.
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def uninstall(install_dir: Path, shortcut: Path, identifier: str) -> None:
    manifest_path = install_dir / "installation.json"
    if not manifest_path.is_file():
        raise SetupError("No matching Fieldstation installation record was found")
    manifest = read_json(manifest_path)
    if manifest.get("kit_id") != identifier or manifest.get("schema_version") != 1:
        raise SetupError("Installation record does not match this kit")
    if Path(manifest.get("startup_shortcut", "")) != shortcut:
        raise SetupError("Startup path does not match this kit's installation record")
    if shortcut.exists():
        if sha256(shortcut) != manifest.get("startup_sha256"):
            raise SetupError(
                "The Startup shortcut was changed after installation. It was left intact; "
                "review and remove that exact entry manually in shell:startup."
            )
        shortcut.unlink()
    # The watch loop honors this marker and exits without stopping any VM.
    (install_dir / "host.stop").write_text("Insertion prompt disabled.\n", encoding="utf-8")
    print("This kit's login shortcut was removed; its watcher will exit on its next poll.")
    print("Any running VM and launcher are left running. Shut the guest down before unplugging.")
    print(f"Local application files were retained at {install_dir}")
    print("After closing all Fieldstation windows, you may remove that exact folder manually.")


def install(args: argparse.Namespace, kit: Path, drive: Path,
            identifier: str, install_dir: Path, shortcut: Path) -> None:
    config = read_json(kit / "fieldstation.json")
    vm = config.get("vm", {})
    if not isinstance(vm, dict):
        raise SetupError("fieldstation.json must contain a VM configuration object")
    backend = vm.get("backend", "qemu")
    if backend == "libvirt":
        source = vm.get("source_libvirt", {})
        original_host = source.get("host") if isinstance(source, dict) else None
        destination = repr(original_host) if isinstance(original_host, str) and original_host else "the original Linux host"
        raise SetupError(
            f"This profile must start on {destination} using START-Linux.sh and its "
            "existing qemu:///session libvirt domain. Its TPM and Secure Boot state "
            "is managed there; native Windows QEMU cannot run this profile unchanged. "
            "No Windows insertion helper was installed. See README-Windows.md."
        )
    if backend != "qemu":
        raise SetupError("This VM backend is not supported by Windows host setup")
    if not (kit / "app/fieldstation.py").is_file() or not (kit / "app/core.py").is_file():
        raise SetupError("The kit's app directory is incomplete")
    if install_dir.exists() or shortcut.exists():
        raise SetupError(
            "A local copy or Startup entry already exists. Disable it with --uninstall, "
            "close its launcher/VM, remove only the retained kit folder, then install again."
        )
    interpreter = Path(sys.executable).resolve()
    python_source = portable_python_directory(interpreter, drive)
    original_pythonw = interpreter.with_name("pythonw.exe")
    if python_source is None and not original_pythonw.is_file():
        raise SetupError("This Python installation is missing pythonw.exe; use standard CPython")
    qemu, copy_qemu = find_qemu(args.qemu, kit, drive)
    try:
        result = subprocess.run([str(qemu), "--version"], capture_output=True,
                                text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError(f"QEMU could not run: {exc}") from exc
    if result.returncode or "QEMU" not in result.stdout:
        raise SetupError("The selected QEMU executable did not pass its version check")

    install_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".fieldstation-setup-", dir=install_dir.parent))
    committed = False
    shortcut_created = False
    try:
        copy_tree(kit / "app", temporary / "app")
        if python_source is not None:
            copy_tree(python_source, temporary / "python")
            final_pythonw = install_dir / "python/pythonw.exe"
        else:
            final_pythonw = original_pythonw
        if copy_qemu:
            copy_tree(qemu.parent, temporary / "qemu")
            final_qemu = install_dir / "qemu/qemu-system-x86_64.exe"
        else:
            final_qemu = qemu
        host_config = {
            "schema_version": 1,
            "kit_id": identifier,
            "kit_relpath": "Fieldstation",
            "known_drive": str(drive),
            "qemu_path": str(final_qemu),
        }
        atomic_json(temporary / "host.json", host_config)
        temporary.rename(install_dir)
        committed = True
        shortcut.parent.mkdir(parents=True, exist_ok=True)
        staged_shortcut = install_dir / ".startup-pending.lnk"
        run_powershell(startup_shortcut_script(
            staged_shortcut, final_pythonw, install_dir / "app/fieldstation.py",
            install_dir / "host.json",
        ))
        if not staged_shortcut.is_file():
            raise SetupError("Windows did not create the expected Startup shortcut")
        atomic_json(install_dir / "installation.json", {
            "schema_version": 1,
            "kit_id": identifier,
            "startup_shortcut": str(shortcut),
            "startup_sha256": sha256(staged_shortcut),
            "pythonw": str(final_pythonw),
            "qemu_path": str(final_qemu),
            "copied_python": python_source is not None,
            "copied_qemu": copy_qemu,
        })
        if shortcut.exists():
            raise SetupError("A Startup entry appeared during setup; it was left intact")
        # On Windows rename refuses to replace an existing destination. Publish
        # the login entry only after its local application and manifest exist.
        staged_shortcut.rename(shortcut)
        shortcut_created = True
    except Exception:
        # Only this newly created kit copy and its just-created shortcut may be
        # rolled back. A pre-existing entry was rejected above.
        if shortcut_created and shortcut.exists():
            shortcut.unlink()
        if committed:
            shutil.rmtree(install_dir)
        elif temporary.exists():
            shutil.rmtree(temporary)
        raise

    print(f"Installed this user's insertion prompt at {install_dir}")
    print(f"Startup shortcut: {shortcut}")
    print(f"Trusted QEMU: {final_qemu}")
    print("The matching drive opens a resource picker. The VM starts only after you click Start.")
    if not args.no_start:
        try:
            subprocess.Popen([
                str(final_pythonw), str(install_dir / "app/fieldstation.py"),
                "--watch", "--host-config", str(install_dir / "host.json"),
            ], cwd=install_dir, close_fds=True,
               creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
            print("The watcher was started for this login session.")
        except OSError as exc:
            print(f"Setup succeeded, but the watcher could not start now: {exc}")
            print("Sign out and sign back in, or open the installed Startup shortcut.")
    else:
        print("The watcher will start next time you sign in.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive", type=Path, required=True, help="External drive root")
    parser.add_argument("--qemu", help="Full trusted qemu-system-x86_64.exe path")
    parser.add_argument("--no-start", action="store_true", help="Install without starting watcher now")
    parser.add_argument("--uninstall", action="store_true", help="Disable only this kit's installed prompt")
    args = parser.parse_args(argv)
    try:
        if sys.platform != "win32":
            raise SetupError("Run this installer on the Windows computer you want to prepare")
        if sys.version_info < (3, 10):
            raise SetupError("Python 3.10 or newer is required")
        drive = args.drive.resolve(strict=True)
        kit = drive / "Fieldstation"
        identifier = kit_identity(kit)
        local_app_data = os.environ.get("LOCALAPPDATA")
        app_data = os.environ.get("APPDATA")
        if not local_app_data or not app_data:
            raise SetupError("A signed-in Windows user profile with LOCALAPPDATA and APPDATA is required")
        install_dir = Path(local_app_data) / "DigitalDropkick/Fieldstation" / identifier
        shortcut = (Path(app_data) / "Microsoft/Windows/Start Menu/Programs/Startup" /
                    f"DDK-Fieldstation-{identifier}.lnk")
        if args.uninstall:
            uninstall(install_dir, shortcut, identifier)
        else:
            install(args, kit, drive, identifier, install_dir, shortcut)
        return 0
    except (SetupError, OSError) as exc:
        print(f"Fieldstation setup: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
