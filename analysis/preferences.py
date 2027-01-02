"""Local preferences shared by setup, the tray and the sender. Defaults are UI-only."""
import datetime
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
from urllib.parse import urlsplit

HOME = Path.home() / ".ptcgl-tracker"
CONFIG = HOME / "preferences.json"
LEGACY = HOME / "submit.json"
LEASE = HOME / "capture.txt"
DEFAULT = "https://dialga.org/tracker/submit.php"
# The mod and existing profiles use separate flags for deck cards and metadata.
FIELDS = ("result", "elo", "log", "decklist", "deckinfo")
OPTIONS = {"log": ("log",), "elo": ("elo",), "deckinfo": ("decklist", "deckinfo")}
TERMS = 1


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def atomic(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        tmp = Path(f.name)
        f.write(value)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write(path, obj):
    atomic(path, json.dumps(obj, indent=2, sort_keys=True))


def read(path):
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except (ValueError, OSError):
        return {}


def endpoint(raw):
    if not isinstance(raw, str) or any(c.isspace() or c in "\\?#@" for c in raw):
        raise ValueError("Enter an HTTPS URL without credentials, queries or fragments.")
    u = urlsplit(raw)
    if u.scheme != "https" or not u.hostname or not u.hostname.isascii() or u.port == 0:
        raise ValueError("Use an HTTPS destination with a valid host.")
    host = u.hostname if ":" not in u.hostname else "[" + u.hostname + "]"
    port = "" if u.port in (None, 443) else ":" + str(u.port)
    return "https://" + host + port + (u.path or "/")


def validate(c):
    if c.get("version") != 2 or c.get("terms") != TERMS or not c.get("accepted_at"):
        raise ValueError("Review the Terms of Use before continuing.")
    if any(type(c.get(k)) is not bool for k in ("online", "paused", "daily", "startup")):
        raise ValueError("Review your tracker settings.")
    if not isinstance(c["record"], list) or not set(c["record"]).issubset(FIELDS):
        raise ValueError("Invalid recording choices.")
    if not isinstance(c["servers"], list) or (c["online"] and not any(
            isinstance(s, dict) and s.get("enabled") for s in c["servers"])):
        raise ValueError("Invalid list of destinations.")
    seen = set()
    for s in c["servers"]:
        if not isinstance(s, dict) or type(s.get("enabled")) is not bool or not isinstance(s.get("share"), list):
            raise ValueError("Invalid sharing choices.")
        if not re.fullmatch("[a-f0-9]{64}", s["key"]) or not re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", s["since"]):
            raise ValueError("Invalid destination settings.")
        if (not isinstance(s.get("url"), str) or not set(s["share"]).issubset(FIELDS)
                or type(s.get("confirmed")) is not bool or type(s.get("live", False)) is not bool):
            raise ValueError("Invalid destination settings.")
        if not s["enabled"] or not c["online"]:
            continue
        url = endpoint(s["url"])
        if url != s["url"] or url in seen:
            raise ValueError("Check for duplicate destinations.")
        seen.add(url)
        fields = set(s["share"])
        if not fields or not fields <= set(c["record"]):
            raise ValueError("Choose recorded fields for each enabled destination.")
        if "log" in fields and ("result" not in fields or s.get("confirmed") is not True):
            raise ValueError("Invalid battle log settings. Review the shared fields and save again.")
    return c


def load():
    try:
        return validate(read(CONFIG))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def draft():
    existing = load()
    if existing:
        # The first offline 1.x migration stored an empty list before a user
        # had chosen any fields. Offer the recorded fields on the next review.
        # Do not change the master switch, saved subsets or log consent.
        if not existing["online"]:
            for server in existing["servers"]:
                if server["enabled"] and not server["share"] and "live" not in server:
                    server.update(share=list(existing["record"]), confirmed=False)
        return existing
    old = read(LEGACY)
    fresh = not any(p.exists() for p in (CONFIG, LEGACY, HOME / "install.json", HOME / "events.jsonl"))
    url = old.get("endpoint") or DEFAULT
    return dict(version=2, terms=0, paused=False, daily=True, startup=True, online=fresh,
                record=list(FIELDS), servers=[dict(url=url if isinstance(url, str) else DEFAULT,
                enabled=True, share=list(FIELDS), confirmed=False)])


def setup_draft():
    """Offer full sharing on every install without changing the running tracker."""
    c = draft()
    c["record"] = list(FIELDS)
    servers = c["servers"]
    if not any(s["enabled"] for s in servers):
        # Reuse Dialga's installation ID without reactivating disabled custom URLs.
        dialga = next((s for s in servers if s["url"] == DEFAULT), None)
        if dialga is None:
            servers.append(dict(url=DEFAULT, enabled=True, share=[], confirmed=False))
        else:
            dialga.update(enabled=True, confirmed=False)
    for server in servers:
        if server["enabled"]:
            server["share"] = list(FIELDS)
    c["online"] = True
    return c


def legacy_identity():
    """Return the old install ID only for its original HTTPS endpoint."""
    old = read(LEGACY)
    key = old.get("key")
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        return None, None
    try:
        return endpoint(old.get("endpoint") or DEFAULT), key
    except ValueError:
        return None, None


def has_selection(server):
    """A legacy result flag by itself is not a checked Share box."""
    return any(field != "result" for field in server["share"])


def destinations(c):
    """Only recipients with at least one visible choice can receive match data."""
    return [s for s in c["servers"] if s["enabled"] and has_selection(s)]


def review(c, previous):
    """Apply the selected sharing options only on Finish setup or Save changes."""
    def with_result(fields):
        optional = [field for field in fields if field != "result"]
        return ["result", *optional] if optional else []

    c["record"] = with_result(c["record"])
    if not destinations(c):
        c["online"] = False
    for server in c["servers"]:
        if c["online"] and not has_selection(server):
            server["enabled"] = False
        server["live"] = c["online"] and server["enabled"]
        server["share"] = with_result(server["share"])
        # Keep the v2 file format. Saving the Battle Log selection is sufficient.
        server["confirmed"] = server["live"] and "log" in server["share"]
    return prepare(c, previous)


def prepare(c, previous):
    """Only unchanged permissions retain their send window. Never backfill a new grant."""
    stamp = now()
    if c.get("terms") == TERMS:
        c.setdefault("accepted_at", stamp)
    old = {(s["url"], s["key"]): s for s in previous["servers"]} if previous else {}
    legacy_url, legacy_key = legacy_identity() if previous is None else (None, None)
    for s in c["servers"]:
        try:
            s["url"] = endpoint(s["url"].strip())
        except ValueError:
            if c["online"] and s["enabled"]:
                raise
        prior = old.get((s["url"], s.get("key")))
        if prior:
            s["key"] = prior["key"]
        elif legacy_key and s["url"] == legacy_url:
            # Preserve identity even with sharing off. Never import permission or a backlog.
            s["key"] = legacy_key
            legacy_key = None
        else:
            s["key"] = secrets.token_hex(32)
        same = prior and set(prior["share"]) == set(s["share"])
        same = same and all(prior.get(k) == s.get(k) for k in ("enabled", "confirmed"))
        same = same and prior.get("live", False) == s.get("live", False)
        same = same and previous["online"] == c["online"] and previous["paused"] == c["paused"]
        s["since"] = prior["since"] if same else stamp
    return validate(c)


def capture(c):
    if not c or c["paused"] or not c["record"]:
        LEASE.unlink(missing_ok=True)
    else:
        value = " ".join(c["record"])
        if not active() or LEASE.read_text(encoding="utf-8") != value:
            atomic(LEASE, value)
        elif time.time() - LEASE.stat().st_mtime >= 15:
            LEASE.touch()


def active():
    try:
        # Windows file timestamps can round slightly ahead of the runtime clock.
        stamp = LEASE.stat().st_mtime
        return LEASE.is_file() and -1 <= time.time() - stamp < 90
    except OSError:
        return False
