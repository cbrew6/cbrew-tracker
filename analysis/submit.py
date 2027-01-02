#!/usr/bin/env python3
"""Send opted-in match updates without backfilling previous sharing windows."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import preferences as prefs

HOME = prefs.HOME
DB = HOME / "matches.sqlite"
DECK = ("my_deck", "my_deck_wins", "my_deck_losses", "my_deck_source", "my_deck_iterations")
MATCH_INFO = ("my_display_name", "my_name_source", "opponent_display_name", "gameplay_type",
              "game_mode", "season_id", "i_am_player1", "client_version", "capture_method",
              "schema_version")
STANDINGS = ("my_elo_after", "my_exp_after", "exp_delta")
BATTLE_STATS = ("turns", "went_first", "prizes_taken", "opponent_prizes_taken", "cards_played",
                "knockouts", "shape_source", "my_damage_dealt", "my_coin_flips_won", "my_mvp_card",
                "opponent_damage_dealt", "opponent_coin_flips_won", "opponent_mvp_card")


class DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url, key, matches):
    version = (Path(__file__).resolve().parents[1] / "VERSION").read_text().strip()
    payload = {"payload_version": 1, "client": {"version": version}, "matches": matches}
    if matches and matches[0].get("my_display_name"):
        payload["account"] = {"display_name": matches[0]["my_display_name"]}
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
        "X-Tracker-Key": key, "User-Agent": "ptcgl-tracker", "Content-Type": "application/json"})
    with urllib.request.build_opener(DirectOnly).open(request, timeout=12) as response:
        reply = json.loads(response.read(65536))
        # Dialga acknowledges projected rows, while other receivers use accepted.
        # An HTTP success alone may still mean that a match was skipped.
        return (response.status == 200 and isinstance(reply, dict) and reply.get("ok") is True
                and reply.get("accepted", len(matches)) == len(matches)
                and reply.get("projected", len(matches)) == len(matches)
                and reply.get("skipped", 0) == 0)


def ratings(row, include_after):
    """Pick one opening pair. Late updates must use the same scale."""
    def available(key, minimum=1):
        return key in row.keys() and type(row[key]) is int and row[key] >= minimum

    if available("my_elo") and available("opponent_elo"):
        pair = dict(my_elo=row["my_elo"], opponent_elo=row["opponent_elo"])
        if include_after and available("my_elo_after"):
            pair["my_elo_after"] = row["my_elo_after"]
        return pair
    # Ranked players can start at zero. Casual games report placeholder zeros.
    minimum = 0 if "gameplay_type" in row.keys() and row["gameplay_type"] == "Ranked" else 1
    if available("my_exp", minimum) and available("opponent_exp", minimum):
        pair = dict(my_exp=row["my_exp"], opponent_exp=row["opponent_exp"])
        if include_after:
            for key in ("my_exp_after", "exp_delta"):
                if key in row.keys() and row[key] is not None:
                    pair[key] = row[key]
        return pair
    return {}


def project(row, share, *, finished=True, live=False):
    match = {}
    if live:
        match["started_at"] = row["started_at"]
        match.update({k: row[k] for k in MATCH_INFO if row[k] is not None and row[k] != ""})
        if finished:
            match["ended_at"] = row["ended_at"]
            if row["duration_ms"]:
                match["duration_ms"] = row["duration_ms"]
            if "result" in share:
                if row["end_reason"]:
                    match["end_reason"] = row["end_reason"]
                if row["abbreviated"] is not None:
                    match["abbreviated"] = row["abbreviated"]
    if "elo" in share:
        match.update(ratings(row, live and finished))
    if "deckinfo" in share:
        match.update({k: row[k] for k in DECK if row[k] is not None})
    if "decklist" in share and row["my_decklist"]:
        match["my_decklist"] = row["my_decklist"]
    if finished and "result" in share and row["result"] in ("win", "loss"):
        match["result"] = row["result"]
        if live and "log" in share:
            # Zero prizes, flips or knockouts and going second are meaningful.
            match.update({k: row[k] for k in BATTLE_STATS if row[k] is not None})
        if "log" in share and row["battle_log"]:
            # Never use an arbitrary path supplied by an event or imported database.
            directory = HOME / "battlelogs"
            name = "".join(c if c.isalnum() or c in "-_" else "_" for c in row["match_id"])
            path = directory / (name + ".txt")
            if (not path.is_symlink() and not directory.is_symlink() and path.is_file()
                    and path.resolve().parent == directory.absolute()):
                match["battle_log"] = path.read_text(encoding="utf-8")
    if match:
        match["match_id"] = row["match_id"]
    return match


def deliver(server, profile):
    key = server["key"]
    token = hashlib.sha256(key.encode()).hexdigest()
    path = HOME / "deliveries" / (token + ".json")
    state = prefs.read(path)
    sent = state.get("sent", {})
    started = state.get("started", {})
    # Earlier installs agreed to completed matches only. Saving the new settings
    # enables both stages for any selection, independently for each recipient.
    live = server.get("live") is True and bool(server["share"])
    count = 0
    try:
        db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
        try:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT * FROM matches WHERE schema_version=2 AND (ended_at IS NOT NULL OR ?)
                AND started_at > ? AND my_id_hash=? AND COALESCE(hidden,0)=0 ORDER BY started_at""",
                              (live, server["since"], profile)).fetchall()
        finally:
            db.close()
        for row in rows:
            mid = row["match_id"]
            finished = row["ended_at"] is not None
            # The rank cache may refresh after the final upload. Only refresh
            # an explicitly pending row. Old receipts remain final.
            if mid in sent:
                if not (sent[mid] == "awaiting_rank" and finished and live and "elo" in server["share"]):
                    continue
                if ratings(row, True).keys().isdisjoint(STANDINGS):
                    continue
            elif not finished and mid in started:
                continue
            # A completed snapshot supersedes any failed or acknowledged start.
            # Receivers replace the row, so include every available selected field
            # at each stage, even if a selected rating pair isn't available.
            match = project(row, server["share"], finished=finished, live=live)
            if not match:
                continue
            current = prefs.load()
            if (not current or current["paused"] or not current["online"]
                    or server not in current["servers"] or not prefs.active()):
                return 0
            if not post(server["url"], key, [match]):
                raise ValueError("rejected")
            if finished:
                awaiting = (live and row["gameplay_type"] == "Ranked"
                            and ("my_elo" in match or "my_exp" in match)
                            and match.keys().isdisjoint(STANDINGS))
                sent[mid] = "awaiting_rank" if awaiting else True
                started.pop(mid, None)
            else:
                started[mid] = True
            count += 1
            prefs.write(path, {"sent": sent, "started": started,
                               "status": "Delivered" if finished else "Match started", "at": prefs.now()})
        return count
    except Exception as exc:
        prefs.write(path, {"sent": sent, "started": started, "status": "Retry pending", "at": prefs.now()})
        print("Delivery pending:", type(exc).__name__)
        return -1


