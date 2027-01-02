#!/usr/bin/env python3
"""Background capture, projection and health monitoring for the desktop tracker."""

import argparse
import json
import os
import subprocess
import sys
import time


_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "ingest")):
    ROOT = _here                                  # deployed: everything is beside us
    _modules = _here
else:
    ROOT = os.path.dirname(_here)                 # the checkout
    _modules = os.path.join(ROOT, "scripts")
sys.path.insert(0, _modules)

import healthcheck                                              # noqa: E402
import modinstall                                               # noqa: E402

DATA = os.path.expanduser("~/.ptcgl-tracker")
EVENTS = os.path.join(DATA, "events.jsonl")

# How many times to try repairing before giving up and showing the alert instead. A repair
# that fails twice is failing for a reason retrying will not change - usually a game folder
# this process cannot write to - and grinding at it every two minutes helps nobody.
MAX_REPAIR_ATTEMPTS = 2

# How often to re-check that the tracker is still installed in the game.
HEALTH_EVERY = 120.0

def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(script, *args):
    """Run one of our own tools, returning (ok, combined output)."""
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, script), *args],
        capture_output=True, text=True, errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def open_log(path):
    """Send stdout and stderr to `path`, and keep going if that is impossible.

    Line buffered because the log is read while the watcher is running, and a failure to
    open it must not stop the watcher: recording matches matters more than logging that it
    did.
    """
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        handle = open(path, "a", encoding="utf-8", buffering=1, errors="replace")
    except OSError:
        return
    sys.stdout = handle
    sys.stderr = handle


def new_events(path, offset):
    """Read events appended since `offset`. Returns (events, new_offset)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return [], offset

    if size < offset:          # log was replaced or trimmed; start over
        offset = 0
    if size == offset:
        return [], offset

    events = []
    with open(path, "rb") as fh:
        fh.seek(offset)
        for line in fh:
            if not line.endswith(b"\n"):
                break
            offset = fh.tell()
            try:
                event = json.loads(line)
                if isinstance(event, dict):
                    events.append(event)
            except (ValueError, UnicodeError):
                continue
    return events, offset


def check_install(failures):
    status = healthcheck.check()
    if status["ok"]:
        return ("Game connection confirmed" if status["hooks_confirmed"] else
                "Waiting for the next game launch"), False, 0
    if status["hooks_confirmed"] is False:
        return "Game compatibility changed. Check for tracker updates.", True, failures
    if "Could not verify the game's signature." in status["problems"]:
        return "Cannot verify the game signature. Check the installation.", True, failures
    if healthcheck.repairable(status) and failures < MAX_REPAIR_ATTEMPTS:
        try:
            modinstall.repair(status["game_data"], log=log)
            return "Repair complete. Waiting for the next game launch.", False, 0
        except modinstall.RepairDeferred:
            return "Waiting for the game or updater to close", False, failures
        except Exception as exc:
            log(f"Repair failed: {exc}")
            failures += 1
            if failures < MAX_REPAIR_ATTEMPTS:
                return "Repair pending. Trying again shortly.", False, failures
    log(healthcheck.describe(status))
    if sys.platform == "darwin" and healthcheck.repairable(status):
        return "Game repair or signing failed. Close the game and check installation.", True, failures
    return "Tracker unavailable. Check the game location and run setup.", True, failures


def health_watch(report, stop):
    failures = 0
    while not stop.is_set():
        try:
            message, alert, failures = check_install(failures)
            report(message, alert)
        except Exception as exc:
            log(f"Health check failed: {exc}")
            report("Tracker check failed. Open settings for help.", True)
        stop.wait(HEALTH_EVERY)


def _ingest():
    ok, out = run("ingest/ingest.py")
    if not ok:
        log(f"ingest failed:\n{out.strip()}")
        return False
    for line in out.strip().splitlines():
        if line.strip():
            log(f"  {line.strip()}")
    return True


def monitor(report, stop, args):
    # Take the offset before catch-up so writes during projection cannot be skipped.
    offset = os.path.getsize(EVENTS) if os.path.isfile(EVENTS) else 0
    pending, retry = True, 0
    while not stop.is_set():
        try:
            events, offset = new_events(EVENTS, offset)
            pending = pending or bool(events)
            if pending or time.monotonic() >= retry:
                if os.path.isfile(EVENTS) and (not pending or _ingest()):
                    if not args.no_submit and not stop.is_set():
                        ok, out = run("analysis/submit.py")
                        if not ok:
                            log(out.strip() or "Upload pending")
                elif os.path.isfile(EVENTS):
                    report("Match import failed. Check the watcher log.", True)
                    stop.wait(30)
                    continue
                pending = False
                retry = time.monotonic() + 120
        except Exception as exc:
            log(f"Monitor error: {exc}")
        stop.wait(args.interval)


def notify_failure():
    """Fallback if Qt itself fails before the tray can report the problem."""
    try:
        if os.name == "nt":
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon=[Drawing.SystemIcons]::Warning; $n.Visible=$true; "
                "$n.ShowBalloonTip(5000,'cbrew Tracker','Startup failed. Run setup again.',2); "
                "Start-Sleep -Seconds 6; $n.Dispose()"],
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=12)
        elif sys.platform == "darwin":
            subprocess.run(["osascript", "-e",
                'display notification "Startup failed. Run setup again." with title "cbrew Tracker"'],
                timeout=10)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--log")
    ap.add_argument("--quiet", action="store_true", help="disable system notifications")
    ap.add_argument("--no-submit", action="store_true")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--settings", action="store_true")
    args = ap.parse_args()
    if args.log:
        open_log(args.log)
    sys.path.insert(0, os.path.join(ROOT, "analysis"))
    import preferences
    if args.login and not (preferences.load() or {}).get("startup", True):
        return 0
    try:
        import desktop
        return desktop.run_tray(args, monitor, health_watch)
    except Exception:
        import traceback
        traceback.print_exc()
        notify_failure()
        return 1


if __name__ == "__main__":
    sys.exit(main())
