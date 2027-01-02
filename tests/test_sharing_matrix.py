"""Exhaustive, offline Record / Share tests. Never use the player's profile."""
from contextlib import ExitStack
from io import BytesIO
from itertools import product
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "analysis")]
import preferences as prefs
import submit
from ingest import ingest
from examples import receiver


FIELDS = ("result", "elo", "log", "decklist", "deckinfo")
GROUPS = (("log",), ("elo",), ("decklist", "deckinfo"))
START = "2099-01-01T10:00:00.000Z"
END = "2099-01-01T10:10:00.000Z"
CARDS = '[["sample","Sample card",60,"Item"]]'
LOG = "Synthetic battle log\nTest player drew a card."
NAMES = dict(my_display_name="Test player", opponent_display_name="Test rival")
CLIENT = dict(client_version="1.45.1", capture_method="mod")
QUEUE = dict(gameplay_type="Ranked", game_mode="Standard", schema_version=2,
             my_name_source="mod", i_am_player1=0, season_id=55, **CLIENT)
STANDINGS = dict(my_elo_after=1510, my_exp_after=0, exp_delta=-10)
REASON = "match_results_victory_reason_opponent_concede"
STATS = dict(turns=5, went_first=0, prizes_taken=2, opponent_prizes_taken=0, cards_played=9,
             knockouts=1, shape_source="battle log", my_damage_dealt=200, opponent_damage_dealt=0,
             my_coin_flips_won=0, opponent_coin_flips_won=2, my_mvp_card="abc_1", opponent_mvp_card="xyz_2")
DECK = dict(my_deck="Test deck", my_deck_wins=0, my_deck_losses=2,
            my_deck_source="test", my_deck_iterations=3)


def expected(mid, share, finished):
    """Independent allowlist, including the metadata common to every selection."""
    match = dict(match_id=mid, started_at=START, **NAMES, **QUEUE)
    if "elo" in share:
        match.update(my_elo=1500, opponent_elo=1550)
        if finished:
            match.update(my_elo_after=1510)
    if "decklist" in share:
        match["my_decklist"] = CARDS
    if "deckinfo" in share:
        match.update(DECK)
    if finished:
        match.update(ended_at=END, duration_ms=600000)
        if "result" in share:
            match.update(result="win", end_reason=REASON, abbreviated=0)
        if "log" in share:
            match.update(battle_log=LOG, **STATS)
    return match


def cases():
    # New dialogs group both deck flags and include results automatically.
    # Keep the old five-field coverage for installed profiles awaiting review.
    for reviewed, groups in ((True, GROUPS), (False, [(k,) for k in FIELDS])):
        for states in product(range(3), repeat=len(groups)):
            # 0 off, 1 local only, 2 recorded and shared
            mid = "test-" + "".join(map(str, states))
            record = [k for group, state in zip(groups, states) if state for k in group]
            share = [k for group, state in zip(groups, states) if state == 2 for k in group]
            yield mid, reviewed, record, share


