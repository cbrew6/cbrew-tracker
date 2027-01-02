"""Installer startup and terminal handling without modifying a game or desktop."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from scripts import gui_runtime

ROOT = Path(__file__).resolve().parents[1]


class SetupStartup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        self.deploy = Mock()
        self.desktop = Mock()
        for change in (
            patch.object(gui_runtime, "ROOT", self.runtime),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, deploy=self.deploy, desktop=self.desktop),
        ):
            change.start()
            self.addCleanup(change.stop)

    def test_cached_setup_verifies_build_and_skips_second_qt_probe(self):
        (self.runtime / "PySide6").mkdir()
        with patch.object(gui_runtime, "prepare", side_effect=AssertionError):
            for accepted, status in [(True, 0), (False, 2)]:
                self.desktop.Settings.return_value.exec.return_value = accepted
                self.assertEqual(gui_runtime.setup("Game Data"), status)
                self.desktop.Settings.assert_called_with("Game Data")
        self.deploy.verify_source.assert_called_with(ROOT / "mod/build")

    def test_missing_or_broken_runtime_restarts_after_repair(self):
        with patch.object(gui_runtime, "prepare") as prepare, \
                patch.object(os, "execl") as restart:
            for broken in (False, True):
                if broken:
                    (self.runtime / "PySide6").mkdir()
                    sys.modules["desktop"] = None
                gui_runtime.setup("-")
                prepare.assert_called_once_with(repair=True)
                restart.assert_called_once_with(sys.executable, sys.executable, "-I",
                                                str(ROOT / "scripts/desktop.py"), "--setup", "-")
                prepare.reset_mock()
                restart.reset_mock()


@unittest.skipUnless(sys.platform == "darwin", "macOS Terminal launcher")
class MacLauncher(unittest.TestCase):
    def test_double_click_success_and_failure(self):
        self.check_launcher("Install-macOS.command", "install.sh")

    def test_uninstall_success_and_failure(self):
        self.check_launcher("Uninstall-macOS.command", "uninstall-macos.sh", answer=b"y\n")

    def test_uninstall_cancel(self):
        self.check_launcher("Uninstall-macOS.command", "uninstall-macos.sh", answer=b"n\n")

    def check_launcher(self, launcher, script, answer=b""):
        import pty
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "scripts").mkdir()
            shutil.copy(ROOT / launcher, folder)
            shutil.copy(ROOT / "scripts/macos-common.sh", folder / "scripts")
            installer = folder / "scripts" / script
            installer.write_text('#!/bin/bash\necho "$TEST_STATUS" >> calls\nexit "$TEST_STATUS"\n')
            installer.chmod(0o755)
            osa = folder / "osascript"
            osa.write_text("""#!/bin/bash
if [ "$#" = 3 ]; then
    echo "lookup $3" > lookup
    if [ "$3" = 0 ]; then echo 1234; fi
else
    echo "$2" > closed
fi
""")
            osa.chmod(0o755)
            env = dict(os.environ, PATH=temp + ":" + os.environ["PATH"], TERM_PROGRAM="Apple_Terminal")
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            cancelled = answer == b"n\n"
            for status in ((0,) if cancelled else (7, 0)):
                # A successful uninstall should require only the confirmation.
                env["TEST_STATUS"] = str(status)
                os.write(master, answer + (b"\n" if status else b""))
                result = subprocess.run(["/bin/bash", "-c", './"$1"; exit $?',
                                         "login", launcher], cwd=temp, env=env, stdin=slave,
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual((folder / "lookup").read_text().strip(), f"lookup {status}")
                self.assertEqual("Press return" in result.stdout, bool(status))
                if status:
                    self.assertFalse((folder / "closed").exists())
            if cancelled:
                self.assertFalse((folder / "calls").exists())
            else:
                self.assertEqual((folder / "calls").read_text().splitlines(), ["7", "0"])
            for _ in range(40):
                if (folder / "closed").exists():
                    break
                time.sleep(.05)
            self.assertEqual((folder / "closed").read_text().strip(), "1234")
