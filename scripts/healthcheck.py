#!/usr/bin/env python3
"""Is the tracker still actually installed in the game?

Every game update replaces the app, which removes the two assemblies and both manifest
entries. The game then launches and plays perfectly normally and records nothing. The watcher reports problems to the tray.

Checks the copy the installer actually wrote (recorded in ~/.ptcgl-tracker/install.json)
rather than re-guessing where the game lives.

    python3 scripts/healthcheck.py          # human-readable status, exit 1 if broken
    python3 scripts/healthcheck.py --json
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

DATA = os.path.expanduser("~/.ptcgl-tracker")
RECEIPT = os.path.join(DATA, "install.json")
TRACKER_LOG = os.path.join(DATA, "tracker.log")

ASSEMBLIES = ("CbrewTracker.dll", "0Harmony.dll")

# The three detours match capture cannot do without, named as the mod logs them. Checked by
# name rather than counted, so an install that lost one cannot pass, and a failure can say
# which one has gone - the only part anybody can act on.
REQUIRED_HOOKS = ("OnMatchCreation", "StartVersusScene", "LoadEndBattleScreen")

def _when(text):
    """One of the ISO stamps the mod and the installer write, as a datetime, or None."""
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _log_session():
    """(when the game last launched, [hooks it attached]) from the mod's log.

    The mod truncates this file at every launch and stamps it with the time it opened, so it
    describes exactly one launch. That timestamp is the point of reading it at all: without
    it, "every hook attached" is a claim about *some* launch, and the most likely candidate
    is the one before the game update - the mod is not loaded to rewrite its own log, so a
    game update leaves the last happy log sitting there untouched, describing a world that
    no longer exists.
    """
    try:
        with open(TRACKER_LOG, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None, []
    head = re.search(r"opened (\S+)", text)
    return (_when(head.group(1)) if head else None,
            [m.split(".")[-1] for m in re.findall(r"    patched (\S+)", text)])


def _receipt():
    # utf-8-sig, not utf-8: PowerShell's Set-Content -Encoding utf8 writes a BOM on
    # Windows, and json.load rejects it. utf-8-sig strips one if present and is
    # harmless on the macOS installer's plain UTF-8.
    try:
        with open(RECEIPT, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _app_bundle(game_data):
    """The .app `game_data` sits in, or None. Mirrors modinstall.app_bundle()."""
    resources = os.path.dirname(game_data)
    contents = os.path.dirname(resources)
    bundle = os.path.dirname(contents)
    if (os.path.basename(game_data) == "Data"
            and os.path.basename(resources) == "Resources"
            and os.path.basename(contents) == "Contents"
            and bundle.endswith(".app")):
        return bundle
    return None


def check():
    """Return a dict describing the install. `ok` is False only for a real problem."""
    out = {"ok": False, "installed": False, "problems": [], "game_data": None,
           "hooks": None, "hooks_at": None, "hooks_confirmed": None, "note": None}

    receipt = _receipt()
    if not isinstance(receipt, dict) or not isinstance(receipt.get("game_data"), str) or not receipt["game_data"]:
        out["problems"].append(
            "No install receipt found. Run the installer once to set the tracker up.")
        return out

    data = receipt["game_data"]
    out["game_data"] = data

    if not os.path.isdir(data):
        out["problems"].append(
            f"The game folder recorded at install time is gone:\n    {data}\n"
            "The game was moved, reinstalled, or updated into a new location.")
        return out

    managed = os.path.join(data, "Managed")
    missing = [d for d in ASSEMBLIES if not os.path.exists(os.path.join(managed, d))]
    if missing:
        out["problems"].append(
            f"{' and '.join(missing)} missing from the game's Managed folder — "
            "a game update replaced it.")

    # Both manifests are plain JSON the installer appends one entry to.
    try:
        with open(os.path.join(data, "ScriptingAssemblies.json"), encoding="utf-8") as fh:
            names = json.load(fh).get("names", [])
        if not all(names.count(d) == 1 for d in ASSEMBLIES):
            out["problems"].append(
                "ScriptingAssemblies.json no longer lists the tracker's assemblies.")
    except (OSError, ValueError):
        out["problems"].append("ScriptingAssemblies.json is missing or unreadable.")

    try:
        with open(os.path.join(data, "RuntimeInitializeOnLoads.json"), encoding="utf-8") as fh:
            root = json.load(fh).get("root", [])
        if sum(e.get("assemblyName") == "CbrewTracker" for e in root) != 1:
            out["problems"].append(
                "RuntimeInitializeOnLoads.json no longer starts the tracker, so the "
                "game will not load it.")
    except (OSError, ValueError):
        out["problems"].append("RuntimeInitializeOnLoads.json is missing or unreadable.")

    # macOS only: a .app is a *sealed* bundle. Contents/_CodeSignature records a hash of
    # every file in it, so copying two assemblies into Managed/ leaves a signature that no
    # longer describes what is on disk. The installer re-signs to match; this is where that
    # is confirmed to have held.
    #
    # It is worth a subprocess every two minutes because of which way this fails. Every
    # other problem here means the game runs and records nothing. A broken seal means the
    # game may not start at all - and nobody whose game stopped launching would think to
    # look at a match tracker for the reason.
    if sys.platform == "darwin":
        bundle = _app_bundle(data)
        if bundle:
            try:
                signed = subprocess.run(["codesign", "--verify", "--strict", bundle],
                                        capture_output=True, text=True, timeout=120)
                if signed.returncode != 0:
                    out["problems"].append(
                        "The game's signature no longer matches its contents, so macOS "
                        "may refuse to launch it.")
            except Exception:
                out["problems"].append("Could not verify the game's signature.")

    out["installed"] = not out["problems"]

    # The install can be intact while the hooks still failed to attach - that is what a
    # changed game version looks like, and no amount of re-copying the same assembly fixes
    # it. Only ever reported, never repaired.
    opened, patched = _log_session()
    out["hooks"] = len(patched) or None
    out["hooks_at"] = opened.isoformat() if opened else None

    # **The evidence has to be newer than the install it vouches for.** A game update takes
    # the mod out, so the mod is not running to say anything about it; the log still holds
    # the last good launch, from before the update. Reading that as confirmation is how a
    # repair gets declared working without a single game having been launched since - the
    # files are back, the stale log says every hook attached, and nothing has actually
    # been tested. Whether the repair held is not knowable until the game next starts, and
    # saying so is better than a confident answer drawn from a stale file.
    stamped = [t for t in (_when((receipt or {}).get("installed_at")),
                           _when((receipt or {}).get("repaired_at"))) if t]
    fresh = bool(opened and (not stamped or opened >= max(stamped)))
    out["hooks_confirmed"] = None

    if out["installed"]:
        if not fresh:
            out["note"] = ("Installed. The game has not been launched since, so nothing "
                           "has confirmed the tracker actually loads yet.")
        else:
            missing = [h for h in REQUIRED_HOOKS if h not in patched]
            out["hooks_confirmed"] = not missing
            if missing:
                out["problems"].append(
                    "The tracker loaded on the last launch but could not attach "
                    + ", ".join(missing) + ". A game update moved what it patches, so "
                    "matches will record incompletely or not at all. This needs a newer "
                    "build of the tracker - putting the same one back cannot fix it.")
            else:
                out["note"] = "Installed, and every hook attached on the last launch."

    out["ok"] = not out["problems"]
    return out


def describe(status):
    """One-line summary plus the problems, for a log."""
    if status["ok"]:
        return status["note"] or "Tracker install looks healthy."
    return "TRACKER NOT WORKING — " + " ".join(status["problems"])


# Problems the watcher can undo by itself, from the copy the installer stashed. Every one of
# these is a thing a *game update* does; none of them is a machine that changed underneath us.
_REPAIRABLE = (
    "missing from the game's Managed folder",
    "no longer lists the tracker's assemblies",
    "no longer starts the tracker",
    "ScriptingAssemblies.json is missing or unreadable",
    "RuntimeInitializeOnLoads.json is missing or unreadable",
    # macOS: re-sealing the bundle is part of apply(), so a repair fixes this by doing
    # exactly what it already does for everything else on this list.
    "signature no longer matches its contents",
)


def repairable(status):
    """Can `modinstall.repair()` plausibly fix EVERY problem here?

    All of them, not any of them. A run that fixes three problems and leaves a fourth has
    not repaired the install - it has made the remaining fault harder to read, because the
    log now says a repair happened.

    Two things are deliberately not repairable, because copying files would not address them
    and pretending otherwise would loop every two minutes forever:

      * **No receipt, or the game folder has moved.** Finding the game again is the
        installer's job - it holds the search paths, and guessing here risks writing into a
        different copy of the game.
      * **The tracker loaded but attached too few hooks.** The files are all present and
        correct; the game changed shape underneath them. That needs a new build of the mod,
        which no amount of re-copying the old one will produce.
    """
    if status["ok"] or not status["game_data"]:
        return False
    return bool(status["problems"]) and all(
        any(sig in problem for sig in _REPAIRABLE) for problem in status["problems"])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    status = check()
    if args.json:
        print(json.dumps(status, indent=2))
    else:
        print(describe(status))
        if status["game_data"]:
            print(f"  game: {status['game_data']}")
    return 0 if status["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