class SharingMatrix(unittest.TestCase):
    """Replace exchange in the local PHP runner to check the same wire requests."""

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        # macOS /var is a symlink. Use a real path for the battle log containment check.
        home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.multiple(prefs, HOME=home, CONFIG=home / "preferences.json",
                                           LEGACY=home / "submit.json", LEASE=home / "capture.txt"))
        stack.enter_context(patch.multiple(submit, HOME=home, DB=home / "matches.sqlite"))
        stack.enter_context(patch.object(submit.urllib.request, "build_opener",
                                         return_value=SimpleNamespace(open=self.receive)))
        stack.enter_context(patch("urllib.request.urlopen", side_effect=AssertionError("No internet")))
        self.db = sqlite3.connect(submit.DB)
        self.receiver = sqlite3.connect(":memory:", check_same_thread=False)
        stack.callback(self.db.close)
        stack.callback(self.receiver.close)
        self.db.executescript(ingest.SCHEMA)
        self.receiver.executescript(receiver.SCHEMA)
        (home / "battlelogs").mkdir()
        self.requests = []

    def exchange(self, request):
        handler = object.__new__(receiver.Receiver)
        handler.db = self.receiver
        handler.rfile = BytesIO(request.data)
        handler.headers = {"X-Tracker-Key": request.get_header("X-tracker-key"),
                           "Content-Length": str(len(request.data))}
        reply = []
        handler.reply = lambda status, body: reply.extend((status, body))
        handler.do_POST()
        return reply

    def receive(self, request, timeout):
        payload = json.loads(request.data)
        self.requests.append(payload)
        status, body = self.exchange(request)
        stream = BytesIO(json.dumps(body).encode())
        stream.status = status
        return stream

    def check_snapshot(self, payload):
        row, = self.receiver.execute("SELECT body FROM matches WHERE match_id=?",
                                     (payload["match_id"],)).fetchall()
        self.assertEqual(json.loads(row[0]), payload)

    def test_casual_zero_points(self):
        # Even a ratings-only destination needs the queue when both point totals are zero.
        config = dict(version=2, terms=prefs.TERMS, online=True, daily=False, paused=False,
                      startup=False, record=["elo"], servers=[dict(url=prefs.DEFAULT,
                      share=["elo"], enabled=True, confirmed=False)])
        prefs.write(prefs.CONFIG, prefs.review(config, None))
        prefs.capture(config)
        events = prefs.HOME / "events.jsonl"
        match = dict(match_id="casual", gameplay_type="Casual", game_mode="Standard", **NAMES, **CLIENT)
        start = dict(match, schema_version=2, event_type="match_start", timestamp=START,
                     my_id_hash="private", my_exp=0, opponent_exp=0)
        end = dict(match_id="casual", schema_version=2, event_type="match_end", timestamp=END,
                   duration_ms=600000, result="win")
        for event in (start, end):
            with events.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event) + "\n")
            ingest.ingest(str(events), str(submit.DB))
            self.assertEqual(submit.send(), 0)
            expected_match = dict(match, started_at=START, schema_version=2, my_name_source="mod")
            if event is end:
                expected_match.update(ended_at=END, duration_ms=600000, result="win")
            self.assertEqual(self.requests[-1]["matches"], [expected_match])
            self.check_snapshot(expected_match)
        self.assertEqual(len(self.requests), 2)

    def test_record_and_share(self):
        self.assertEqual(set(prefs.FIELDS), set(FIELDS))
        self.assertEqual(tuple(prefs.OPTIONS.values()), GROUPS)
        version = (ROOT / "VERSION").read_text().strip()
        totals = dict(invalid=0, local=0, shared=0)
        for mid, reviewed, record, share in cases():
            with self.subTest(case=mid, record=record, share=share):
                config = dict(version=2, terms=prefs.TERMS, online=bool(share), daily=False,
                              paused=False, startup=False, record=record, servers=[
                                  dict(url=prefs.DEFAULT, share=share, confirmed=not reviewed and "log" in share,
                                       enabled=True, live=bool(share))])
                if not reviewed and "log" in share and "result" not in share:
                    with self.assertRaises(ValueError):
                        prefs.prepare(config, None)
                    totals["invalid"] += 1
                    continue
                if reviewed:
                    # Even a stale master switch cannot enable sharing without a selection.
                    config["online"] = True
                    prefs.review(config, None)
                    self.assertEqual(config["online"], bool(share))
                    self.assertEqual(config["servers"][0]["live"], bool(share))
                    record = ["result", *record] if record else []
                    share = ["result", *share] if share else []
                    self.assertEqual(config["servers"][0]["share"], share)
                else:
                    prefs.prepare(config, None)
                prefs.write(prefs.CONFIG, config)
                prefs.capture(config)
                self.assertEqual(prefs.LEASE.read_text().split() if prefs.LEASE.exists() else [], record)
                self.requests.clear()
                # Populate even unchecked data so a sender leak fails the exact comparison.
                self.db.execute("DELETE FROM matches")
                fields = dict(match_id=mid, started_at=START, my_id_hash="private",
                              opponent_id_hash="private", my_decklist=CARDS,
                              my_elo=1500, opponent_elo=1550, my_exp=10, opponent_exp=15,
                              end_reason=REASON, abbreviated=0, **STANDINGS,
                              **NAMES, **QUEUE, **DECK, **STATS)
                self.db.execute(f"INSERT INTO matches ({','.join(fields)}) VALUES "
                                f"({','.join('?' for _ in fields)})", list(fields.values()))
                self.db.commit()
                for finished in (False, True):
                    if finished:
                        log = prefs.HOME / "battlelogs" / (mid + ".txt")
                        log.write_text(LOG, encoding="utf-8")
                        self.db.execute("UPDATE matches SET ended_at=?,duration_ms=600000,"
                                        "result='win', battle_log=?", (END, str(log)))
                        self.db.commit()
                    self.assertEqual(submit.send(), 0)
                    self.assertEqual(submit.send(), 0)  # repeated poll
                    if not set(share).difference({"result"}):
                        self.assertFalse(self.requests)
                        continue
                    self.assertEqual(len(self.requests), 2 if finished else 1)
                    match = expected(mid, share, finished)
                    self.assertEqual(self.requests[-1], dict(payload_version=1,
                                     client={"version": version}, account={"display_name": "Test player"}, matches=[match]))
                    self.check_snapshot(match)
                totals["shared" if self.requests else "local"] += 1
        self.assertEqual(totals, dict(invalid=54, local=56, shared=160))
