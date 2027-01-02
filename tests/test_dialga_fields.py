"""Compare the sender to Dialga and exercise late rank delivery without a network."""
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "analysis")]
import preferences as prefs
import submit
from ingest import ingest


class DialgaFields(unittest.TestCase):
    def test_receiver_fields(self):
        server = Path(os.environ.get("DIALGA_SERVER", ROOT.parent / "ptcgl-tracker-server"))
        source = server / "public_html/tracker/projection.php"
        if not source.exists() and "DIALGA_SERVER" not in os.environ:
            self.skipTest("Set DIALGA_SERVER to the local Dialga checkout")
        columns = source.read_text(encoding="utf-8").split("const PROJECTION_COLUMNS = [", 1)[1].split("];", 1)[0]
        kinds = dict(re.findall(r"'(\w+)'\s*=>\s*'(\w+)'", columns))
        # Hidden matches stay local. Opponent decks come from paired uploads.
        excluded = {"hidden", "hidden_at", "hidden_reason", "opponent_deck", "opponent_decklist",
                    "opponent_deck_source", "opponent_deck_iterations", "opponent_deck_wins",
                    "opponent_deck_losses", "consecutive_wins"}
        expected = {k for k, kind in kinds.items() if kind != "ignored"} - excluded
        with sqlite3.connect(":memory:") as db:
            db.executescript(ingest.SCHEMA)
            row = {col[1]: 1 for col in db.execute("PRAGMA table_info(matches)")}
        db.close()
        row.update(match_id="test", schema_version=2, result="win", consecutive_wins=4)
        with tempfile.TemporaryDirectory() as tmp, patch.object(submit, "HOME", Path(tmp).resolve()):
            folder = submit.HOME / "battlelogs"
            folder.mkdir()
            (folder / "test.txt").write_text("test")
            match = submit.project(row, prefs.FIELDS, live=True)
            fallback = submit.project(dict(row, my_elo=0), prefs.FIELDS, live=True)
        self.assertEqual(set(match) | set(fallback), expected | {"match_id"})

    def test_one_rating_type_per_match(self):
        row = dict(my_elo=1500, opponent_elo=1600, my_exp=10, opponent_exp=15,
                   my_elo_after=1510, my_exp_after=0, exp_delta=-10, consecutive_wins=2)
        self.assertEqual(submit.ratings(row, False), dict(my_elo=1500, opponent_elo=1600))
        self.assertEqual(submit.ratings(row, True), dict(my_elo=1500, opponent_elo=1600, my_elo_after=1510))
        for invalid in (None, 0, -1):
            self.assertEqual(submit.ratings(dict(row, my_elo_after=invalid), True),
                             dict(my_elo=1500, opponent_elo=1600))
            for key in ("my_elo", "opponent_elo"):
                fallback = dict(row, **{key: invalid})
                self.assertEqual(submit.ratings(fallback, False), dict(my_exp=10, opponent_exp=15))
                self.assertEqual(submit.ratings(fallback, True),
                                 dict(my_exp=10, opponent_exp=15, my_exp_after=0, exp_delta=-10))
                for points in ("my_exp", "opponent_exp"):
                    self.assertEqual(submit.ratings(dict(fallback, **{points: invalid}), True), {})

    def test_ranked_zero_points(self):
        for mine, theirs in ((0, 255), (255, 0), (0, 0)):
            row = dict(gameplay_type="Ranked", my_elo=0, opponent_elo=0,
                       my_exp=mine, opponent_exp=theirs)
            self.assertEqual(submit.ratings(row, False), dict(my_exp=mine, opponent_exp=theirs))
            self.assertEqual(submit.ratings(dict(row, my_elo=1510, opponent_elo=1500), True),
                             dict(my_elo=1510, opponent_elo=1500))
            for invalid in (None, -1):
                self.assertEqual(submit.ratings(dict(row, my_exp=invalid), True), {})
                self.assertEqual(submit.ratings(dict(row, opponent_exp=invalid), True), {})

    def test_rank_after_acknowledgement(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            with patch.multiple(prefs, HOME=home, CONFIG=home / "preferences.json",
                                LEASE=home / "capture.txt", LEGACY=home / "submit.json"), \
                    patch.multiple(submit, HOME=home, DB=home / "matches.sqlite"), \
                    patch.object(submit, "post", side_effect=[True, True, False, True]) as post:
                config = dict(prefs.setup_draft(), terms=prefs.TERMS)
                prefs.write(prefs.CONFIG, prefs.review(config, None))
                prefs.capture(config)
                events = home / "events.jsonl"

                def record(kind, time, **data):
                    with events.open("a") as stream:
                        stream.write(json.dumps(dict(event_type=kind, schema_version=2, match_id="late",
                                                     timestamp="2099-01-01T10:" + time + ".000Z", **data)) + "\n")
                    ingest.ingest(str(events), str(submit.DB))

                record("match_start", "00:00", my_id_hash="local", gameplay_type="Ranked",
                       my_display_name="Player", i_am_player1=False, my_elo=1500, opponent_elo=0,
                       my_exp=0, opponent_exp=255)
                self.assertEqual(submit.send(), 0)
                opening = post.call_args.args[2][0]
                self.assertEqual((opening["my_exp"], opening["opponent_exp"]), (0, 255))
                self.assertNotIn("my_elo", opening)
                self.assertNotIn("opponent_elo", opening)
                record("match_end", "10:00", abbreviated=True)
                self.assertEqual(submit.send(), 0)
                first = post.call_args.args[2][0]
                self.assertNotIn("my_elo", first)
                self.assertNotIn("opponent_elo", first)
                self.assertEqual((first["my_exp"], first["opponent_exp"]), (0, 255))
                self.assertEqual(first["abbreviated"], 1)
                self.assertNotIn("result", first)
                record("season_rank", "10:01", elo=1500, exp=10, previous_match_exp_delta=10, consecutive_wins=4)
                self.assertEqual(submit.send(), 1)
                self.assertEqual(submit.send(), 0)
                self.assertEqual(submit.send(), 0)
                self.assertEqual(post.call_count, 4)
                for call in post.call_args_list[2:]:
                    self.assertEqual(call.args[2], [dict(first, my_exp_after=10, exp_delta=10)])
