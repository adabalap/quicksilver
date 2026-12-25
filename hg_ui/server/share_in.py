"""Share to Quicksilver: a link or text from another app, filed where it belongs.

A share used to become a new note every time, so a reading list, a running
to-do list or a set of trip links scattered into one-line notes. Now it is a
capture in the Arrived table (source 'share') and the app opens a sheet:
a search bar to find the note to add it to, a few suggestions before you
type, New note, and an optional line of your own. Applying it is the Arrived
inbox's own decide/undo (server/saved.py), so append, link and Undo behave
exactly as they do for a Medha save. Closed without choosing, it waits in
Arrived; nothing is lost.

Offline by design: nothing here fetches the page. The title and text are
what the sharing app sent.

Suggestions are rules, computed in a few queries, no model:
  - where links from this site went before (your own past choices),
  - notes that already collect links (two or more),
  - notes edited lately.
And before any of that: if the same link is already in a note, the sheet says
where, so it is not saved twice.
"""
import hashlib
import json
import re
import time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from flask import jsonify

from . import marks
from .core import app, get_db, log, MAX_BODY_CHARS
from .saved import _table_ready, _has_intake, _json

URL_RE = re.compile(r"https?://[^\s<>\"]+", re.I)
# Query parameters that only say where a click came from. Removed before two
# links are compared, so the same article shared from two apps is one link.
TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|igshid|mc_cid|mc_eid|si|ref|ref_src|ref_url|s|share|feature)$", re.I)
SUGGESTIONS = 5


def host_of(url: str) -> str:
    try:
        h = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def normalize_url(url: str) -> str:
    """A link without the parts that differ between two shares of the same page:
    scheme, www., tracking parameters, the #fragment and a trailing slash."""
    try:
        s = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    q = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not TRACKING.match(k)])
    path = s.path.rstrip("/")
    return urlunsplit(("", host_of(url), path, q, "")).lstrip("/")


def clean_url(url: str) -> str:
    """The link as saved: tracking parameters removed, everything else kept."""
    try:
        s = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    q = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunsplit((s.scheme, s.netloc, s.path, q, s.fragment))


def compose(title: str, text: str, url: str) -> tuple[str, str, str]:
    """(label, url, body) from what the sharing app sent. Apps disagree on where
    they put the link (url, or inside text, or both), so it is found wherever it
    is. A shared link becomes one line, "label url", which the app shows as a
    chip; anything else the app sent follows on its own lines."""
    title, text, url = (title or "").strip(), (text or "").strip(), (url or "").strip()
    if not url:
        m = URL_RE.search(text) or URL_RE.search(title)
        url = m.group(0).rstrip(".,;:!?)") if m else ""
    rest = "\n".join(re.sub(r"\s{2,}", " ", l).strip() for l in URL_RE.sub(" ", text).split("\n") if l.strip()) if url else text
    url = clean_url(url) if url else url
    label = title or (rest.split("\n", 1)[0] if rest else "")
    if url:
        extra = "\n".join(l for l in rest.split("\n") if l and l != label)
        body = (f"{label} {url}".strip() + (f"\n{extra}" if extra else ""))
    else:
        body = "\n".join(p for p in (title, text) if p)
    return label[:200], url, body[:MAX_BODY_CHARS]


def capture(db, title: str, text: str, url: str) -> str | None:
    """Store a share in Arrived and return its key, or None when nothing came."""
    label, link, body = compose(title, text, url)
    if not body.strip():
        return None
    key = normalize_url(link) if link else body
    stem = "share:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    meta = json.dumps({"url": link, "host": host_of(link) if link else "", "link": link})
    now_ms = int(time.time() * 1000)
    # The same thing shared twice while the first is still waiting is one
    # capture. Once filed, a new share is a new capture: reusing the filed one
    # would wipe the record its Undo needs.
    row = db.execute("SELECT fp FROM saved_captures WHERE fp LIKE ? AND decision IS NULL "
                     "ORDER BY saved_at DESC LIMIT 1", (stem + "%",)).fetchone()
    if row:
        fp = row["fp"]
        db.execute("UPDATE saved_captures SET title=?, body=?, saved_at=?, meta=? WHERE fp=?", (label, body, now_ms, meta, fp))
    else:
        fp = f"{stem}-{now_ms:x}"
        db.execute("INSERT OR IGNORE INTO saved_captures (fp, origin, title, body, posted_at, saved_at, source, meta) "
                   "VALUES (?,?,?,?,?,?, 'share', ?)",
                   (fp, host_of(link) if link else "Shared", label, body, now_ms, now_ms, meta))
    db.commit()
    return fp


