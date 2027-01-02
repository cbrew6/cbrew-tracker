"""Shared upgrade steps. Run only after setup and stopping the previous tracker."""
import argparse
import contextlib
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "analysis").is_dir() else HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "analysis")]
import modinstall
import preferences as prefs

HOME = prefs.HOME
BIN = HOME / "bin"
FILES = ("scripts/watch.py", "scripts/desktop.py", "scripts/healthcheck.py", "scripts/deploy.py",
         "scripts/install-watcher-windows.ps1", "scripts/windows-common.ps1",
         "scripts/modinstall.py", "scripts/relaunch.py", "analysis/preferences.py",
         "analysis/submit.py", "analysis/seasons.py", "ingest/ingest.py",
         "ingest/clrmeta.py", "VERSION")
PENDING = HOME / "setup-pending.json"
MAC_LABEL = "com.cbrew.tracker.watcher"


def installed(name):
    return BIN / (name.split("/", 1)[1] if name.startswith("scripts/") else name)


def verify_source(source):
    sys.path.insert(0, str(ROOT / "ingest"))
    from clrmeta import read_assembly, is_reference_assembly
    for name in modinstall.ASSEMBLIES:
        path = str(source / name)
        if not read_assembly(path) or is_reference_assembly(path):
            raise RuntimeError("Invalid tracker build. Download a complete release.")


def stop():
    ready = HOME / "tray.ready"
    if ready.exists():
        (HOME / "stop-tracker").touch()
        for _ in range(50):
            if not ready.exists():
                break
            time.sleep(.1)


def clean():
    runner = HOME / "run-watcher.ps1"
    if runner.is_file() and not runner.is_symlink():
        content = runner.read_text(encoding="utf-8-sig", errors="replace").lower()
        if "watch.py" in content and "watcher.log" in content:
            runner.unlink()
    for name in ("tracker-alert.html", "stop-tracker", "open-settings", "launch-error",
                 "tray.ready", "capture.txt", "handoff.json", "setup-pending.json"):
        (HOME / name).unlink(missing_ok=True)


def remove_mac_relauncher():
    app = HOME / "cbrew Tracker.app"
    contents = app / "Contents"
    info = contents / "Info.plist"
    if not info.is_file() or any(p.is_symlink() for p in (app, contents, contents / "MacOS", info)):
        return
    if plistlib.loads(info.read_bytes()).get("CFBundleIdentifier") != "com.cbrew.tracker.relauncher":
        return
    (contents / "MacOS" / "relaunch").unlink(missing_ok=True)
    info.unlink()
    for folder in (contents / "MacOS", contents, app):
        with contextlib.suppress(OSError):
            folder.rmdir()


def unregister_login():
    """The tray is still showing progress. Don't terminate our own process."""
    if sys.platform == "win32":
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                        "Bypass", "-File", str(BIN / "install-watcher-windows.ps1"),
                        "-UnregisterOnly"], check=True, timeout=90, capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    elif sys.platform == "darwin":
        plist = HOME.parent / "Library" / "LaunchAgents" / (MAC_LABEL + ".plist")
        if plist.exists():
            job = plistlib.loads(plist.read_bytes())
            if (plist.is_symlink() or job.get("Label") != MAC_LABEL or
                    str(BIN / "watch.py") not in job.get("ProgramArguments", [])):
                raise RuntimeError("Unrecognized login entry. Check the tracker installation.")
            # Booting out the current agent terminates the UI. Do it after the final dialog.
            plist.unlink()
    else:
        raise RuntimeError("Unsupported platform.")


def remove_installed(data, *, missing=False):
    """Remove the recorded installation only, after the tray has stopped both workers."""
    if not data or prefs.read(Path(modinstall.RECEIPT)).get("game_data") != data:
        raise RuntimeError("Game location changed. Reopen the tracker and try again.")
    if missing:
        if Path(data).exists():
            raise RuntimeError("The game is available again. Reopen the tracker and try again.")
    else:
        modinstall.preflight(data)
    unregister_login()
    if not missing:
        modinstall.remove(data, [Path(name).stem for name in modinstall.ASSEMBLIES])
    uninstall()


def uninstall():
    if sys.platform == "darwin":
        remove_mac_relauncher()
    if Path.cwd() == BIN:
        os.chdir(HOME)
    clean()
    for name in FILES:
        path = installed(name)
        if path.parent.is_symlink() or BIN.is_symlink():
            raise RuntimeError("Linked tracker directory. Verify its location before removal.")
        path.unlink(missing_ok=True)
        for cache in (path.parent / "__pycache__").glob(path.stem + ".*.pyc"):
            if not cache.parent.is_symlink():
                cache.unlink()
    for folder in [BIN / "analysis", BIN / "ingest", BIN]:
        for path in (folder / "__pycache__", folder):
            with contextlib.suppress(OSError):
                path.rmdir()  # keep unknown files
    for name in ("install.json", "relauncher.txt"):
        (HOME / name).unlink(missing_ok=True)
    if not Path(modinstall.STASH).is_symlink():
        for name in modinstall.ASSEMBLIES:
            (Path(modinstall.STASH) / name).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            Path(modinstall.STASH).rmdir()


def install(data, source):
    config = prefs.validate(prefs.read(PENDING))
    if config.pop("game_data", data) != data:
        raise RuntimeError("The selected game changed during setup. Retry installation.")
    verify_source(source)
    with modinstall._exclusive():
        modinstall.preflight(data)
        files = {installed(name): ROOT / name for name in FILES}
        files.update({Path(modinstall.STASH) / name: source / name for name in modinstall.ASSEMBLIES})
        if any(not src.is_file() for src in files.values()):
            raise RuntimeError("The tracker download is incomplete.")
        paths = [*files, prefs.CONFIG, prefs.LEGACY, Path(modinstall.RECEIPT)]
        if any(p.is_symlink() or p.parent.is_symlink() for p in paths) or BIN.is_symlink():
            raise RuntimeError("Linked tracker path. Check the installation directory.")
        originals = {p: p.read_bytes() for p in paths if p.is_file()}
        try:
            for path, src in files.items():
                path.parent.mkdir(exist_ok=True, parents=True)
                tmp = path.with_name(path.name + ".installing")
                if tmp.is_symlink():
                    raise RuntimeError("Linked staging path.")
                shutil.copyfile(src, tmp)
                os.replace(tmp, path)
            prefs.write(prefs.CONFIG, config)
            if prefs.LEGACY.exists():
                prefs.write(prefs.LEGACY, dict(prefs.read(prefs.LEGACY), enabled=False))
            prefs.write(Path(modinstall.RECEIPT), dict(
                game_data=data, installed_at=prefs.now(), platform=sys.platform,
                version=(ROOT / "VERSION").read_text().strip()))
            modinstall._apply(data, str(source), print)
        except Exception:
            for path in reversed(paths):
                if path in originals:
                    path.write_bytes(originals[path])
                else:
                    path.unlink(missing_ok=True)
            raise
        clean()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--install")
    p.add_argument("--stop", action="store_true")
    p.add_argument("--clean", action="store_true")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    build = ROOT / "mod" / "build"
    if args.verify:
        verify_source(build)
    if args.stop:
        stop()
    if args.install:
        install(args.install, build)
    if args.clean:
        uninstall()
