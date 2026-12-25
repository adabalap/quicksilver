"""The older note that matters, while you write.

When the person pauses, the editor sends the paragraph under the cursor here and gets
back one older note, or nothing. Nothing is the usual answer, and the right one: a line
that is wrong now and then is worse than no line.

It runs the search model only, no language model, so an answer takes a fraction of a
second. A note is offered when

* its meaning alone is close enough (the first of the model's two `recall` bars), or
* it is fairly close (the second) AND the two share a word that is rare in this
  notebook: "Goa", "loan". Two weak signals that have nothing to do with each other.

The bars were chosen on one half of evalkit/drafts.json and checked on the other: the
right note for 20 of 23 drafts, no wrong one, and silence for all 16 that had none.
They mean something only on that model's scale, so with any other the answer is nothing.

What is kept is which note was offered and what the person did with it. Never the text.
"""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import abort, jsonify, request

import retrieval as _rv

from .core import _now, app, get_db
from .marks import words as plain_words
from .search import _embed_active, _embed_text
from .settings import _get_prefs
from .words import words

MIN_SUBJECT = 3                  # words that carry a subject; with fewer a line is about anything
MAX_CHARS = 600
FRESH = timedelta(hours=1)       # what you wrote an hour ago you have not forgotten
LOOK = 25                        # closest notes whose words are compared
RARE = 0.02                      # a word is rare when at most this share of the notes has it (or three notes)
WORD_BONUS = 0.10
MUTE_DAYS = 90                   # a note waved away is not offered again for this long; twice, never
QUIET_AFTER, QUIET_DAYS = 4, 7   # this many waved away in a row, and it keeps quiet for a week
KEEP_DAYS = 400

_TITLE = ("COALESCE(NULLIF(TRIM(n.user_title),''), (SELECT title FROM enrichments WHERE note_id=n.id "
          "ORDER BY enriched_at DESC, rowid DESC LIMIT 1), SUBSTR(note_words(n.body),1,60))")

# The agent decides with the same words whether two sentences name the same thing (evolve.py);
# recall_test.py there keeps the two lists equal.
STOP = frozenset("""a an the and or but of to in on at for with from by is are was were be been am i my me we our you
your it its this that these those have has had do did does will would can could should not no yes so as if then than now
more very just also about into over after before again new old note notes today tomorrow yesterday year years day days
month months week weeks""".split())
GENERIC = """payment pay paid due bill bills amount card account order booking number date time slot price cost rate
rupees plan plans planning decide decided decision going go moving move moved change changed changing instead now later
start started stop stopped cancel cancelled need want buy buying bought sell selling sold get getting take taking keep
keeping make making add book booked call meeting registered confirmed update renewed first last next good better best
morning evening night weekend monday tuesday wednesday thursday friday saturday sunday january february march april may
june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
చేయాలి చేయాలని చేస్తాను కట్టాలి వెళ్ళాలి వెళ్లాలి తీసుకోవాలి ఉంచాలి మార్చాను నిర్ణయం నిర్ణయించాను ఇప్పుడు తరువాత తర్వాత
ఉదయం సాయంత్రం రోజు రోజుకు నెల సంవత్సరం సోమవారం మంగళవారం బుధవారం గురువారం శుక్రవారం శనివారం ఆదివారం""".split()


def _stem(w):
    if any(c.isdigit() for c in w):
        return w
    if w.isascii():
        return w[:5] if len(w) > 5 else w
    return w[:max(3, len(w) - 2)]


_GENERIC_STEMS = frozenset(_stem(w) for w in GENERIC)


def subject_words(text):
    """What a text is about: its words without the ones any two texts can share, cut to their stems."""
    return {s for s in (_stem(w) for w in words(text) if w not in STOP and (len(w) > 2 or not w.isascii()))
            if s not in _GENERIC_STEMS and not s.isdigit()}


def _clean(text):
    """The words written, without links, list marks and checkboxes."""
    t = re.sub(r"https?://\S+", " ", plain_words(text or ""))
    t = re.sub(r"(?m)^\s*(?:[-*•]\s*(?:\[[ xX]\]\s*)?|\d+[.)]\s+|#{1,3}\s+|>\s?)", "", t)
    return re.sub(r"[ \t]+", " ", re.sub(r"[*_~`]", "", t)).strip()[-MAX_CHARS:]


def ensure(db):
    db.execute("CREATE TABLE IF NOT EXISTS recalls (id INTEGER PRIMARY KEY, note_id TEXT NOT NULL REFERENCES notes(id) "
               "ON DELETE CASCADE, at TEXT NOT NULL, outcome TEXT NOT NULL DEFAULT 'shown', answered_at TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS recalls_note ON recalls(note_id)")


