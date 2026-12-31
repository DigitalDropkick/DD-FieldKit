#!/usr/bin/env python3
"""Local browser resource picker and mount watcher. See README before setup."""
from __future__ import annotations

import argparse
import ctypes
import http.server
import hashlib
import json
import os
import platform
import re
import secrets
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# The Windows embeddable interpreter deliberately isolates sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import FieldstationError, VMManager, load_config, local_data_dir, read_json, write_json


def make_manager(drive, host_config=None):
    """Use the imported execution backend without weakening the QEMU checks."""
    try:
        config = load_config(Path(drive))
    except (OSError, ValueError, FieldstationError, TypeError, KeyError):
        return VMManager(drive, host_config)
    if config["vm"].get("backend") == "libvirt":
        from libvirt_backend import LibvirtVMManager
        return LibvirtVMManager(drive, host_config)
    if config["vm"].get("backend") == "portable-libvirt":
        runtime = (host_config or {}).get("portable_binding", {}).get("runtime")
        if runtime == "docker":
            from container_backend import ContainerVMManager
            return ContainerVMManager(drive, host_config)
        if config.get('kit_id')=='@KIT_ID@' and runtime=='native':
            from dual import Dual
            return Dual(drive, host_config)
        from libvirt_backend import LibvirtVMManager
        return LibvirtVMManager(drive, host_config)
    return VMManager(drive, host_config)


def installed_host_for_drive(drive):
    """Manual portable launch uses the same local enrollment as the watcher."""
    config = load_config(Path(drive))
    if config["vm"].get("backend") != "portable-libvirt":
        return {}
    if platform.system() != "Linux":
        raise FieldstationError("This profile currently requires its prepared Linux runtime.")
    path = Path.home() / ".local/share/ddk-fieldstation" / config["kit_id"] / "host.json"
    if path.is_symlink() or not path.is_file():
        raise FieldstationError("This host has not been enrolled. Run the matching source/container setup first.")
    host = read_json(path)
    if not isinstance(host, dict) or host.get("kit_id") != config["kit_id"]:
        raise FieldstationError("The installed host enrollment does not match this drive.")
    return host


def portable_local_command(drive, args):
    """Hand a manual USB invocation to the same enrolled local app as autostart.

    The Docker backend intentionally refuses supervisor code from the USB.
    Loading host.json alone is insufficient: the executing application must
    also be the installed copy. Return None when it already is that copy.
    """
    config = load_config(Path(drive))
    if config["vm"].get("backend") != "portable-libvirt":
        return None
    if platform.system() != "Linux":
        raise FieldstationError("This profile currently requires its prepared Linux runtime.")
    drive = Path(drive).resolve(strict=True)
    home = Path.home().resolve(strict=True)
    root = home / ".local/share/ddk-fieldstation" / config["kit_id"]
    app = root / "app/fieldstation.py"
    host_path, manifest_path = root / "host.json", root / "install.json"

    def checked(path, *, directory=False):
        if path.is_symlink():
            raise FieldstationError("The enrolled local application contains a symbolic link; run host setup again.")
        try:
            resolved = path.resolve(strict=True)
            info = path.stat()
        except OSError as exc:
            raise FieldstationError("The enrolled local application is incomplete; run host setup again.") from exc
        if resolved.is_relative_to(drive) or not resolved.is_relative_to(home):
            raise FieldstationError("The enrolled application must remain in this user's local home, outside the USB drive.")
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise FieldstationError("The enrolled local application's ownership or write permissions changed.")
        if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
            raise FieldstationError("The enrolled application path has an unexpected file type.")
        return resolved

    # Check the complete home-to-app directory chain, not only the final file.
    directory = home
    checked(directory, directory=True)
    for part in root.relative_to(home).parts:
        directory = directory / part
        checked(directory, directory=True)
    checked(root / "app", directory=True)
    app = checked(app)
    host_path = checked(host_path)
    checked(manifest_path)
    if args.host_config is not None and args.host_config.absolute() != host_path:
        raise FieldstationError("Use this kit's enrolled local host configuration for portable launch.")
    manifest, host = read_json(manifest_path), read_json(host_path)
    if (not isinstance(manifest, dict) or manifest.get("owner") != "Digital Dropkick Fieldstation Host"
            or manifest.get("schema_version") != 1 or manifest.get("system") != "Linux"
            or manifest.get("kit_id") != config["kit_id"]):
        raise FieldstationError("The local application's installer record does not match this kit.")
    from portable_profile import check_binding
    check_binding(config, host)
    value = manifest.get("python")
    if not isinstance(value, str) or not value or "\x00" in value or not Path(value).is_absolute():
        raise FieldstationError("The enrolled Python interpreter path is invalid; run host setup again.")
    python = Path(value)
    try:
        resolved_python = python.resolve(strict=True)
        info = resolved_python.stat()
    except OSError as exc:
        raise FieldstationError("The enrolled host Python interpreter is missing; run host setup again.") from exc
    if (resolved_python.is_relative_to(drive) or not stat.S_ISREG(info.st_mode)
            or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022
            or not os.access(python, os.X_OK)):
        raise FieldstationError("The enrolled Python must be a trusted host executable outside the USB drive.")
    if Path(__file__).resolve() == app:
        return None
    command = [str(python), str(app), "--drive", str(drive), "--host-config", str(host_path),
               "--ram", str(args.ram), "--cpus", str(args.cpus), "--mode", args.mode]
    for attribute, flag in (("check", "--check"), ("dry_run", "--dry-run"),
                            ("allow_emulation", "--allow-emulation"), ("no_browser", "--no-browser")):
        if getattr(args, attribute):
            command.append(flag)
    return command


