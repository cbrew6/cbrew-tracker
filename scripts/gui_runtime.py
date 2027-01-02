"""Prepare the isolated, pinned desktop runtime without requiring pip on players' PCs."""
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path.home() / ".ptcgl-tracker" / "qt-6.8.3"
WHEELS = {
    "win32": (
        ("8e/0f/5d8c6da7586e57ee032643e0c0e62335ef1a1add1a980160ddd1654f1d8d/PySide6_Essentials-6.8.3-cp39-abi3-win_amd64.whl",
         "3c0fae5550aff69f2166f46476c36e0ef56ce73d84829eac4559770b0c034b07"),
        ("aa/29/e77f3fba5337f2d98f977eece0fd24cda6cf7d83be2699514d2ca1d34f6c/shiboken6-6.8.3-cp39-abi3-win_amd64.whl",
         "bca3a94513ce9242f7d4bbdca902072a1631888e0aa3a8711a52cc5dbe93588f")),
    "darwin": (
        ("ad/74/082381f996baea3d6716d542c2184cb031e63f1cb6d4edca871fe82dd787/PySide6_Essentials-6.8.3-cp39-abi3-macosx_12_0_universal2.whl",
         "aa56c135db924ecfaf50088baf32f737d28027419ca5fee67c0c7141b29184e3"),
        ("e5/89/162c763f2799786e16f9045aa599dcf126e0f5f6a517f1e0251ba0be17e6/shiboken6-6.8.3-cp39-abi3-macosx_12_0_universal2.whl",
         "483efc7dd53c69147b8a8ade71f7619c79ffc683efcb1dc4f4cb6c40bb23d29b")),
}


def works(folder):
    if not (folder / "PySide6").is_dir():
        return False
    code = "import sys;sys.path.insert(0,sys.argv[1]);from PySide6.QtWidgets import QSystemTrayIcon"
    return subprocess.run([sys.executable, "-I", "-c", code, str(folder)],
                          capture_output=True, timeout=40).returncode == 0


def prepare(*, repair=False):
    if not repair and works(ROOT):
        return
    if sys.platform == "win32" and (sys.maxsize < 2**32 or platform.machine().lower() == "arm64"):
        raise RuntimeError("Please use 64-bit x64 Python for this build.")
    ROOT.parent.mkdir(exist_ok=True)
    print("Setting up the desktop interface (one-time download)...", flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as temp:
        stage = Path(temp) / "runtime"
        for url, expected in WHEELS[sys.platform]:
            wheel = Path(temp) / "package.whl"
            with urllib.request.urlopen("https://files.pythonhosted.org/packages/" + url,
                                        timeout=60) as response, wheel.open("wb") as output:
                digest = hashlib.sha256()
                downloaded = 0
                while chunk := response.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
                    downloaded += len(chunk)
                    if downloaded % (10 * 1024 * 1024) == 0:
                        print(f"  Downloaded {downloaded // (1024 * 1024)} MB...", flush=True)
            if digest.hexdigest() != expected:
                raise ValueError("The desktop package failed verification. Download again.")
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(stage)
                if sys.platform == "darwin":
                    for entry in archive.infolist():
                        if entry.external_attr >> 16 & 0o111 and not entry.is_dir():
                            (stage / entry.filename).chmod(0o755)
        if not works(stage):
            raise RuntimeError("Desktop runtime unavailable. Check Python and OS compatibility.")
        old = Path(temp) / "old"
        if ROOT.exists():
            ROOT.rename(old)
        try:
            stage.rename(ROOT)
        except OSError:
            if old.exists():
                old.rename(ROOT)
            raise


def setup(game):
    # -I excludes user packages and the script directory. Trust only the
    # installer and its own Qt runtime for setup.
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    import deploy
    deploy.verify_source(here.parent / "mod" / "build")

    # Use the actual dialog imports as the cached runtime check. If an import
    # fails, start fresh after repair so no partially loaded Qt modules survive.
    if (ROOT / "PySide6").is_dir():
        try:
            import desktop
        except (ImportError, OSError):
            pass
        else:
            application = desktop.app()
            return 0 if desktop.Settings(game).exec() else 2

    prepare(repair=True)
    os.execl(sys.executable, sys.executable, "-I", str(here / "desktop.py"), "--setup", game)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--setup":
        sys.exit(setup(sys.argv[2]))
    prepare()