def _ago(d):
    return (datetime.now(timezone.utc) - d).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def quiet_until(db, since=""):
    """Until when it keeps quiet because the last few were all waved away, or None. Answers from
    before `since` (the person switched it on again) don't count."""
    last = db.execute("SELECT outcome, answered_at FROM recalls WHERE outcome<>'shown' AND answered_at>? "
                      "ORDER BY answered_at DESC, id DESC LIMIT ?", (since or "", QUIET_AFTER)).fetchall()
    if len(last) < QUIET_AFTER or any(r["outcome"] != "dismissed" for r in last):
        return None
    end = datetime.strptime(last[0]["answered_at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc) + timedelta(days=QUIET_DAYS)
    return end if end > datetime.now(timezone.utc) else None


def _muted(db):
    return {r[0] for r in db.execute("SELECT note_id FROM recalls WHERE outcome='dismissed' GROUP BY note_id "
                                     "HAVING COUNT(*)>1 OR MAX(answered_at)>?", (_ago(timedelta(days=MUTE_DAYS)),))}


def _rare(db, stems, limit):
    """Those of `stems` that few notes have. LIKE also counts longer words around a stem ("goa" in
    "goal"), which can only make a word look commoner than it is."""
    out = []
    for w in sorted(stems, key=len, reverse=True)[:8]:
        n = db.execute("SELECT COUNT(*) FROM (SELECT 1 FROM notes WHERE lower(body) LIKE ? LIMIT ?)",
                       (f"%{w}%", limit + 1)).fetchone()[0]
        if n <= limit:
            out.append(w)
    return out


def find(db, text, skip=()):
    """{id, sim, idx, shared} of the one older note worth showing beside `text`, or None."""
    active = _embed_active(db)
    bars, model = (active.get("profile") or {}).get("recall"), active.get("model")
    if not bars or not model:
        return None
    alone, helped = bars
    q = _embed_text(text)
    if not q or q.get("model") != model:
        return None
    dim = int(active.get("dim") or len(q["embedding"]))
    if len(q["embedding"]) != dim:
        return None
    rows = db.execute("SELECT c.id, c.note_id, c.idx, c.embedding FROM note_chunks c JOIN notes n ON n.id=c.note_id "
                      "WHERE c.model=? AND COALESCE(n.hidden,0)=0 AND n.created_at<?", (model, _ago(FRESH))).fetchall()
    best = _rv.best_chunk_per_note(q["embedding"], [tuple(r) for r in rows], dim)
    close = sorted(((s, nid, idx) for nid, (s, idx, _c) in best.items() if s >= helped and nid not in skip), reverse=True)[:LOOK]
    if not close:
        return None
    mine = subject_words(text)
    limit = max(3, int(RARE * db.execute("SELECT COUNT(*) FROM notes").fetchone()[0]))
    found = []
    for s, nid, idx in close:
        r = db.execute(f"SELECT {_TITLE} t, n.body, (SELECT GROUP_CONCAT(tag,' ') FROM tags WHERE note_id=n.id) g "
                       "FROM notes n WHERE n.id=?", (nid,)).fetchone()
        shared = _rare(db, mine & subject_words(f"{r['t']} {r['g'] or ''} {plain_words(r['body'])}"), limit)
        if s >= alone or shared:
            found.append((s + WORD_BONUS * min(2, len(shared)), nid, float(s), idx, shared))
    if not found:
        return None
    _score, nid, s, idx, shared = max(found, key=lambda f: f[0])
    return {"id": nid, "sim": round(s, 3), "idx": idx, "shared": shared}


def _passage(db, nid, idx):
    """The part of a long note that fits; a short one is read whole."""
    ch = db.execute("SELECT idx, text FROM note_chunks WHERE note_id=? AND idx>=0 ORDER BY idx", (nid,)).fetchall()
    return "" if len(ch) < 2 or idx < 0 else _rv.excerpt_from_chunks([(c[0], c[1]) for c in ch], idx, 320)


@app.route("/api/recall", methods=["POST"])
def recall():
    """{"text", "note_id", "seen": [...], "showing"} → {"note": {id, title, at, passage, recall_id} | null}"""
    d = request.get_json(force=True, silent=True)
    d = d if isinstance(d, dict) else {}
    db, nothing = get_db(), {"note": None}
    prefs = _get_prefs(db)
    text = _clean(d.get("text") if isinstance(d.get("text"), str) else "")
    if prefs.get("recall") != "on" or len(subject_words(text)) < MIN_SUBJECT:
        return jsonify(nothing)
    ensure(db)
    if quiet_until(db, prefs.get("recall_from")):
        return jsonify(nothing)
    seen = d.get("seen") if isinstance(d.get("seen"), list) else []
    hit = find(db, text, {str(i) for i in seen[:100]} | {str(d.get("note_id") or "")} | _muted(db))
    if not hit:
        return jsonify(nothing)
    n = db.execute(f"SELECT n.id, {_TITLE} title, n.created_at at FROM notes n WHERE n.id=?", (hit["id"],)).fetchone()
    out = {"id": n["id"], "title": " ".join((n["title"] or "").split())[:120], "at": n["at"],
           "passage": _passage(db, hit["id"], hit["idx"])}
    if d.get("showing") != n["id"]:          # still the same line on the screen: not shown a second time
        db.execute("DELETE FROM recalls WHERE at<?", (_ago(timedelta(days=KEEP_DAYS)),))
        out["recall_id"] = db.execute("INSERT INTO recalls (note_id, at) VALUES (?,?)", (n["id"], _now())).lastrowid
        db.commit()
    return jsonify({"note": out})


@app.route("/api/recall/<int:rid>/<what>", methods=["POST"])
def recall_answer(rid, what):
    if what not in ("opened", "dismissed"):
        abort(404)
    db = get_db(); ensure(db)
    if not db.execute("UPDATE recalls SET outcome=?, answered_at=? WHERE id=?", (what, _now(), rid)).rowcount:
        abort(404)
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/recall", methods=["GET"])
def recall_state():
    """How it has done, for Settings: the person's own score, kept on the phone."""
    db = get_db()
    prefs = _get_prefs(db)
    try:
        got = {r[0]: r[1] for r in db.execute("SELECT outcome, COUNT(*) FROM recalls WHERE at>? GROUP BY outcome", (_ago(timedelta(days=30)),))}
        until = quiet_until(db, prefs.get("recall_from"))
    except sqlite3.OperationalError:         # nothing was ever offered
        got, until = {}, None
    active = _embed_active(db)
    return jsonify({"shown": sum(got.values()), "opened": got.get("opened", 0), "dismissed": got.get("dismissed", 0),
                    "quiet_until": until.strftime("%Y-%m-%dT%H:%M:%S.000Z") if until else None,
                    "ready": bool((active.get("profile") or {}).get("recall"))})