def _titled(db, ids):
    """{id: (title, links)} for notes that still exist; title as the cards show it."""
    out = {}
    for nid in ids:
        r = db.execute("SELECT n.id, n.body, n.user_title, "
                       "(SELECT title FROM enrichments e WHERE e.note_id=n.id ORDER BY enriched_at DESC LIMIT 1) AS et "
                       "FROM notes n WHERE n.id=?", (nid,)).fetchone()
        if not r:
            continue
        first = next((l.strip() for l in marks.words(r["body"]).split("\n") if l.strip()), "")
        first = re.sub(r"^\s*-?\s*\[[ xX]\]\s?", "", first)
        out[nid] = ((r["user_title"] or r["et"] or URL_RE.sub("", first).strip() or "Untitled")[:80],
                    len(URL_RE.findall(r["body"] or "")))
    return out


def already_in(db, link: str, limit: int = 3):
    """Notes that already hold this link, after normalising both."""
    if not link:
        return []
    want = normalize_url(link)
    core = want.split("?", 1)[0]
    if len(core) < 4:
        return []
    hits = []
    for r in db.execute("SELECT id, body FROM notes WHERE body LIKE ? ORDER BY updated_at DESC LIMIT 20",
                        (f"%{core}%",)):
        if any(normalize_url(u.rstrip('.,;:!?)')) == want for u in URL_RE.findall(r["body"] or "")):
            hits.append(r["id"])
        if len(hits) >= limit:
            break
    t = _titled(db, hits)
    return [{"id": i, "title": t[i][0]} for i in hits if i in t]


def suggestions(db, host: str, exclude=()):
    out, seen = [], set(exclude)

    def add(nid, why):
        if nid not in seen and len(out) < SUGGESTIONS:
            seen.add(nid); out.append((nid, why))

    if host and _has_intake(db):
        for r in db.execute(
                "SELECT note_id, COUNT(*) AS n FROM saved_captures WHERE source='share' AND decision='append' "
                "AND note_id IS NOT NULL AND json_extract(meta,'$.host')=? GROUP BY note_id ORDER BY n DESC, MAX(decided_at) DESC LIMIT 3",
                (host,)):
            add(r["note_id"], f"Links from {host} went here {'once' if r['n'] == 1 else str(r['n']) + ' times'}")
    for r in db.execute(
            "SELECT id, (LENGTH(body) - LENGTH(REPLACE(LOWER(body), 'http', ''))) / 4 AS links FROM notes "
            "WHERE links >= 2 ORDER BY updated_at DESC LIMIT 5"):
        add(r["id"], f"{r['links']} links")
    for r in db.execute("SELECT id FROM notes ORDER BY updated_at DESC LIMIT 5"):
        add(r["id"], "Edited lately")
    t = _titled(db, [i for i, _ in out])
    return [{"id": i, "title": t[i][0], "why": why, "links": t[i][1]} for i, why in out if i in t]


@app.route("/api/share/<fp>", methods=["GET"])
def share_info(fp):
    """What the share sheet shows: the capture, where the link already is, suggestions."""
    db = get_db()
    if not _table_ready(db):
        return jsonify({"error": "not_ready"}), 409
    r = db.execute("SELECT * FROM saved_captures WHERE fp=?", (fp,)).fetchone()
    if not r:
        return jsonify({"error": "gone", "message": "That share is no longer here."}), 404
    meta = _json(r["meta"], {}) if "meta" in r.keys() else {}
    link, host = meta.get("url") or "", meta.get("host") or ""
    have = already_in(db, link)
    return jsonify({"fp": fp, "title": r["title"], "body": r["body"], "url": link, "host": host,
                    "decision": r["decision"], "already": have,
                    "suggestions": suggestions(db, host, exclude=[h["id"] for h in have])})


def take_share(title: str, text: str, url: str):
    """The share sheet's entry: returns the URL to open, or None for nothing usable."""
    db = get_db()
    if not _table_ready(db) or not _has_intake(db):
        return None
    try:
        fp = capture(db, title, text, url)
    except Exception as e:                      # never lose a share to a bug here
        log.warning(f"share capture failed, falling back to a new note: {e}")
        return None
    return f"/?share={fp}" if fp else "/"
