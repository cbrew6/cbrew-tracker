"""Exercise the real Qt dialogs without a game, internet or an installed profile."""
import os
import platform
import subprocess
from io import BytesIO
from itertools import product
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
if sys.platform == "darwin" and platform.machine() == "arm64":
    # Qt aborts the entire interpreter on import if a sandbox blocks its NEON check.
    neon = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.neon"], capture_output=True)
    if neon.returncode or neon.stdout.strip() != b"1":
        raise unittest.SkipTest("Qt requires access to hw.optional.neon on Apple silicon")
if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    import desktop as ui
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    ui = None


@unittest.skipIf(ui is None, "requires the desktop Qt runtime")
class DesktopUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ui.app()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = home = Path(temp.name)
        self.game = home / "Test Game_Data"
        (self.game / "Managed").mkdir(parents=True)
        (self.game / "Managed/TPCI.RainierClient.dll").touch()
        for mock in (
            patch.object(ui, "HOME", home),
            patch.multiple(ui.prefs, HOME=home, CONFIG=home / "preferences.json",
                           LEGACY=home / "submit.json", LEASE=home / "capture.txt"),
            patch.object(ui.modinstall, "game_running", return_value=False),
            patch.object(ui.modinstall, "preflight"),
            patch.object(ui.modinstall, "known_harmony", return_value=True),
            patch.object(ui.urllib.request, "urlopen", side_effect=AssertionError("unexpected network")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def dialog(self, setup=True):
        w = ui.Settings(str(self.game) if setup else None)
        w.setAttribute(ui.Qt.WA_DontShowOnScreen)
        w.show()
        self.app.processEvents()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        return w

    def advance_to(self, w, step):
        for expected in range(w.step + 1, step + 1):
            self.assertTrue(w.save.isEnabled(), w.issue.text())
            w.save.click()
            self.app.processEvents()
            self.assertEqual(w.step, expected)
            self.assertTrue(w.pages[expected].isVisible())
            self.assertFalse((self.home / "setup-pending.json").exists())

    def sharing_page(self, w):
        w.terms.click()
        self.advance_to(w, w.SHARE)

    def complete(self, w):
        self.advance_to(w, w.REVIEW)
        self.assertEqual(w.save.text(), "Finish setup")
        self.assertTrue(w.save.isEnabled(), w.issue.text())
        w.save.click()
        self.assertEqual(w.result(), ui.QDialog.Accepted)

    def test_setup_navigation_and_sharing(self):
        w = self.dialog()
        self.assertEqual(w.step, w.GAME)
        self.assertFalse(w.back.isVisible())
        self.assertFalse(w.online.isVisible())
        self.assertFalse(w.record["log"].isVisible())
        self.assertFalse(w.daily.isVisible())
        self.assertFalse(any("automatically restores" in label.text() for label in w.findChildren(ui.QLabel)))
        self.assertTrue(w.daily.isChecked())
        self.assertTrue(w.startup.isChecked())
        self.assertEqual(list(w.record), ["log", "elo", "deckinfo"])
        self.assertEqual(list(w.share), list(w.record))
        self.assertTrue(all(box.isChecked() for box in w.record.values()))
        self.assertFalse(w.save.isEnabled())
        self.assertTrue(w.online.isChecked())
        self.assertTrue(all(box.isChecked() for box in w.share.values()))
        w.terms.click()
        self.advance_to(w, w.RECORD)
        self.assertTrue(w.record["log"].isVisible())
        self.assertFalse(w.share["log"].isVisible())
        self.advance_to(w, w.SHARE)
        self.assertTrue(w.share["log"].isVisible())
        self.assertFalse(w.record["log"].isVisible())
        self.assertEqual(w.rows[0].frame.findChildren(ui.QCheckBox), [w.rows[0].enabled])
        self.assertTrue(any(item.isVisible() and "card draws" in item.text()
                            for item in w.findChildren(ui.QLabel)))
        self.assertTrue(w.save.isEnabled())
        self.advance_to(w, w.STARTUP)
        self.assertTrue(w.preferences.isVisible())
        self.assertFalse(w.matches.isVisible())
        w.startup.click()
        w.daily.click()
        self.advance_to(w, w.REVIEW)
        self.assertIn("dialga.org", w.review_values[2].text())
        self.assertEqual(w.review_values[4].text(), "Off")
        w.back.click()
        w.back.click()
        self.assertTrue(w.share["log"].isChecked())
        w.online.click()
        self.advance_to(w, w.REVIEW)
        self.assertEqual(w.review_values[2].text(), "Off")
        self.complete(w)
        pending = ui.prefs.validate(ui.prefs.read(self.home / "setup-pending.json"))
        self.assertFalse(pending["servers"][0]["confirmed"])
        for key in ("online", "daily", "startup"):
            self.assertFalse(pending[key])
        self.assertFalse(ui.prefs.CONFIG.exists())

    def test_cancel_and_back_while_waiting_do_not_install(self):
        w = self.dialog()
        self.sharing_page(w)
        w.online.click()
        self.advance_to(w, w.REVIEW)
        with patch.object(ui.modinstall, "game_running", return_value=True):
            w.save.click()
            self.assertTrue(w.waiting.isActive())
        w.back.click()
        self.assertFalse(w.waiting.isActive())
        w.finish()
        self.assertFalse((self.home / "setup-pending.json").exists())
        self.advance_to(w, w.REVIEW)
        with patch.object(ui.modinstall, "game_running", return_value=True):
            w.save.click()
            self.assertTrue(w.waiting.isActive())
        w.reject()
        self.assertFalse(w.waiting.isActive())
        self.assertFalse(ui.prefs.CONFIG.exists())
        self.assertFalse((self.home / "setup-pending.json").exists())

    def test_invalid_game_folder_blocks_next(self):
        w = self.dialog()
        (self.game / "Managed/TPCI.RainierClient.dll").unlink()
        w.terms.click()
        self.assertFalse(w.save.isEnabled())
        self.assertIn("Browse", w.issue.text())

    def test_small_setup_and_wait_for_game_to_close(self):
        w = self.dialog()
        w.resize(550, 550)
        w.terms.click()
        for step in range(len(w.STEPS)):
            self.advance_to(w, step)
            self.app.processEvents()
            self.assertEqual(w.area.horizontalScrollBar().maximum(), 0)
            self.assertEqual(sum(page.isVisible() for page in w.pages), 1)
            self.assertTrue(w.save.isVisible())
        with patch.object(ui.modinstall, "game_running", return_value=True):
            w.save.click()
            self.assertTrue(w.waiting.isActive())
            self.assertFalse((self.home / "setup-pending.json").exists())
        w.waiting.timeout.emit()
        self.assertEqual(w.result(), ui.QDialog.Accepted)
        self.assertTrue((self.home / "setup-pending.json").exists())

    def test_reinstall_preselects_daily_checks_without_changing_live_preferences(self):
        config = ui.prefs.draft()
        config.update(terms=ui.prefs.TERMS, daily=False, online=False)
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(config, None))
        self.assertFalse(self.dialog(setup=False).daily.isChecked())
        setup = self.dialog()
        self.assertTrue(setup.daily.isChecked())
        self.assertFalse(any("previously off" in item.text() for item in setup.findChildren(ui.QLabel)))
        setup.reject()
        self.assertEqual(ui.prefs.load(), config)
        setup = self.dialog()
        self.sharing_page(setup)
        self.assertTrue(setup.online.isChecked())
        self.complete(setup)
        self.assertTrue(ui.prefs.read(self.home / "setup-pending.json")["daily"])
        self.assertEqual(ui.prefs.load(), config)

    def test_recording_back_and_next_restore_share_checks(self):
        w = self.dialog()
        w.terms.click()
        self.advance_to(w, w.RECORD)
        for key in ("elo", "deckinfo"):
            w.record[key].click()
        self.advance_to(w, w.SHARE)
        for key in ("elo", "deckinfo"):
            self.assertFalse(w.share[key].isEnabled())
            self.assertFalse(w.share[key].isChecked())
        w.back.click()
        for key in ("elo", "deckinfo"):
            w.record[key].click()
        self.advance_to(w, w.SHARE)
        self.assertTrue(all(box.isEnabled() and box.isChecked() for box in w.share.values()))
        self.complete(w)
        saved = ui.prefs.read(self.home / "setup-pending.json")
        self.assertEqual(set(saved["servers"][0]["share"]), set(ui.prefs.FIELDS))

    def test_restore_log_after_clearing_all_respects_sharing_switch(self):
        w = self.dialog()
        self.sharing_page(w)
        w.back.click()
        for box in w.record.values():
            box.click()
        self.advance_to(w, w.SHARE)
        self.assertFalse(w.online.isChecked())
        w.back.click()
        w.record["log"].click()
        self.advance_to(w, w.SHARE)
        self.assertTrue(w.online.isChecked())
        self.assertTrue(w.share["log"].isChecked())
        self.assertTrue(w.save.isEnabled())
        w.online.click()
        w.back.click()
        w.record["log"].click()
        w.record["log"].click()
        self.advance_to(w, w.SHARE)
        self.assertFalse(w.online.isChecked())

    def test_restore_respects_each_destination_and_changed_address(self):
        w = self.dialog()
        self.sharing_page(w)
        w.share["elo"].click()
        w.add()
        w.current.url.insert("https://example.org/second")
        w.back.click()
        w.record["elo"].click()
        w.record["deckinfo"].click()
        self.advance_to(w, w.SHARE)
        w.back.click()
        w.record["elo"].click()
        self.advance_to(w, w.SHARE)
        self.assertTrue(w.share["elo"].isChecked())
        w.current.url.insert("2")
        w.back.click()
        w.record["deckinfo"].click()
        self.advance_to(w, w.SHARE)
        self.assertFalse(w.share["deckinfo"].isChecked())
        w.rows[0].edit.click()
        self.assertFalse(w.share["elo"].isChecked())
        self.assertTrue(w.share["deckinfo"].isChecked())

    def test_update_check_only_requests_release_metadata(self):
        checker = ui.Updates()
        messages = []
        checker.message.connect(messages.append)
        release = BytesIO(b'{"tag_name":"v99.0.0","assets":[{"browser_download_url":"https://example.org/test.zip"}]}')
        with patch.object(ui.urllib.request, "urlopen", return_value=release) as request:
            checker._request()
        request.assert_called_once_with(ui.RELEASES, timeout=10)
        self.assertEqual(messages, ["Update available · 99.0.0"])

    def test_destination_isolation_and_removal(self):
        w = self.dialog()
        self.sharing_page(w)
        first = w.rows[0]
        w.add()
        second = w.rows[1]
        second.url.insert(first.url.text())
        self.assertFalse(w.save.isEnabled())
        self.assertIn("already", second.error.text())
        second.url.selectAll()
        second.url.insert("https://example.org/test")
        self.assertTrue(w.save.isEnabled())
        second.url.insert("2")
        self.assertTrue(w.save.isEnabled())
        w.share["log"].click()
        self.assertFalse(w.share["log"].isChecked())
        first.edit.click()
        self.assertTrue(w.share["log"].isChecked())
        w.back.click()
        w.record["deckinfo"].click()
        self.advance_to(w, w.SHARE)
        self.assertTrue(all(not {"decklist", "deckinfo"}.intersection(s["share"]) for s in w.servers))
        self.assertFalse(w.share["deckinfo"].isEnabled())
        first.enabled.click()
        self.assertIs(w.current, second)
        self.assertFalse(first.server["enabled"])
        first.remove.click()
        second.remove.click()
        self.assertFalse(w.online.isChecked())
        self.assertEqual(w.servers, [])
        self.assertTrue(w.save.isEnabled())

    def test_any_selection_enables_live_updates_for_each_destination(self):
        w = self.dialog()
        self.sharing_page(w)
        for field in ("start time", "queue", "format", "game version", "capture method", "end reason"):
            self.assertIn(field, w.sharing_note.text())
        w.share["log"].click()
        w.share["elo"].click()
        self.assertIn("match start and finish", w.summary.text())
        w.add()
        w.current.url.insert("https://example.org/test")
        for field in ("log", "deckinfo"):
            w.share[field].click()
        self.assertIn("match start and finish", w.summary.text())
        self.complete(w)
        servers = ui.prefs.read(self.home / "setup-pending.json")["servers"]
        self.assertEqual([s["share"] for s in servers], [["result", "decklist", "deckinfo"], ["result", "elo"]])
        self.assertTrue(all(s["live"] for s in servers))

    def test_all_share_checkbox_combinations(self):
        fields = ("log", "elo", "deckinfo")

        def expected(choices):
            raw = choices.union({"result"}) if choices else set()
            if "deckinfo" in choices:
                raw.add("decklist")
            return raw

        for states in product(range(3), repeat=len(fields)):
            recorded = {k for k, state in zip(fields, states) if state}
            requested = {k for k, state in zip(fields, states) if state == 2}
            with self.subTest(recorded=recorded, requested=requested):
                w = self.dialog()
                w.terms.click()
                self.advance_to(w, w.RECORD)
                self.assertEqual(tuple(w.share), fields)
                for key in fields:
                    if key not in recorded:
                        w.record[key].click()
                        self.assertFalse(w.share[key].isEnabled())
                self.advance_to(w, w.SHARE)
                for key in fields:
                    if key in recorded and key not in requested:
                        w.share[key].click()
                if not requested:
                    self.assertFalse(w.online.isChecked())
                    self.assertFalse(w.online.isEnabled())
                    w.online.click()
                    self.assertFalse(w.online.isChecked())
                self.assertEqual({k for k, box in w.share.items() if box.isChecked()}, requested)
                self.assertTrue(w.save.isEnabled())
                self.complete(w)
                pending = self.home / "setup-pending.json"
                saved = ui.prefs.validate(ui.prefs.read(pending))
                self.assertEqual(saved["online"], bool(requested))
                self.assertEqual(saved["servers"][0]["live"], bool(requested))
                self.assertEqual(set(saved["record"]), expected(recorded))
                self.assertEqual(set(saved["servers"][0]["share"]), expected(requested))
                self.assertEqual(saved["servers"][0]["confirmed"], "log" in requested)
                pending.unlink()

    def test_empty_selection_reopens_off_and_can_be_reselected(self):
        w = self.dialog()
        self.sharing_page(w)
        for option in w.share.values():
            option.click()
        self.assertFalse(w.online.isChecked())
        self.complete(w)
        saved = ui.prefs.read(self.home / "setup-pending.json")
        ui.prefs.write(ui.prefs.CONFIG, saved)
        w = self.dialog(setup=False)
        self.assertFalse(w.online.isEnabled())
        self.assertFalse(any(box.isChecked() for box in w.share.values()))
        w.share["elo"].click()
        self.assertTrue(w.online.isChecked())
        self.assertTrue(w.save.isEnabled())
        w.record["elo"].click()
        self.assertFalse(w.online.isChecked())
        w.share["log"].click()
        self.assertTrue(w.online.isChecked())
        self.assertTrue(w.save.isEnabled())

    def test_empty_destination_does_not_stop_another_destination(self):
        w = self.dialog()
        self.sharing_page(w)
        w.share["log"].click()
        w.add()
        w.current.url.insert("https://example.org/test")
        for option in w.share.values():
            option.click()
        self.assertTrue(w.online.isChecked())
        self.assertTrue(w.save.isEnabled())
        self.complete(w)
        first, empty = ui.prefs.read(self.home / "setup-pending.json")["servers"]
        self.assertTrue(first["enabled"] and first["live"])
        self.assertFalse(empty["enabled"])
        self.assertFalse(empty["live"])
        self.assertEqual(empty["share"], [])

    def test_upgrade_cancel_and_small_window(self):
        ui.prefs.write(ui.prefs.LEGACY, dict(key="a"*64, enabled=True))
        w = self.dialog()
        self.assertTrue(w.online.isChecked())
        self.assertTrue(all(box.isChecked() and box.isEnabled() for box in w.share.values()))
        self.assertTrue(w.rows[0].enabled.isChecked())
        w.resize(550, 600)
        self.sharing_page(w)
        self.app.processEvents()
        self.assertEqual(w.area.horizontalScrollBar().maximum(), 0)
        self.assertTrue(w.save.isVisible())
        w.online.click()
        w.add()
        self.assertFalse(w.rows[0].enabled.isChecked())
        w.reject()
        self.assertFalse((self.home / "setup-pending.json").exists())
        self.assertFalse(ui.prefs.CONFIG.exists())

    def test_reinstall_preselects_all_without_changing_live_choices(self):
        draft = ui.prefs.draft()
        draft.update(terms=ui.prefs.TERMS, online=False, record=["result", "log", "decklist"])
        draft["servers"][0].update(share=[])
        draft["servers"].append(dict(url="https://example.org/send", enabled=True,
                                     share=["result", "decklist"], confirmed=False))
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(draft, None))
        w = self.dialog()
        self.sharing_page(w)
        self.assertTrue(w.online.isChecked())
        self.assertTrue(all(box.isChecked() for box in w.record.values()))
        for row in w.rows:
            w.select(row)
            self.assertTrue(all(box.checkState() == ui.Qt.Checked for box in w.share.values()))
            self.assertTrue(w.save.isEnabled())
        w.reject()
        self.assertEqual(ui.prefs.load(), draft)

    def test_setup_restores_dialga_when_no_destinations_are_enabled(self):
        c = ui.prefs.draft()
        c.update(terms=ui.prefs.TERMS, online=False, servers=[], record=[])
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(c, None))
        w = self.dialog()
        self.sharing_page(w)
        self.assertTrue(w.online.isChecked())
        self.assertEqual(w.current.server["url"], ui.prefs.DEFAULT)
        self.assertEqual(w.current.server["share"], list(ui.prefs.FIELDS))
        self.assertTrue(w.save.isEnabled())
        w.online.click()
        self.complete(w)
        self.assertFalse(ui.prefs.read(self.home / "setup-pending.json")["online"])
        self.assertEqual(ui.prefs.load(), c)

    def test_legacy_partial_deck_and_automatic_result_on_review(self):
        for part in ("decklist", "deckinfo"):
            with self.subTest(part=part):
                c = ui.prefs.draft()
                c.update(terms=ui.prefs.TERMS, online=True, record=[part], daily=False)
                s = c["servers"][0]
                s.update(share=[part], confirmed=False, live=True)
                ui.prefs.prepare(c, None)
                s["since"] = "2020-01-01T00:00:00.000Z"
                ui.prefs.write(ui.prefs.CONFIG, c)
                w = self.dialog(setup=False)
                self.assertEqual(ui.prefs.load(), c)
                self.assertTrue(w.deck_note.isVisible())
                for boxes in (w.record, w.share):
                    self.assertEqual(boxes["deckinfo"].checkState(), ui.Qt.PartiallyChecked)
                w.save.click()
                saved = ui.prefs.load()
                self.assertEqual(saved["record"], ["result", part])
                server = saved["servers"][0]
                self.assertEqual(server["share"], ["result", part])
                self.assertEqual(server["key"], s["key"])
                self.assertGreater(server["since"], s["since"])
                self.assertFalse(saved["daily"])
                w = self.dialog(setup=False)
                w.record["deckinfo"].click()
                self.assertFalse(w.record["deckinfo"].isChecked())
                self.assertFalse(w.share["deckinfo"].isEnabled())
                w.record["deckinfo"].click()
                self.assertFalse(w.share["deckinfo"].isChecked())
                w.share["deckinfo"].click()
                self.assertFalse(w.deck_note.isVisible())
                w.save.click()
                saved = ui.prefs.load()
                for fields in (saved["record"], saved["servers"][0]["share"]):
                    self.assertEqual(set(fields), {"result", "decklist", "deckinfo"})

    def test_mac_tray_avoids_native_menu_tracking(self):
        from unittest.mock import Mock
        tray, menu, settings = Mock(), Mock(), Mock()
        with patch.object(sys, "platform", "darwin"), patch.object(ui, "QCursor") as cursor:
            ui.connect_tray_menu(tray, menu, settings)
            tray.setContextMenu.assert_not_called()
            activate = tray.activated.connect.call_args.args[0]
            activate(ui.QSystemTrayIcon.Trigger)
            menu.popup.assert_called_once_with(cursor.pos.return_value)
            settings.assert_not_called()

    def test_tray_quit_and_uninstall_confirmation(self):
        config = ui.prefs.draft()
        config.update(terms=ui.prefs.TERMS, online=False, daily=False)
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(config, None))
        ui.prefs.write(self.home / "install.json", {"game_data": str(self.game)})
        opened = []

        def open_dialog(dialog):
            opened.append(type(dialog))
            if isinstance(dialog, ui.Settings):
                dialog.tabs.setCurrentIndex(1)
                dialog.uninstall_button.click()
            else:
                dialog.cancel.click()
            return dialog.result()

        def inspect_menu():
            menu = connect.call_args.args[1]
            actions = [a for a in menu.actions() if a.isEnabled() and not a.isSeparator()]
            self.assertEqual([a.text() for a in actions], ["Settings", "Quit Tracker"])
            actions[0].trigger()
            self.assertTrue(menu.isEnabled())
            app.return_value.quit.assert_not_called()
            actions[1].trigger()
            app.return_value.quit.assert_called_once()
            return 0

        args = SimpleNamespace(settings=False, quiet=True)
        with patch.object(ui, "connect_tray_menu", wraps=ui.connect_tray_menu) as connect, \
             patch.object(ui, "QSystemTrayIcon") as tray, patch.object(ui, "app") as app, \
             patch.object(ui, "QTimer"), patch.object(ui.Settings, "exec", open_dialog), \
             patch.object(ui.Uninstall, "exec", open_dialog), patch.object(ui.deploy, "remove_installed") as remove:
            app.return_value.windowIcon.return_value = self.app.windowIcon()
            app.return_value.exec.side_effect = inspect_menu
            self.assertEqual(ui.run_tray(args, lambda *args: None, lambda *args: None), 0)
            self.assertEqual(opened, [ui.Settings, ui.Uninstall])
            remove.assert_not_called()
            tray.return_value.hide.assert_called_once()
            self.assertFalse(ui.prefs.LEASE.exists())
            self.assertFalse((self.home / "tray.ready").exists())

    def test_paused_profile_stays_paused_until_explicit_resume(self):
        config = ui.prefs.draft()
        config.update(terms=ui.prefs.TERMS, online=False, paused=True)
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(config, None))
        w = self.dialog(setup=False)
        self.assertTrue(w.resume.isVisible())
        w.save.click()
        self.assertTrue(ui.prefs.load()["paused"])
        w = self.dialog(setup=False)
        w.resume.click()
        w.save.click()
        self.assertFalse(ui.prefs.load()["paused"])
        self.assertIsNone(self.dialog(setup=False).resume)

    def test_enable_dialga_during_upgrade_and_reinstall(self):
        home = self.home
        ui.prefs.write(ui.prefs.LEGACY, dict(enabled=True, endpoint=ui.prefs.DEFAULT, key="a"*64))
        with patch.multiple(ui.deploy, HOME=home, BIN=home / "bin", PENDING=home / "setup-pending.json"), \
             patch.multiple(ui.modinstall, STASH=str(home / "mod"), LOCK=str(home / "lock"),
                            RECEIPT=str(home / "install.json")), patch.object(ui.modinstall, "_apply"):
            for _ in range(2):
                w = self.dialog()
                self.sharing_page(w)
                self.assertTrue(w.online.isChecked())
                self.assertNotIn("without sharing", w.save.text())
                self.complete(w)
                ui.deploy.install(str(self.game), ROOT / "mod/dist")
                saved = ui.prefs.load()
                self.assertTrue(saved["online"])
                self.assertTrue(saved["servers"][0]["live"])
                self.assertTrue(saved["servers"][0]["confirmed"])
                self.assertEqual(saved["servers"][0]["key"], "a"*64)

    def test_enable_saved_dialga_destination_in_settings(self):
        config = ui.prefs.draft()
        config.update(terms=ui.prefs.TERMS, online=False, daily=False)
        ui.prefs.write(ui.prefs.CONFIG, ui.prefs.review(config, None))
        w = self.dialog(setup=False)
        self.assertFalse(w.rows[0].enabled.isChecked())
        self.assertFalse(any(box.isChecked() for box in w.share.values()))
        self.assertIn("Enable sharing", w.sharing_note.text())
        w.online.click()
        self.assertTrue(w.rows[0].enabled.isChecked())
        self.assertTrue(all(box.isChecked() for box in w.share.values()))
        self.assertTrue(w.save.isEnabled())
        self.assertEqual(ui.prefs.load(), config)
        w.save.click()
        saved = ui.prefs.load()
        self.assertTrue(saved["online"])
        self.assertTrue(saved["servers"][0]["live"])
        self.assertTrue(saved["servers"][0]["confirmed"])
        self.assertEqual(saved["servers"][0]["key"], config["servers"][0]["key"])

    def test_reopen_settings(self):
        w = self.dialog()
        self.sharing_page(w)
        w.online.click()
        self.advance_to(w, w.STARTUP)
        w.daily.click()
        self.complete(w)
        pending = ui.prefs.read(self.home / "setup-pending.json")
        pending.pop("game_data")
        ui.prefs.write(ui.prefs.CONFIG, pending)
        reopened = self.dialog(setup=False)
        self.assertTrue(reopened.save.isEnabled())
        self.assertFalse(reopened.online.isChecked())
        self.assertFalse(reopened.daily.isChecked())
        self.assertTrue(reopened.matches.isVisible())
        self.assertTrue(reopened.uninstall_button.isVisible())
        reopened.tabs.setCurrentIndex(1)
        self.assertTrue(reopened.preferences.isVisible())
        self.assertTrue(reopened.uninstall_button.isVisible())
        self.assertTrue(reopened.quit_button.isVisible())
        reopened.preview_report()
        self.assertTrue(reopened.report.parentWidget().isVisible())
        reopened.startup.click()
        reopened.tabs.setCurrentIndex(0)
        self.assertTrue(reopened.matches.isVisible())
        self.assertFalse(reopened.preferences.isVisible())
        reopened.save.click()
        saved = ui.prefs.load()
        self.assertFalse(saved["startup"])
        self.assertFalse(saved["daily"])
        self.assertEqual(saved["servers"], pending["servers"])
