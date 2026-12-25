"""Shared foundation: the Flask app, config, database access, ids/time helpers and the live-event (SSE) stream."""
import os
import json
import hashlib
import secrets
import logging
import re
import random
import string as _string
import queue as _queue
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask, g, request

from . import marks as _marks


def _nanoid(size=8):
    alphabet = _string.ascii_letters + _string.digits
    return "".join(random.choices(alphabet, k=size))

# ── Config ────────────────────────────────────────────────────────────────────
DB_PATH   = os.environ.get("QS_DB",   Path.home() / ".quicksilver" / "notes.db")
PORT      = int(os.environ.get("QS_PORT", 5230))
HOST      = os.environ.get("QS_HOST", "127.0.0.1")
DEBUG     = os.environ.get("QS_DEBUG", "0") == "1"

Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

# How stale the agent's liveness stamp may be before the UI calls it "down".
# The agent stamps liveness on every main-loop tick (default 60s, and operators
# often raise that for battery), so a 60s window flickered or read "down"
# permanently. 210s tolerates a 60s tick plus a slow cycle without lying about a
# genuinely stopped agent.
AGENT_ALIVE_SECONDS = 210

# The project root (where schema.sql, static/ and the helper modules live) is one level up.
BASE_DIR = Path(__file__).resolve().parent.parent
app = Flask(__name__, root_path=str(BASE_DIR), static_folder="static", template_folder="templates")


# Every <int:...> in a route stops at SQLite's largest integer. Werkzeug's own
# int converter takes any number of digits, and /api/followups/99999999999999999999/done
# reached SQLite, which raised OverflowError: nine routes answered a 500 to an
# id no row can have. Bounded here, such a URL simply does not match: a 404.
# Installed before any route module is imported, since a rule binds its
# converter when it is registered.
from werkzeug.routing import IntegerConverter as _IntegerConverter


class _SqliteInt(_IntegerConverter):
    def __init__(self, url_map, *args, **kwargs):
        kwargs.setdefault("max", 2**63 - 1)
        super().__init__(url_map, *args, **kwargs)


app.url_map.converters["int"] = _SqliteInt

@app.after_request
def _cors(resp):
    origin = request.headers.get("Origin")
    if origin:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.vary.add("Origin")
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Max-Age"] = "86400"   # cache the preflight a day
    return resp

# Compress API answers. Reached through the tunnel, the phone IS the server:
# every response goes up its cellular link, and the notes list it reloads after
# each change was ~170 KB of JSON for 200 notes. gzip cuts JSON to a fraction
# for about a millisecond of CPU. Skipped: small bodies, files sent as-is
# (static assets, attachments; the service worker caches the former), streams
# (the live channel), anything already encoded, clients that don't ask. A
# proxy that gzips too (nginx) leaves an encoded response alone.
GZIP_MIN_BYTES = 1024
_GZIP_TYPES = {"application/json", "text/html", "text/plain", "text/css",
               "application/javascript", "text/javascript", "image/svg+xml"}

@app.after_request
def _gzip(resp):
    if (resp.direct_passthrough or resp.is_streamed or request.method == "HEAD"
            or resp.status_code < 200 or resp.status_code in (204, 206, 304)
            or "Content-Encoding" in resp.headers
            or resp.mimetype not in _GZIP_TYPES
            or "gzip" not in request.headers.get("Accept-Encoding", "").lower()):
        return resp
    body = resp.get_data()
    if len(body) < GZIP_MIN_BYTES:
        return resp
    import gzip as _gz
    resp.set_data(_gz.compress(body, compresslevel=5))
    resp.headers["Content-Encoding"] = "gzip"
    resp.vary.add("Accept-Encoding")
    return resp

MAX_BODY_CHARS = 100_000  # ~100k chars; guards against accidental huge pastes
app.secret_key = os.environ.get("QS_SECRET", secrets.token_hex(32))

logging.basicConfig(level=logging.DEBUG if DEBUG else logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s")

log = logging.getLogger("quicksilver")

# ── Database ──────────────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        import sqlite3
        db = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30.0)
        db.row_factory = sqlite3.Row
        # Wait up to 30s for a lock rather than failing instantly. The agent
        # writes to the same file; without this, any momentary overlap raises
        # "database is locked" and — during init_db — crashes the whole server.
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        # For titles and snippets taken from the text in SQL: without its colours and drawings (marks.py).
        db.create_function("note_words", 1, _marks.words, deterministic=True)
        g.db = db
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db: db.close()

# updated_at means "the user's content changed": it drives the list sort, the
# agent's change watermark (re-enrichment!), "edited …" and "what's new". So the
# trigger fires only when the content changes -- the text, your title, or text vs
# checklist -- never for filing or bookkeeping. It first excluded the agent's
# embedding writes (which had re-dated every note and re-queued them all); in
# 1.6.11 it became a positive list, because archive, unarchive, pin, hide, colour
# and the per-note switches re-dated a note too: unarchiving one moved it to the
# top as if edited and sent it back through the agent.
CONTENT_COLUMNS = ("body", "user_title", "note_type")

