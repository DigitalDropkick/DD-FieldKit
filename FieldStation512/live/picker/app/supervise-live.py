#!/usr/bin/python3
"""Self-healing supervisor for the FieldStation Live VM (host side, Acer).

One owner, no second qemu spawner: this only talks to the picker's own HTTP
API exactly as the browser UI does. It never forks qemu and never touches the
DriveLock.

Loop every 20 s:
  * launcher not answering /state  -> restart the launcher watcher unit (attempt)
  * running: true                  -> healthy after 2 min, clears the attempts
  * running: false, not shutdown_requested, not cleanup_pending -> POST start-live
  * shutdown_requested: true       -> the operator shut it down; leave it down
Anti-spin: at most 5 start attempts in any rolling 15 min, then one
GIVING UP line and no more attempts until a healthy run or a service restart.
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

KIT = "@KIT_ID@"
BASE = Path.home() / ".local/share/ddk-fieldstation" / KIT
SESSION = BASE / "session.json"
HOST_CONFIG = BASE / "host.json"
DRIVE = Path("/run/media/astro/Ventoy")
LAUNCHER_UNIT = "ddk-field-live-launcher.service"

POLL = float(os.environ.get("DDK_FIELD_LIVE_POLL", "20"))
START_BODY = {"ram_mib": 6144, "vcpus": 4, "mode": "desktop", "network": True}
MAX_ATTEMPTS = int(os.environ.get("DDK_FIELD_LIVE_MAX_ATTEMPTS", "5"))
WINDOW = 900
BACKOFF = tuple(float(x) for x in os.environ.get("DDK_FIELD_LIVE_BACKOFF", "20,60,300").split(","))
HEALTHY_RUN = 120
WAIT_FOR_DRIVE = 120


def log(msg):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def read_url():
    override = os.environ.get("DDK_FIELD_LIVE_URL")
    if override:
        return override if override.endswith("/") else override + "/"
    try:
        record = json.loads(SESSION.read_text())
    except (OSError, ValueError):
        return None
    url = str(record.get("url") or "")
    if not url:
        return None
    return url if url.endswith("/") else url + "/"


def http_state(url):
    host = url.split("/")[2]
    req = urllib.request.Request(url + "state", headers={"Host": host})
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.loads(response.read(65536))


def http_start_live(url):
    host = url.split("/")[2]
    req = urllib.request.Request(
        url + "start-live",
        data=json.dumps(START_BODY).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Origin": "http://" + host, "Host": host},
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read(65536))


def stray_watchers():
    """Watcher processes for this kit (including desktop-launched ones)."""
    pids = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        args = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
        if "--watch" in args and any(a.endswith("fieldstation.py") for a in args) \
                and str(HOST_CONFIG) in args:
            pids.append(int(entry.name))
    return pids


def restart_launcher():
    """Free the watcher lock (stray desktop watcher) and restart the unit."""
    for pid in stray_watchers():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and stray_watchers():
        time.sleep(0.5)
    for pid in stray_watchers():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    result = subprocess.run(["systemctl", "--user", "restart", LAUNCHER_UNIT],
                            capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        log("restart %s failed rc=%s %s" % (LAUNCHER_UNIT, result.returncode,
                                            (result.stderr or "").strip()[:200]))


def main():
    log("supervisor start kit=%s poll=%ss" % (KIT, POLL))
    deadline = time.monotonic() + WAIT_FOR_DRIVE
    while time.monotonic() < deadline and not DRIVE.is_dir():
        log("waiting for %s" % DRIVE)
        time.sleep(5)
    if not DRIVE.is_dir():
        log("%s still missing after %ss; continuing without it" % (DRIVE, WAIT_FOR_DRIVE))

    attempts = []
    next_try = 0.0
    gave_up = False
    run_since = None

    while True:
        now = time.monotonic()
        url = read_url()
        state = None
        error = "no session.json url" if not url else ""
        if url:
            try:
                state = http_state(url)
            except Exception as exc:  # noqa: BLE001 - any failure means "not answering"
                error = "%s: %s" % (type(exc).__name__, exc)

        def count_attempt(kind):
            nonlocal next_try, gave_up
            attempts.append(time.monotonic())
            attempts[:] = [t for t in attempts if time.monotonic() - t <= WINDOW]
            if len(attempts) >= MAX_ATTEMPTS:
                gave_up = True
                log("GIVING UP: %d %s attempts in %ds, last error: %s"
                    % (len(attempts), kind, WINDOW, error or "none"))
            else:
                delay = BACKOFF[min(len(attempts) - 1, len(BACKOFF) - 1)]
                next_try = time.monotonic() + delay
                log("%s attempt %d/%d; next try in %ds"
                    % (kind, len(attempts), MAX_ATTEMPTS, delay))

        if state is None:
            run_since = None
            if gave_up:
                log("launcher down (%s); GIVING UP already logged" % error)
            elif now >= next_try:
                log("launcher not answering (%s); restarting %s" % (error, LAUNCHER_UNIT))
                restart_launcher()
                count_attempt("launcher")
            else:
                log("launcher down (%s); backoff %ds" % (error, int(next_try - now)))
        else:
            running = bool(state.get("running"))
            shutdown_requested = bool(state.get("shutdown_requested"))
            cleanup_pending = bool(state.get("cleanup_pending"))
            if running:
                if run_since is None:
                    run_since = now
                if now - run_since >= HEALTHY_RUN and attempts:
                    log("run healthy %ds; clearing %d attempt(s)" % (int(now - run_since), len(attempts)))
                    attempts.clear()
                    gave_up = False
                    next_try = 0.0
                log("running=true ok")
            else:
                run_since = None
                if shutdown_requested:
                    log("running=false shutdown_requested=true; operator shutdown, leaving it down")
                elif cleanup_pending:
                    log("running=false cleanup_pending=true; waiting for cleanup")
                elif gave_up:
                    log("running=false; GIVING UP already logged")
                elif now >= next_try:
                    try:
                        result = http_start_live(url)
                        log("start-live ok: %s" % json.dumps(result))
                    except Exception as exc:  # noqa: BLE001
                        error = "%s: %s" % (type(exc).__name__, exc)
                        log("start-live failed: %s" % error)
                    count_attempt("start-live")
                else:
                    log("running=false last_exit=%s last_error=%r; backoff %ds"
                        % (state.get("last_exit"), state.get("last_error"), int(next_try - now)))
        time.sleep(POLL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
