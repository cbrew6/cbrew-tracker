"""Build a local player ZIP. Only include source, notices and redistributable binaries."""
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
FIXED = (
    "Install-Windows.cmd", "Install-macOS.command", "Settings-macOS.command",
    "Uninstall-Windows.cmd", "Uninstall-macOS.command",
    "LICENSE", "README.md", "THIRD-PARTY-NOTICES.md", "VERSION", "docs/CHANGELOG.md",
    "mod/dist/0Harmony.dll", "mod/dist/CbrewTracker.dll", "mod/libs/harmony/0Harmony.dll",
    "mod/CbrewTracker/CbrewTracker.csproj", "mod/tests/UpdaterHandoffTests/UpdaterHandoffTests.csproj",
    "mod/tests/UpdaterHandoffTests/Program.cs", "examples/receiver.py",
)
PATTERNS = (
    "analysis/*.py", "scripts/*.py", "scripts/*.ps1", "scripts/*.sh", "tests/test_*.py",
    "ingest/*.py", "mod/CbrewTracker/*.cs", "mod/CbrewTracker/Discovery/*.cs",
    "mod/CbrewTracker/Emit/*.cs", "mod/CbrewTracker/Hooks/*.cs",
)


def package():
    if not re.fullmatch(r"\d+\.\d+\.\d+(-rc\.\d+)?", VERSION):
        raise ValueError("Invalid version")
    if VERSION.encode() not in (ROOT / "mod/dist/CbrewTracker.dll").read_bytes():
        raise ValueError("Rebuild mod/dist/CbrewTracker.dll with the current VERSION")
    prefix = "cbrew-tracker-" + VERSION
    output = ROOT / "dist" / (prefix + ".zip")
    output.parent.mkdir(exist_ok=True)
    files = {ROOT / f for f in FIXED}
    for pattern in PATTERNS:
        paths = list(ROOT.glob(pattern))
        if not paths:
            raise ValueError("Missing source files for " + pattern)
        files.update(paths)
    with ZipFile(output, "w") as archive:
        for path in sorted(files, key=lambda p: p.relative_to(ROOT).as_posix()):
            if path.resolve() != path:
                raise ValueError("Refusing to package a linked file")
            info = ZipInfo(prefix + "/" + path.relative_to(ROOT).as_posix())
            info.create_system = 3
            executable = path.suffix in (".command", ".sh")
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            contents = path.read_bytes()
            if executable:
                contents = contents.replace(b"\r\n", b"\n")
            elif path.suffix in (".cmd", ".ps1"):
                contents = contents.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            archive.writestr(info, contents, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(output) as archive:
        if archive.testzip() or len(archive.namelist()) != len(files):
            raise ValueError("Archive verification failed")
    checksum = sha256(output.read_bytes()).hexdigest() + "  " + output.name
    output.with_suffix(".zip.sha256").write_text(checksum + "\n", encoding="ascii")
    print(checksum)
    print(len(files), "files")


if __name__ == "__main__":
    package()
