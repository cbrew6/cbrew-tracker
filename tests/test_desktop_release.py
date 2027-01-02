"""Offline upgrade, recovery and consent tests. No actual startup entries or remote calls."""
import copy
from io import BytesIO
import json
import os
import plistlib
import subprocess
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "analysis"))
import deploy
import healthcheck
import modinstall
import preferences as prefs
import submit
import watch
from ingest import ingest
from examples import receiver


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # macOS /var is a symlink. Use a real path for the battle log containment check.
        base = Path(temp.name).resolve()
        self.home = home = base / "tracker"
        home.mkdir()
        self.data = base / "Game_Data"
        self.managed = self.data / "Managed"
        self.managed.mkdir(parents=True)
        self.sa = self.data / "ScriptingAssemblies.json"
        self.ri = self.data / "RuntimeInitializeOnLoads.json"
        self.sa.write_text('{"names":["Game.dll","PtcglTracker.dll"],"types":[16,16]}')
        self.ri.write_text('{"root":[{"assemblyName":"PtcglTracker"}]}')
        (self.managed / "PtcglTracker.dll").write_bytes(b"old")
        (self.managed / "Game.dll").write_bytes(b"game")
        for module, changes in (
            (deploy, dict(HOME=home, BIN=home / "bin", PENDING=home / "setup-pending.json")),
            (modinstall, dict(DATA=str(home), STASH=str(home / "mod"), LOCK=str(home / "lock"),
                              RECEIPT=str(home / "install.json"))),
            (healthcheck, dict(RECEIPT=str(home / "install.json"), TRACKER_LOG=str(home / "tracker.log"))),
            (prefs, dict(HOME=home, CONFIG=home / "preferences.json", LEGACY=home / "submit.json",
                         LEASE=home / "capture.txt")),
            (submit, dict(HOME=home, DB=home / "matches.sqlite"))):
            mocks = patch.multiple(module, **changes)
            mocks.start()
            self.addCleanup(mocks.stop)
        running = patch.object(modinstall, "game_running", return_value=False)
        self.running = running.start()
        self.addCleanup(running.stop)
        networking = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("real network"))
        networking.start()
        self.addCleanup(networking.stop)

    def config(self):
        c = prefs.draft()
        c["terms"] = prefs.TERMS
        c["daily"] = False
        c["servers"][0]["confirmed"] = True
        c["servers"].append(dict(url="https://example.org/send", enabled=True,
                                 share=["result", "elo"], confirmed=False))
        return prefs.prepare(c, None)

    def test_upgrade_repair_uninstall(self):
        prefs.write(prefs.LEGACY, dict(enabled=False, endpoint="https://example.org/send"))
        prefs.write(self.home / "install.json", {"game_data": str(self.data)})
        (self.home / "events.jsonl").write_bytes(b"history")
        (self.home / "tracker-alert.html").write_bytes(b"old alert")
        (self.home / "submitted.json").write_bytes(b"fingerprints")
        draft = prefs.draft()
        self.assertFalse(draft["online"])
        self.assertEqual(draft["servers"][0]["url"], "https://example.org/send")
        draft["terms"] = prefs.TERMS
        choices = prefs.prepare(draft, None)
        for _ in range(2):
            prefs.write(deploy.PENDING, choices)
            deploy.install(str(self.data), ROOT / "mod" / "dist")
            self.assertTrue(healthcheck.check()["ok"])
            self.assertEqual(prefs.load(), choices)
            self.assertFalse((self.managed / "PtcglTracker.dll").exists())
            self.assertFalse((self.home / "tracker-alert.html").exists())
            self.assertTrue((deploy.BIN / "desktop.py").exists())
        self.sa.write_text('{"names":["Game.dll"],"types":[16]}')
        self.ri.write_text('{"root":[]}')
        (self.managed / "CbrewTracker.dll").unlink()
        self.assertFalse(healthcheck.check()["ok"])
        self.assertEqual(watch.check_install(0)[1:], (False, 0))
        self.assertTrue(healthcheck.check()["ok"])
        self.assertEqual(prefs.load(), choices)
        (deploy.BIN / "keep.me").write_text("unrelated")
        modinstall.remove(str(self.data), ["0Harmony", "CbrewTracker"])
        deploy.uninstall()
        self.assertEqual((self.managed / "Game.dll").read_bytes(), b"game")
        self.assertFalse((self.managed / "CbrewTracker.dll").exists())
        self.assertTrue((deploy.BIN / "keep.me").exists())
        self.assertEqual((self.home / "events.jsonl").read_bytes(), b"history")
        self.assertEqual((self.home / "submitted.json").read_bytes(), b"fingerprints")

    def test_legacy_identity_survives_offline_upgrade_and_later_opt_in(self):
        key = "ab" * 32
        prefs.write(prefs.LEGACY, dict(key=key, endpoint="https://DIALGA.org:443/tracker/submit.php",
                                      enabled=True))
        c = prefs.draft()
        c["terms"] = prefs.TERMS
        self.assertFalse(c["online"])
        c["servers"].insert(0, dict(url="https://example.org/send", enabled=True,
                                    share=["result"], confirmed=False))
        prefs.write(deploy.PENDING, prefs.prepare(c, None))
        deploy.install(str(self.data), ROOT / "mod" / "dist")
        installed = prefs.load()
        self.assertFalse(installed["online"])
        self.assertFalse(prefs.read(prefs.LEGACY)["enabled"])
        other, dialga = installed["servers"]
        self.assertNotEqual(other["key"], key)
        self.assertEqual(dialga["key"], key)
        self.assertEqual(dialga["share"], list(prefs.FIELDS))
        self.assertFalse(dialga["confirmed"])
        installed["online"] = True
        dialga["share"] = ["result"]
        with patch.object(prefs, "now", return_value="2099-01-01T00:00:00.000Z"):
            prefs.prepare(installed, prefs.load())
        self.assertEqual(dialga["since"], "2099-01-01T00:00:00.000Z")
        self.assertEqual(dialga["key"], key)
        self.assertEqual(other["key"], prefs.load()["servers"][0]["key"])
        def check_request(request, timeout):
            self.assertEqual(request.get_header("X-tracker-key"), key)
            self.assertEqual(request.full_url, prefs.DEFAULT)
            response = BytesIO(b'{"ok":true,"accepted":1}')
            response.status = 200
            return response
        with patch.object(submit.urllib.request, "build_opener", return_value=SimpleNamespace(open=check_request)):
            self.assertTrue(submit.post(dialga["url"], dialga["key"], [dict(match_id="test", result="win")]))
        prefs.write(prefs.CONFIG, installed)
        self.assertEqual(prefs.prepare(prefs.draft(), prefs.load()), installed)
        dialga["url"] = "https://dialga.org/another-path"
        prefs.prepare(installed, prefs.load())
        self.assertNotEqual(dialga["key"], key)

    def test_legacy_id_never_moves_to_another_recipient(self):
        key = "cd" * 32
        for old, url in ((dict(key=key, endpoint="https://example.org/send"), prefs.DEFAULT),
                         (dict(key=key, endpoint="http://dialga.org/tracker/submit.php"), prefs.DEFAULT),
                         (dict(key=key), "https://example.org/send")):
            prefs.write(prefs.LEGACY, old)
            c = prefs.draft()
            c["terms"] = prefs.TERMS
            c["servers"][0]["url"] = url
            self.assertNotEqual(prefs.prepare(c, None)["servers"][0]["key"], key)

    def test_in_app_removal_without_download(self):
        self.sa.write_text('{"names":["Game.dll"],"types":[16]}')
        self.ri.write_text('{"root":[]}')
        choices = self.config()
        prefs.write(deploy.PENDING, choices)
        deploy.install(str(self.data), ROOT / "mod" / "dist")
        self.assertFalse((self.managed / "PtcglTracker.dll").exists())
        for name in ("deploy.py", "windows-common.ps1", "install-watcher-windows.ps1"):
            self.assertTrue((deploy.BIN / name).is_file())
        self.running.return_value = True
        with patch.object(deploy, "unregister_login") as unregister:
            with self.assertRaises(modinstall.RepairDeferred):
                deploy.remove_installed(str(self.data))
            with self.assertRaises(RuntimeError):
                deploy.remove_installed(str(self.data), missing=True)
            with self.assertRaises(RuntimeError):
                deploy.remove_installed(str(self.home))
            unregister.assert_not_called()
            self.running.return_value = False
            deploy.remove_installed(str(self.data))
            unregister.assert_called_once()
        self.assertEqual(json.loads(self.sa.read_text())["names"], ["Game.dll"])
        self.assertEqual(json.loads(self.ri.read_text())["root"], [])
        self.assertFalse((self.managed / "CbrewTracker.dll").exists())
        self.assertFalse(deploy.BIN.exists())
        self.assertEqual(prefs.load(), choices)

    def test_remove_after_game_already_uninstalled(self):
        prefs.write(deploy.PENDING, self.config())
        deploy.install(str(self.data), ROOT / "mod" / "dist")
        moved = self.home.parent / "moved"
        self.data.rename(moved)
        with patch.object(deploy, "unregister_login") as unregister:
            deploy.remove_installed(str(self.data), missing=True)
            unregister.assert_called_once()
        self.assertFalse(deploy.BIN.exists())
        self.assertTrue((moved / "Managed" / "CbrewTracker.dll").exists())

    def test_mac_login_and_relauncher_cleanup(self):
        plist = self.home.parent / "Library" / "LaunchAgents" / (deploy.MAC_LABEL + ".plist")
        plist.parent.mkdir(parents=True)
        app = self.home / "cbrew Tracker.app" / "Contents"
        main = app / "MacOS" / "relaunch"
        main.parent.mkdir(parents=True)
        main.write_text("original")
        info = app / "Info.plist"
        with patch.object(sys, "platform", "darwin"):
            plist.write_bytes(plistlib.dumps({"Label": deploy.MAC_LABEL, "ProgramArguments": ["other"]}))
            info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "other"}))
            with self.assertRaises(RuntimeError):
                deploy.unregister_login()
            deploy.remove_mac_relauncher()
            self.assertTrue(main.is_file() and plist.is_file())
            plist.write_bytes(plistlib.dumps({"Label": deploy.MAC_LABEL,
                               "ProgramArguments": ["python", str(deploy.BIN / "watch.py")]}))
            info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.cbrew.tracker.relauncher"}))
            deploy.unregister_login()
            deploy.remove_mac_relauncher()
            self.assertFalse(plist.exists())
            self.assertFalse(app.parent.exists())

    def test_malformed_manifest_and_open_game(self):
        self.running.return_value = True
        with self.assertRaises(modinstall.RepairDeferred):
            modinstall.apply(str(self.data), str(ROOT / "mod" / "dist"))
        self.running.return_value = False
        self.ri.write_text("{")
        with self.assertRaises(ValueError):
            modinstall.apply(str(self.data), str(ROOT / "mod" / "dist"))
        self.assertFalse((self.managed / "CbrewTracker.dll").exists())
        self.assertTrue((self.managed / "PtcglTracker.dll").exists())

    def test_rollback_on_signing_failure(self):
        prefs.write(deploy.PENDING, self.config())
        previous = self.sa.read_bytes(), self.ri.read_bytes()
        with patch.object(modinstall, "reseal", side_effect=RuntimeError("signing")):
            with self.assertRaises(RuntimeError):
                deploy.install(str(self.data), ROOT / "mod" / "dist")
        self.assertEqual(previous, (self.sa.read_bytes(), self.ri.read_bytes()))
        self.assertEqual((self.managed / "PtcglTracker.dll").read_bytes(), b"old")
        self.assertFalse(prefs.CONFIG.exists())
        self.assertFalse((self.managed / "CbrewTracker.dll").exists())

    def test_mac_bundle_rollback_and_preserved_entitlements(self):
        contents = self.home.parent / "Fixture.app" / "Contents"
        data = contents / "Resources" / "Data"
        data.parent.mkdir(parents=True)
        self.data.rename(data)
        exe = contents / "MacOS" / "Game"
        seal = contents / "_CodeSignature" / "CodeResources"
        for path in (exe, seal):
            path.parent.mkdir()
            path.write_bytes(b"original")
        (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Game"}))
        (data / "Managed" / "TPCI.RainierClient.dll").write_bytes(b"fixture")
        entitlements = {"com.apple.security.cs.allow-jit": True}

        def codesign(args, **kwargs):
            self.assertEqual(args[0], "codesign")
            if "-d" in args:
                return subprocess.CompletedProcess(args, 0, stdout=plistlib.dumps(entitlements))
            if "--sign" in args:
                path = Path(args[args.index("--entitlements") + 1])
                self.assertEqual(plistlib.loads(path.read_bytes()), entitlements)
                exe.write_bytes(b"changed")
                seal.write_bytes(b"changed")
                return subprocess.CompletedProcess(args, 0)
            self.assertIn("--verify", args)
            return subprocess.CompletedProcess(args, 1, stderr="invalid signature")

        with patch.object(modinstall.subprocess, "run", side_effect=codesign):
            with self.assertRaisesRegex(RuntimeError, "does not verify"):
                modinstall.apply(str(data), str(ROOT / "mod" / "dist"))
        self.assertEqual(exe.read_bytes(), b"original")
        self.assertEqual(seal.read_bytes(), b"original")
        self.assertFalse((self.home / "entitlements.plist").exists())
        self.assertEqual((data / "Managed" / "PtcglTracker.dll").read_bytes(), b"old")
        with patch.object(modinstall.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as sign:
            with self.assertRaisesRegex(RuntimeError, "entitlements"):
                modinstall.apply(str(data), str(ROOT / "mod" / "dist"))
            self.assertEqual(sign.call_count, 1)

    def test_other_harmony_is_untouched(self):
        dll = self.managed / "0Harmony.dll"
        dll.write_bytes(b"someone else's build")
        with self.assertRaisesRegex(ValueError, "Harmony"):
            modinstall.apply(str(self.data), str(ROOT / "mod" / "dist"))
        modinstall.remove(str(self.data), ["CbrewTracker", "0Harmony"])
        self.assertEqual(dll.read_bytes(), b"someone else's build")

    def test_data_rules(self):
        cfg = self.config()
        server = cfg["servers"][0]
        self.assertNotEqual(server["key"], cfg["servers"][1]["key"])
        for change in (dict(confirmed=False), dict(share=["log"]), dict(enabled="false"),
                       dict(url="http://example.org"), dict(url=cfg["servers"][1]["url"])):
            broken = copy.deepcopy(cfg)
            broken["servers"][0].update(change)
            prefs.write(prefs.CONFIG, broken)
            self.assertIsNone(prefs.load())
        prefs.CONFIG.write_text("{")
        self.assertIsNone(prefs.load())
        self.assertFalse(prefs.draft()["online"])
        self.assertEqual(submit.send(), 0)

    def test_upload_isolation_and_retries(self):
        c = self.config()
        prefs.write(prefs.CONFIG, c)
        prefs.capture(c)
        logs = self.home / "battlelogs"
        logs.mkdir()
        (logs / "one.txt").write_text("private draws")
        db = sqlite3.connect(submit.DB)
        db.executescript(ingest.SCHEMA)
        for mid, when, end, hidden, profile in [
                ("one", "2099", "2099", 0, "me"), ("hidden", "2099", "2099", 1, "me"),
                ("old", "2000", "2000", 0, "me"), ("live", "2099", None, 0, "me"),
                ("other", "2100", "2100", 0, "other")]:
            db.execute("""INSERT INTO matches (match_id,started_at,ended_at,hidden,schema_version,
                my_id_hash,my_elo,opponent_elo,my_decklist,battle_log,result,opponent_display_name)
                VALUES (?,?,?,?,2,?,1600,1700,'private','one.txt','win','other user')""",
                       (mid, when, end, hidden, profile))
        db.commit()
        db.close()
        posts = {}

        def post(url, key, batch):
            posts.setdefault(url, []).append(batch[0])
            return url == prefs.DEFAULT

        with patch.object(submit, "post", side_effect=post):
            self.assertEqual(submit.send(), 1)
            self.assertEqual(submit.send(), 1)
            self.assertEqual(len(posts[prefs.DEFAULT]), 1)
            self.assertEqual(posts[prefs.DEFAULT][0]["battle_log"], "private draws")
            self.assertNotIn("opponent_display_name", posts[prefs.DEFAULT][0])
            self.assertEqual(posts["https://example.org/send"],
                             [dict(match_id="one", result="win", my_elo=1600, opponent_elo=1700)] * 2)
            c["online"] = False
            prefs.write(prefs.CONFIG, c)
            self.assertEqual(submit.send(), 0)
            self.assertEqual(len(posts["https://example.org/send"]), 2)

    def test_live_match_start_finish_and_retries(self):
        c = self.config()
        server, other = c["servers"]
        server["live"] = True
        prefs.write(prefs.CONFIG, c)
        prefs.capture(c)
        db = sqlite3.connect(submit.DB)
        self.addCleanup(db.close)
        db.executescript(ingest.SCHEMA)
        start = "2099-01-01T10:00:00.000Z"
        end = "2099-01-01T10:12:00.000Z"
        db.executemany("""INSERT INTO matches (match_id,started_at,hidden,schema_version,
            my_id_hash,my_elo,opponent_elo,my_decklist,my_display_name)
            VALUES (?,?,?,2,?,1600,1700,'cards','private')""",
            [("old", "2000", 0, "me"), ("one", start, 0, "me"),
             ("hidden", start, 1, "me"), ("other", "2100", 0, "other")])
        db.commit()
        attempts = iter([False, True, False, True])
        def respond(url, key, batch):
            return next(attempts) if url == prefs.DEFAULT else True

        with patch.object(submit, "post", side_effect=respond) as post:
            self.assertEqual(submit.send(), 1)
            self.assertEqual(submit.send(), 0)
            self.assertEqual(submit.send(), 0)
            self.assertEqual(post.call_count, 2)
            for call in post.call_args_list:
                self.assertEqual(call.args, (prefs.DEFAULT, server["key"],
                                             [dict(match_id="one", schema_version=2, started_at=start, my_elo=1600,
                                                   opponent_elo=1700, my_decklist="cards", my_display_name="private")]))
            db.execute("UPDATE matches SET ended_at=?,result='win' WHERE match_id='one'", (end,))
            db.commit()
            self.assertEqual(submit.send(), 1)
            self.assertEqual(submit.send(), 0)
            self.assertEqual(submit.send(), 0)
            final = [c.args[2][0] for c in post.call_args_list[2:] if c.args[0] == prefs.DEFAULT]
            self.assertEqual(final, [dict(match_id="one", schema_version=2, started_at=start, ended_at=end,
                                          result="win", my_elo=1600, opponent_elo=1700,
                                          my_decklist="cards", my_display_name="private")] * 2)
            self.assertEqual([c.args[2][0] for c in post.call_args_list if c.args[0] == other["url"]],
                             [dict(match_id="one", result="win", my_elo=1600, opponent_elo=1700)])

    def test_live_each_field_independently_and_without_available_ratings(self):
        c = self.config()
        expected = {
            "decklist": {"my_decklist": "cards"},
            "deckinfo": {"my_deck": "Sample", "my_deck_wins": 0},
            "elo": {"my_elo": 1500, "opponent_elo": 1580},
            "result": {},
        }
        c["servers"] = [dict(url=prefs.DEFAULT if key == "decklist" else f"https://example.org/{key}",
                             enabled=True, live=True, share=[key], confirmed=False)
                        for key in expected]
        prefs.write(prefs.CONFIG, prefs.prepare(c, None))
        prefs.capture(c)
        db = sqlite3.connect(submit.DB)
        self.addCleanup(db.close)
        db.executescript(ingest.SCHEMA)
        db.executemany("""INSERT INTO matches (match_id, started_at, schema_version, my_id_hash,
            my_elo, opponent_elo, my_deck, my_deck_wins, my_decklist, my_display_name, opponent_display_name,
            gameplay_type, game_mode)
            VALUES (?, '2099', 2, 'me', ?, ?, 'Sample', 0, 'cards', 'Player', 'Rival', ?, ?)""",
            [("rated", 1500, 1580, "Ranked", "Standard"), ("unrated", None, None, "Casual", "Expanded")])
        db.commit()
        with patch.object(submit, "post", return_value=True) as post:
            self.assertEqual(submit.send(), 0)
            self.assertEqual(post.call_count, 6)
            db.execute("UPDATE matches SET ended_at='2100', duration_ms=30000, result='loss', battle_log='private.txt'")
            db.commit()
            self.assertEqual(submit.send(), 0)
            self.assertEqual(submit.send(), 0)
            self.assertEqual(post.call_count, 12)
            for server in c["servers"]:
                field = server["share"][0]
                for mid in ("rated", "unrated"):
                    snapshots = [call.args[2][0] for call in post.call_args_list
                                 if call.args[1] == server["key"] and call.args[2][0]["match_id"] == mid]
                    if field == "result":
                        self.assertEqual(snapshots, [])
                        continue
                    first = dict(match_id=mid, schema_version=2, started_at="2099", my_display_name="Player",
                                 opponent_display_name="Rival",
                                 gameplay_type="Ranked" if mid == "rated" else "Casual",
                                 game_mode="Standard" if mid == "rated" else "Expanded")
                    if field != "elo" or mid == "rated":
                        first.update(expected[field])
                    final = dict(first, ended_at="2100", duration_ms=30000)
                    self.assertEqual(snapshots, [first, final])

    def test_friend_loss_keeps_seat_stats_and_log_permissions(self):
        events = self.home / "events.jsonl"
        logs = self.home / "battlelogs"
        logs.mkdir()
        log = logs / "friend.txt"
        log.write_text("Rival decided to go first.\nRival's Turn\nPlayer's Turn\nPlayer played Card.\n")
        start = dict(match_id="friend", schema_version=2, event_type="match_start",
                     timestamp="2099-01-01T10:00:00Z", gameplay_type="Friend", game_mode="Standard",
                     my_display_name="Player", opponent_display_name="Rival", client_version="1.45.1",
                     capture_method="mod")
        end = dict(match_id="friend", schema_version=2, event_type="match_end",
                   timestamp="2099-01-01T10:01:00Z", abbreviated=False, result="loss",
                   end_reason="match_results_defeat_reason_concede", battle_log=str(log),
                   my_damage_dealt=0, opponent_damage_dealt=120, my_coin_flips_won=0,
                   opponent_coin_flips_won=1, my_mvp_card="mine", opponent_mvp_card="theirs")
        events.write_text(json.dumps(start) + "\n" + json.dumps(end) + "\n")
        ingest.ingest(str(events), str(submit.DB))
        db = sqlite3.connect(submit.DB)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM matches").fetchone()
        basic = submit.project(row, ["result", "elo"], live=True)
        self.assertEqual(basic["gameplay_type"], "Friend")
        self.assertEqual(basic["end_reason"], end["end_reason"])
        self.assertNotIn("battle_log", basic)
        self.assertFalse(set(submit.BATTLE_STATS).intersection(basic))
        full = submit.project(row, ["result", "log"], live=True)
        self.assertEqual(full, dict(basic, battle_log=log.read_text(), turns=2, went_first=0,
                                    prizes_taken=0, opponent_prizes_taken=0, cards_played=1, knockouts=0,
                                    shape_source="battle log", my_damage_dealt=0, opponent_damage_dealt=120,
                                    my_coin_flips_won=0, opponent_coin_flips_won=1,
                                    my_mvp_card="mine", opponent_mvp_card="theirs"))

    def test_timer_fallback_and_paired_points(self):
        start, end = "2099-01-01T23:57:44.016Z", "2099-01-02T00:09:32.876Z"
        self.assertEqual(ingest.elapsed_ms(start, end), 708860)
        self.assertIsNone(ingest.elapsed_ms(end, start))
        self.assertIsNone(ingest.elapsed_ms(None, end))
        self.assertIsNone(ingest.elapsed_ms("broken", end))
        events = self.home / "events.jsonl"
        rows = []
        for mid, ms in (("timer", 680000), ("fallback", None)):
            rows.append(dict(match_id=mid, schema_version=2, event_type="match_start",
                             timestamp=start, my_exp=70, opponent_exp=88))
            rows.append(dict(match_id=mid, schema_version=2, event_type="match_end",
                             timestamp=end, duration_ms=ms))
        events.write_text("".join(json.dumps(r) + "\n" for r in rows))
        ingest.ingest(str(events), str(submit.DB))
        db = sqlite3.connect(submit.DB)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        for row in db.execute("SELECT * FROM matches"):
            mid = row["match_id"]
            self.assertEqual(row["duration_ms"], 680000 if mid == "timer" else 708860)
            self.assertEqual(submit.project(row, ["elo"]), dict(match_id=mid, my_exp=70, opponent_exp=88))
            self.assertEqual(submit.project(row, ["result"]), {})
            self.assertEqual(submit.project(dict(row, opponent_exp=0), ["elo"]), {})
            self.assertEqual(submit.project(dict(row, my_elo=1500, opponent_elo=1550), ["elo"]),
                             dict(match_id=mid, my_elo=1500, opponent_elo=1550))

    def test_live_review_and_revocation(self):
        previous = self.config()
        previous["servers"] = previous["servers"][:1]
        c = copy.deepcopy(previous)
        c["servers"][0]["live"] = True
        with patch.object(prefs, "now", return_value="2098-01-01T00:00:00.000Z"):
            prefs.prepare(c, previous)
        self.assertEqual(c["servers"][0]["since"], "2098-01-01T00:00:00.000Z")
        self.assertEqual(c["servers"][0]["key"], previous["servers"][0]["key"])
        prefs.write(prefs.CONFIG, c)
        prefs.capture(c)
        db = sqlite3.connect(submit.DB)
        self.addCleanup(db.close)
        db.executescript(ingest.SCHEMA)
        db.execute("""INSERT INTO matches (match_id, started_at, schema_version, my_id_hash)
                      VALUES ('live','2099',2,'me')""")
        db.commit()
        with patch.object(submit, "post", return_value=True) as post:
            self.assertEqual(submit.send(), 0)
            self.assertEqual(post.call_count, 1)
            c["online"] = False
            prefs.write(prefs.CONFIG, c)
            db.execute("UPDATE matches SET ended_at='2100',result='win'")
            db.commit()
            self.assertEqual(submit.send(), 0)
            self.assertEqual(post.call_count, 1)

    def test_split_event(self):
        f = self.home / "events.jsonl"
        f.write_bytes(b'{"event_type":"match')
        events, offset = watch.new_events(f, 0)
        self.assertEqual((events, offset), ([], 0))
        with f.open("ab") as out:
            out.write(b'_end"}\n')
        self.assertEqual(watch.new_events(f, offset)[0], [{"event_type": "match_end"}])

    def test_dialga_receipt_must_cover_requested_match(self):
        for reply, delivered in [
                (dict(ok=True, projected=1, skipped=0), True),
                (dict(ok=True, projected=1, skipped=0, duplicate=True), True),
                (dict(ok=True, projected=0, skipped=1), False),
                (dict(ok=True, projected=0), False),
                (dict(ok=True, accepted=1, projected=0), False),
                (dict(ok=True, accepted=1), True)]:
            response = BytesIO(json.dumps(reply).encode())
            response.status = 200
            with self.subTest(reply=reply), patch.object(submit.urllib.request, "build_opener") as opener:
                opener.return_value.open.return_value = response
                self.assertEqual(submit.post(prefs.DEFAULT, "a"*64, [{"match_id": "demo"}]), delivered)

    def test_receiver_with_reduced_payload(self):
        # Send the client's real request directly into the sample HTTP handler in memory.
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(receiver.SCHEMA)
        server = self.config()["servers"][0]
        match = {"match_id": "example", "my_elo": 1580, "opponent_elo": 1600}

        def receive(request, timeout):
            data = request.data
            payload = json.loads(data)
            self.assertEqual(set(payload), {"client", "payload_version", "matches"})
            self.assertEqual(payload["matches"], [match])
            stream = BytesIO()
            stream.status = 200
            handler = object.__new__(receiver.Receiver)
            handler.db = db
            handler.rfile = BytesIO(data)
            handler.headers = {"X-Tracker-Key": request.get_header("X-tracker-key"),
                               "Content-Length": str(len(data))}
            def reply(status, body):
                stream.status = status
                stream.write(json.dumps(body).encode())
                stream.seek(0)
            handler.reply = reply
            handler.do_POST()
            return stream

        with patch.object(submit.urllib.request, "build_opener", return_value=SimpleNamespace(open=receive)):
            for _ in range(2):
                self.assertTrue(submit.post(server["url"], server["key"], [match]))
        self.assertEqual(db.execute("SELECT count(*) FROM matches").fetchone(), (1,))

    def test_stale_capture_and_revocation(self):
        config = self.config()
        prefs.capture(config)
        os.utime(prefs.LEASE, (1, 1))
        self.assertFalse(prefs.active())
        prefs.capture(config)
        self.assertTrue(prefs.active())
        stamp = prefs.LEASE.stat().st_mtime
        for age, active in ((-0.000001, True), (-10, False), (89, True), (90, False)):
            with patch.object(prefs.time, "time", return_value=stamp + age):
                self.assertEqual(prefs.active(), active)
        with patch.object(prefs, "now", return_value="2099-01-01T00:00:00.000Z"):
            changed = copy.deepcopy(config)
            changed["servers"][1]["share"] = ["result"]
            prefs.prepare(changed, config)
            self.assertEqual(config["servers"][0], changed["servers"][0])
            self.assertNotEqual(config["servers"][1]["since"], changed["servers"][1]["since"])
            changed["paused"] = True
            prefs.capture(changed)
            self.assertFalse(prefs.LEASE.exists())

    def test_log_needs_result_and_elo_needs_pair(self):
        row = dict(my_elo=1500, opponent_elo=None, battle_log="private.txt", result=None, match_id="a")
        self.assertEqual(submit.project(row, ["elo", "log", "result"]), {})
        row["result"] = "loss"
        self.assertEqual(submit.project(row, ["elo", "result"]), dict(match_id="a", result="loss"))