def send():
    c = prefs.load()
    if not c or not c["online"] or c["paused"] or not DB.is_file() or not prefs.active():
        return 0
    servers = prefs.destinations(c)
    if not servers:
        return 0
    # Bind consent to the first local profile after setup. Other accounts stay local.
    binding = HOME / "sharing-profile.json"
    profile = prefs.read(binding).get("hash")
    if not profile and not binding.exists():
        db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
        try:
            first = db.execute("""SELECT my_id_hash FROM matches WHERE schema_version=2
                AND started_at > ? AND my_id_hash IS NOT NULL ORDER BY started_at LIMIT 1""",
                               (min(s["since"] for s in servers),)).fetchone()
        finally:
            db.close()
        if first:
            profile = first[0]
            prefs.write(binding, {"hash": profile})
    if not profile:
        return 0
    with ThreadPoolExecutor(max_workers=min(len(servers), 8)) as pool:
        results = list(pool.map(lambda s: deliver(s, profile), servers))
    return int(any(n < 0 for n in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.off or args.status:
        config = prefs.load()
        if args.off:
            if config:
                config["online"] = False
                for server in config["servers"]:
                    server["confirmed"] = False
                prefs.write(prefs.CONFIG, config)
            if prefs.LEGACY.exists():
                prefs.write(prefs.LEGACY, dict(prefs.read(prefs.LEGACY), enabled=False))
        enabled = config and config["online"] and not config["paused"] and prefs.destinations(config)
        print("Sharing enabled" if enabled else "Sharing off")
        return 0
    return send()


if __name__ == "__main__":
    sys.exit(main())