def notes_updated_trigger(db) -> str:
    """The trigger, watching whichever content columns this database has (an old
    one may not have user_title yet; the migration re-checks on every start)."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(notes)")}
    watch = [c for c in CONTENT_COLUMNS if c in cols] or ["body"]
    return ("CREATE TRIGGER notes_updated AFTER UPDATE ON notes WHEN "
            + " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in watch)
            + " BEGIN UPDATE notes SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
              "WHERE id = NEW.id; END;")

def _int_arg(name, default, lo=None, hi=None):
    """A query-string integer, clamped. Junk ("abc", "") gives the default
    instead of a 500: a bad URL is the client's mistake, not a server error."""
    try:
        v = int(request.args.get(name, default))
    except (TypeError, ValueError):
        v = default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _text(v):
    """A JSON value that should be text: None is empty, anything not a string
    is refused by the caller (see _bad_text) rather than crashing on .strip()."""
    return v if isinstance(v, str) else ("" if v is None else None)


REVISIONS_KEPT = 30   # the history sheet lists the newest 30 (trash.note_revisions); older ones were unreachable


def _add_revision(db, nid, body, kind="edit"):
    """Record a note's previous text, keeping its history bounded.

    Every edit, restore and merge added a row and none was ever removed, while
    the history sheet shows only the newest 30. Older ones are dropped -- except
    the newest 'edit', which is how the app and the agent know a person has
    edited the note (and so must not overwrite it with a polished rewrite)."""
    db.execute("INSERT INTO revisions (id, note_id, body, kind) VALUES (?,?,?,?)", (_nanoid(10), nid, body, kind))
    db.execute(PRUNE_REVISIONS_SQL, (nid, nid, REVISIONS_KEPT, nid))


# Shared with hg_agent (qs_client.PRUNE_REVISIONS_SQL). Keep the two identical.
PRUNE_REVISIONS_SQL = (
    "DELETE FROM revisions WHERE note_id=? AND id NOT IN ("
    "SELECT id FROM revisions WHERE note_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?) "
    "AND id IS NOT (SELECT id FROM revisions WHERE note_id=? AND kind='edit' ORDER BY created_at DESC, rowid DESC LIMIT 1)")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]

_sse_clients: list[_queue.Queue] = []
# Keeps an idle stream alive through the proxy. Every heartbeat wakes the phone
# (and its cellular radio when the app is reached through the tunnel), so as
# long as possible: under nginx's default 60 s proxy_read_timeout and
# Cloudflare's 100 s idle limit. Was 25 s.
SSE_HEARTBEAT_S = 50
_sse_lock = __import__("threading").Lock()

def _broadcast(event: str, data: dict):
    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n"
    with _sse_lock:
        dead = []
        for q in _sse_clients:
            try: q.put_nowait(msg)
            except Exception: dead.append(q)   # full/closed queue → prune it
        for q in dead: _sse_clients.remove(q)

@app.route("/api/events")
def sse_stream():
    q = _queue.Queue(maxsize=50)
    with _sse_lock:
        _sse_clients.append(q)
    def gen():
        try:
            yield "event: connected\ndata: {}\n\n"
            while True:
                try:
                    msg = q.get(timeout=SSE_HEARTBEAT_S)
                    yield msg
                except _queue.Empty:
                    yield ": heartbeat\n\n"
        finally:
            with _sse_lock:
                if q in _sse_clients:
                    _sse_clients.remove(q)
    from flask import Response, stream_with_context
    return Response(stream_with_context(gen()),
                    mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})

# ═══ Home strips: what's new · agent status · resurfacing ════════════════════
# One cheap read-only call the Notes home makes on open / resume. Everything is
# derived from tables we already have — no model call, no new writes except the
# tiny resurface_state row when the user dismisses a card.
_ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")

def _iso_ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - __import__("datetime").timedelta(seconds=seconds)
            ).strftime("%Y-%m-%dT%H:%M:%S.000Z")

def _settings_json(db, key, default):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    try:
        v = json.loads(row["value"])
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default

def _settings_put(db, key, value):
    db.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) "
               "DO UPDATE SET value=excluded.value, "
               "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (key, json.dumps(value)))


def inr(v) -> str:
    """₹ with Indian digit grouping (₹9,06,227.70), paise only when there are any."""
    v = round(float(v or 0), 2)
    sign, v = ("-" if v < 0 else ""), abs(v)
    whole, paise = int(v), round((v - int(v)) * 100)
    if paise == 100:
        whole, paise = whole + 1, 0
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while head:
            parts.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(parts + [tail])
    return f"{sign}₹{s}" + (f".{paise:02d}" if paise else "")


def local_day(stamp) -> str:
    """The person's own day for a stored (UTC) time, "YYYY-MM-DD" (same as the agent's util.local_day)."""
    try:
        d = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
        return (d.astimezone() if d.tzinfo else d).strftime("%Y-%m-%d")
    except ValueError:
        return str(stamp or "")[:10]