LIBRARY = {
    "OPEN-TOOLS.html": "08120af1df21b3cdf9f266d3def0f52c81dada661c8f6ded890394171ed7d684",
    "REPAIR-DESK.html": "0a22b7df8b7465906e7760225c9ef4a798bd228eef7dc22bd8b005f21e5ac50b",
    "INCIDENT.html": "471b0f6638e823c15c283ccc542150df79b5abe869ab553bd5ccbb4cdd4493a1",
    "FIELD-ATLAS.html": "baa392a592af93cb8a69a2282e1e4542cc46ecc503d3fbcfdb6f33045516eb5c",
    "RADIO.html": "9707ffb3a37d32a0c719cac2ae5bbe2ee7638573d32d2d56784af2d44a6cf19b",
    "SCOPE.html": "d867083adb1f9e6a07aa8ce5696a07e4ea6e45925b14b96da90d4eb45c46be21",
    "NIGHT-SHIFT.html": "3bfb9a50073ecab4bbd7bcdb425b06e13dc731be31a7cfac65e4ea35845d16d1",
    "ARCADE.html": "d0b85d32b7636ccd17128b8c3c3e47c14dfb7d9d18b30abcb1140ac05cd73c05"
}  # Generated from the offline page bundle by tools/celestial.py.


def open_station(drive, page):
    # No arbitrary paths, URI handlers, server-side file access or client-supplied URLs.
    if not isinstance(page, str) or page not in LIBRARY:
        raise FieldstationError("Unknown library page.")
    root = Path(drive).resolve(strict=True)
    file = root / page
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 12 * 1024**2:
        raise FieldstationError("Check the local library.")
    if hashlib.sha256(file.read_bytes()).hexdigest() != LIBRARY[page]:
        raise FieldstationError("Library page differs from the installed build.")
    if not webbrowser.open(file.as_uri(), new=2):
        raise FieldstationError("Open this page directly on the TUF.")


class LauncherServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, manager):
        self.manager = manager
        self.remote_guard = threading.Lock()
        self.remote_closed = threading.Event()
        self.remote_thread = None
        self.token = secrets.token_urlsafe(32)
        self.nonce = secrets.token_urlsafe(24)
        self.last_activity = time.monotonic()
        self.html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8").replace("__NONCE__", self.nonce)
        super().__init__(("127.0.0.1", 0), LauncherHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.prefix = "/" + self.token + "/"
        self.url = self.origin + self.prefix


class LauncherHandler(http.server.BaseHTTPRequestHandler):
    server_version = "DDKFieldstation"

    def log_message(self, format, *args):
        pass  # Avoid logging the private session URL on every request.

    def allowed(self, *, post=False):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return False
        if not self.path.startswith(self.server.prefix):
            return False
        if post and self.headers.get("Origin") != self.server.origin:
            return False
        return True

    def reply(self, code, value, html=False):
        content = value.encode("utf-8") if html else json.dumps(value).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8" if html else "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", f"default-src 'none'; script-src 'nonce-{self.server.nonce}'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if not self.allowed():
            self.reply(403, {"error": "This launcher is private to its local browser session."})
            return
        self.server.last_activity = time.monotonic()
        endpoint = self.path[len(self.server.prefix):]
        if endpoint == "":
            self.reply(200, self.server.html, html=True)
        elif endpoint == "state":
            self.reply(200, self.server.manager.readiness())
        else:
            self.reply(404, {"error": "Unknown action."})

    def do_POST(self):
        if not self.allowed(post=True):
            self.reply(403, {"error": "Invalid local session or request origin."})
            return
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.reply(415, {"error": "JSON required."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 16384:
                raise ValueError("Invalid request size.")
            self.connection.settimeout(5)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("A request object is required.")
            self.server.last_activity = time.monotonic()
            action = self.path[len(self.server.prefix):]
            manager = self.server.manager
            if action == "wifi" and hasattr(manager, "start_live") and not body:
                from dual import launch_remote
                result = launch_remote(self.server)
            elif action == "library":
                if not isinstance(body, dict) or set(body) != {"page"}:
                    raise FieldstationError("Choose a library page.")
                open_station(manager.drive, body["page"])
                result = {"opened": True}
            elif action == "start":
                result = manager.start(body.get("ram_mib"), body.get("vcpus"), body.get("mode"),
                                       allow_emulation=body.get("allow_emulation") is True,
                                       remember=body.get("remember") is True,
                                       **({"edge": True} if body.get("edge") is True and hasattr(manager, "start_live") else {}))
            elif action == "start-live" and hasattr(manager, "start_live"):
                result = manager.start_live(body.get("ram_mib"), body.get("vcpus"), network=body.get("network") is True,
                                            edge=body.get("edge") is True)
            elif action == "shutdown":
                result = manager.shutdown()
            elif action == "close":
                if manager.process is not None and manager.process.poll() is None:
                    raise FieldstationError("Shut down the VM before closing its launcher session. You can leave this tab in the background.")
                if not manager.finished.wait(3):
                    raise FieldstationError("VM shutdown cleanup is still finishing. Wait a moment, then close the launcher.")
                result = {"closed": True}
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.reply(404, {"error": "Unknown action."})
                return
            self.reply(200, result)
        except (FieldstationError, OSError, ValueError, TypeError, KeyError, socket.timeout) as exc:
            self.reply(400, {"error": str(exc)})


def find_existing_session(kit_id, drive):
    path = local_data_dir() / kit_id / "session.json"
    try:
        record = read_json(path)
        url = record.get("url", "")
        if record.get("drive") != str(drive) or not re.fullmatch(r"http://127\.0\.0\.1:\d+/[A-Za-z0-9_-]{30,}/", url):
            return None
        with urllib.request.urlopen(url + "state", timeout=2) as response:
            data = json.loads(response.read(65536))
        if data.get("kit_id") == kit_id:
            return url
    except (OSError, ValueError):
        pass
    return None


def open_picker(url):
    """Request a window even when the browser already has a minimized tab."""
    for delay in (0, 1, 3):
        if delay:
            time.sleep(delay)
        try:
            if webbrowser.open(url, new=1):
                return True
        except (OSError, webbrowser.Error):
            pass  # Never log the private URL or a browser command containing it.
    print("Could not open the picker window. Check the desktop browser and run START-Linux.sh.",
          file=sys.stderr, flush=True)
    return False


def serve(drive, host_config=None, no_browser=False):
    manager = make_manager(drive, host_config)
    try:
        kit_id = load_config(manager.drive)["kit_id"]
    except (OSError, ValueError, FieldstationError):
        kit_id = "unconfigured"
    if kit_id != "unconfigured":
        existing = find_existing_session(kit_id, manager.drive)
        if existing:
            if no_browser or open_picker(existing):
                print("Reusing the existing FieldStation picker.", flush=True)
            return
    server = LauncherServer(manager)
    record_path = local_data_dir() / kit_id / "session.json"
    write_json(record_path, {"url": server.url, "drive": str(manager.drive), "pid": os.getpid()})
    try:
        record_path.chmod(0o600)
    except OSError:
        pass
    print("Local FieldStation picker ready.", flush=True)
    if not no_browser:
        # A slow desktop during login must not block /state or VM supervision.
        threading.Thread(target=open_picker, args=(server.url,), daemon=True).start()

    def idle_close():
        while True:
            time.sleep(5)
            running = manager.process is not None and manager.process.poll() is None
            if not running and manager.finished.is_set() and time.monotonic() - server.last_activity > 600:
                server.shutdown()
                break
    threading.Thread(target=idle_close, daemon=True).start()
    try:
        # Ctrl-C must not accidentally abandon a running VM or drop its lock.
        while True:
            try:
                server.serve_forever(poll_interval=0.5)
                break
            except KeyboardInterrupt:
                if (manager.process is None or manager.process.poll() is not None) and manager.finished.wait(3):
                    break
                print("VM is still running. Shut it down in the guest or launcher before disconnecting the drive.", flush=True)
    finally:
        server.remote_closed.set()
        with server.remote_guard:
            if server.remote_thread:
                server.remote_thread.join(timeout=6)
        server.server_close()
        try:
            if read_json(record_path).get("url") == server.url:
                record_path.unlink()
        except (OSError, ValueError):
            pass


def mounted_roots(known_drive=None):
    roots = []
    if known_drive:
        roots.append(Path(known_drive))
    system = platform.system()
    if system == "Windows":
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                root = Path(chr(65 + i) + ":/")
                # Skip remote/network and CD-ROM volumes.
                if ctypes.windll.kernel32.GetDriveTypeW(str(root)) in (2, 3):
                    roots.append(root)
    elif system == "Darwin":
        if Path("/Volumes").is_dir():
            roots.extend(Path("/Volumes").iterdir())
    else:
        try:
            for line in Path("/proc/self/mountinfo").read_text().splitlines():
                before, after = line.split(" - ", 1)
                details = before.split()
                fs = after.split()[0]
                if fs in ("exfat", "ntfs", "ntfs3", "fuseblk", "vfat", "ext4", "btrfs", "xfs"):
                    raw = details[4]
                    path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw)
                    roots.append(Path(path))
        except OSError:
            pass
    unique = []
    seen = set()
    for root in roots:
        try:
            if root.is_dir():
                resolved = root.resolve()
                identity = (resolved.stat().st_dev, resolved.stat().st_ino)
                if identity not in seen:
                    seen.add(identity)
                    unique.append(resolved)
        except OSError:
            pass
    return unique


class WatcherLock:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = path.open("a+b")
        if path.stat().st_size == 0:
            self.stream.write(b"0")
            self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise FieldstationError("The host watcher is already running.")

    def close(self):
        self.stream.close()


def watch(config_path):
    if sys.platform.startswith("linux") and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise FieldstationError("Start the drive watcher in a graphical desktop session.")
    config_path = Path(config_path).resolve()
    host = read_json(config_path)
    if host.get("schema_version") != 1 or not host.get("kit_id"):
        raise FieldstationError("Invalid installed host configuration.")
    if host.get("kit_relpath", "Fieldstation") != "Fieldstation":
        raise FieldstationError("This release requires the kit folder to be named Fieldstation.")
    try:
        lock = WatcherLock(config_path.with_suffix(".watcher-lock"))
    except FieldstationError:
        return
    seen = set()
    try:
        while config_path.exists() and not config_path.with_suffix(".stop").exists():
            current = set()
            for root in mounted_roots(host.get("known_drive")):
                try:
                    path = root / "Fieldstation/fieldstation.json"
                    data = read_json(path)
                    if data.get("kit_id") != host["kit_id"]:
                        continue
                    if host["kit_id"] in current:
                        continue
                    current.add(host["kit_id"])
                    if host["kit_id"] in seen:
                        continue
                    app = str(Path(__file__).resolve())
                    arguments = [sys.executable, app, "--drive", str(root), "--host-config", str(config_path)]
                    if sys.platform.startswith("linux") and os.getenv("DDK_PICKER_SCOPE") == "1":
                        # Stopping the desktop watcher must not kill a picker, its guest or Chrome.
                        arguments = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", *arguments]
                    log_dir = config_path.parent / "logs"
                    log_dir.mkdir(parents=True, exist_ok=True)
                    with (log_dir / "launcher.log").open("a", encoding="utf-8") as log:
                        options = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": log}
                        if os.name == "nt":
                            options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                        else:
                            options["start_new_session"] = True
                        subprocess.Popen(arguments, **options)
                except (OSError, ValueError, AttributeError, FieldstationError):
                    continue
            seen = current
            time.sleep(3)
    finally:
        lock.close()


def main():
    parser = argparse.ArgumentParser(description="DDK portable fieldstation launcher")
    parser.add_argument("--drive", type=Path)
    parser.add_argument("--host-config", type=Path)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--ram", type=int, default=4096)
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--mode", choices=("desktop", "background"), default="desktop")
    parser.add_argument("--allow-emulation", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if hasattr(os, "geteuid") and os.geteuid() == 0 and not (args.check or args.dry_run):
        parser.error("Run the launcher as your signed-in desktop user, without sudo.")
    try:
        if args.watch:
            if not args.host_config:
                parser.error("--watch needs --host-config")
            watch(args.host_config)
            return 0
        drive = args.drive or Path(__file__).resolve().parents[2]
        host = read_json(args.host_config) if args.host_config else installed_host_for_drive(drive)
        local_command = portable_local_command(drive, args)
        if local_command is not None:
            os.execv(local_command[0], local_command)
            return 0  # execv replaces this process; useful for mocked callers.
        manager = make_manager(drive, host)
        if args.check:
            result = manager.readiness()
            print(json.dumps(result, indent=2))
            return 0 if result["ready"] else 2
        if args.dry_run:
            _, command = manager.plan(args.ram, args.cpus, args.mode, args.allow_emulation)
            print(json.dumps({"dry_run": True, "command_argv": command}, indent=2))
            return 0
        serve(drive, host, args.no_browser)
        return 0
    except (FieldstationError, OSError, ValueError, KeyError) as exc:
        print("Fieldstation: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
