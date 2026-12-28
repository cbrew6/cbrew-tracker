import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import modinstall


@unittest.skipUnless(sys.platform == "darwin", "requires macOS codesign")
class MacInstallTest(unittest.TestCase):
    def test_repeat_install_and_repair(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = root / "Fixture.app"
            contents = app / "Contents"
            data = contents / "Resources" / "Data"
            managed = data / "Managed"
            managed.mkdir(parents=True)
            (contents / "MacOS").mkdir()
            exe = contents / "MacOS" / "Fixture"
            shutil.copy("/bin/echo", exe)
            (contents / "Info.plist").write_bytes(plistlib.dumps({
                "CFBundleExecutable": "Fixture", "CFBundleIdentifier": "org.example.fixture",
                "CFBundlePackageType": "APPL",
            }))
            (data / "ScriptingAssemblies.json").write_text('{"names":[],"types":[]}')
            (data / "RuntimeInitializeOnLoads.json").write_text('{"root":[]}')
            for dll in modinstall.ASSEMBLIES:
                (root / dll).write_bytes(b"first")
            with patch.object(modinstall, "DATA", temp):
                def install():
                    return modinstall._apply(str(data), temp)

                self.assertTrue(install())
                dll = modinstall.ASSEMBLIES[0]
                with patch.object(modinstall, "reseal", side_effect=AssertionError), \
                        patch.object(shutil, "copy2", side_effect=AssertionError):
                    self.assertEqual(install(), [])
                (root / dll).write_bytes(b"other")
                self.assertIn(dll, install())
                self.assertEqual((managed / dll).read_bytes(), b"other")
                subprocess.run(["codesign", "--remove-signature", str(exe)], check=True)
                self.assertEqual(install(), ["the application bundle seal"])
                self.assertEqual(install(), [])
