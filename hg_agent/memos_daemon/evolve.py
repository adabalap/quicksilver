"""Noticing when a new note changes an earlier one.

A notebook kept for years holds plans that were later reversed: "decided to keep the
Duster two more years" (2025), "selling the Duster in January" (now). Search finds
both; nothing said that one overtook the other. In the background, each new note is
compared with the one or two older notes closest to it, and the on-phone model is asked
one narrow question: does the new note change something the old one said, and what?

Only the person's own notes are compared: a warranty mail and a card bill are records of
what somebody sent, and nobody changed their mind between them.

The model proposes, the code checks. "Before" must be made of the old note's words and
"after" of the new note's; every number in them must be in that note; both must name the
same thing; and they must actually differ. Anything else is stored as 'none', so a pair
is compared once. The result is shown as a question ("Changed your mind?") and does
nothing at all until one tap confirms it. No note is edited, and nothing leaves the phone.
"""
from __future__ import annotations
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .marks import words as note_words
from .util import local_day, words

TABLE = """
CREATE TABLE IF NOT EXISTS note_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    old_id      TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    new_id      TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    topic       TEXT NOT NULL DEFAULT '',
    before_text TEXT NOT NULL DEFAULT '',
    after_text  TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','ok','dismissed','none')),
    src_hash    TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    resolved_at TEXT,
    UNIQUE(old_id, new_id)
)"""

NEW_DAYS = 14            # only recent notes are compared: this is about what is changing now
GAP_DAYS = 1             # two notes from the same day are one train of thought, not a change of mind
PAIRS_PER_NOTE = 2
MIN_REL = 0.45           # relatedness worth a look on its own, on MiniLM's scale; the caller passes the model's
MIN_SHARED = 2           # …or this many topic words in common, or one in both titles
_CHARS = 700

PROMPT = """You compare two notes written by the same person at different times. Decide whether the NEW note changes, reverses or replaces something the OLD note says: a decision, a plan, a date, a price, a place, an opinion. Both must be about the SAME thing: if the notes are about two different things, that is NOT a change. Two notes about the same topic that do not contradict each other are NOT a change. More detail, a next step, or a finished task is NOT a change.
Reply with ONE JSON object and nothing else.
If nothing changed: {"changed": false}
If something changed: {"changed": true, "topic": "<the thing both are about, 2 to 4 words>", "before": "<what OLD says about it, naming it, at most 12 words, using its own words>", "after": "<what NEW says about it, naming it, at most 12 words, using its own words>"}
Write in the language of the notes."""

_STOP = frozenset("""a an the and or but of to in on at for with from by is are was were be been am i my me we our you
your it its this that these those have has had do did does will would can could should not no yes so as if then than now
more very just also about into over after before again new old note notes today tomorrow yesterday year years day days
month months week weeks""".split())


# Words two sentences can share without being about the same thing.
_GENERIC = """payment pay paid due bill bills amount card account order booking number date time slot price cost rate
rupees plan plans planning decide decided decision going go moving move moved change changed changing instead now later
start started stop stopped cancel cancelled need want buy buying bought sell selling sold get getting take taking keep
keeping make making add book booked call meeting registered confirmed update renewed first last next good better best
morning evening night weekend monday tuesday wednesday thursday friday saturday sunday january february march april may
june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
చేయాలి చేయాలని చేస్తాను కట్టాలి వెళ్ళాలి వెళ్లాలి తీసుకోవాలి ఉంచాలి మార్చాను నిర్ణయం నిర్ణయించాను ఇప్పుడు తరువాత తర్వాత
ఉదయం సాయంత్రం రోజు రోజుకు నెల సంవత్సరం సోమవారం మంగళవారం బుధవారం గురువారం శుక్రవారం శనివారం ఆదివారం""".split()

# Who is speaking. A business writes to "you"; a person's note about themselves says "I" or neither.
# "We" and "our" are no evidence either way: every bank says them.
_YOU = frozenset("you your yours yourself మీ మీరు మీకు మీతో మీది మిమ్మల్ని తమరు आप आपका आपकी आपके आपको".split())
_ME = frozenset("i i'm im i've ive i'll my me mine myself నా నేను నాకు నాతో నాది నన్ను मैं मेरा मेरी मेरे मुझे".split())
_SENT = re.compile(r"\b(?:dear (?:customer|sir|madam|member|user|valued|card ?member)|valued customer|unsubscribe|"
                   r"do not reply|don't reply|no-?reply|t&c|terms and conditions apply|toll[- ]free|click here|"
                   r"thank you for (?:choosing|shopping|your (?:order|payment|purchase)))\b", re.I)


def received(body: str) -> bool:
    """Does this read as a message somebody sent (a bill, a warranty, an offer), not the person's own note?"""
    text = re.sub(r"https?://\S+", " ", body or "")
    if _SENT.search(text):
        return True
    w = words(text)
    you = sum(x in _YOU for x in w)          # one "bring your own towels" in a page is not a letter
    return you > 0 and you * 40 >= len(w) and not any(x in _ME for x in w)


def _arrived(db) -> set:
    """Notes made from a Medha save, a text message or a share: kept words, not the person's. A note
    one of those was only ADDED to stays theirs."""
    try:
        return {r[0] for r in db.execute("SELECT note_id FROM saved_captures WHERE note_id IS NOT NULL "
                                         "AND decision IN ('note','checklist','reminder','task','link')")}
    except sqlite3.OperationalError:       # nothing has ever been saved
        return set()


def ensure(db) -> None:
    db.execute(TABLE)
    db.commit()


def _iso(dt) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _stem(w: str) -> str:
    if any(c.isdigit() for c in w):
        return w
    if w.isascii():
        return w[:5] if len(w) > 5 else w
    return w[:max(3, len(w) - 2)]


def topic_words(text: str) -> set:
    return {_stem(w) for w in words(text) if w not in _STOP and (len(w) > 2 or not w.isascii())}


_GENERIC_STEMS = frozenset(_stem(w) for w in _GENERIC)


def subject_words(text: str) -> set:
    """What a sentence is about: its topic words without the ones any two sentences can share."""
    return {w for w in topic_words(text) if w not in _GENERIC_STEMS and not w.isdigit()}


def _native(text: str) -> bool:
    """Mostly in a script other than Latin."""
    letters = [c for c in text or "" if c.isalpha()]
    return sum(not c.isascii() for c in letters) * 2 > len(letters)


def linked(db, a: str, b: str, min_rel: float) -> bool:
    """Did the search model find the two whole notes close enough to link?"""
    return db.execute("SELECT 1 FROM relationships WHERE score>=? AND ((note_id_a=? AND note_id_b=?) OR (note_id_a=? AND note_id_b=?))",
                      (min_rel, a, b, b, a)).fetchone() is not None


def same_subject(before: str, after: str, notes_linked: bool = False) -> bool:
    """Do the two sentences name the same thing? A word in common says so. A Telugu and an English one
    can't have one, so there the whole notes must be linked by meaning. Not the sentences' own
    similarity: measured, a warranty and a card bill scored 0.41, above most real changes across the
    two languages (0.26 to 0.34). A few words carry too little to go by."""
    if subject_words(before) & subject_words(after):
        return True
    return notes_linked and _native(before) != _native(after)


def pair_hash(old: dict, new: dict) -> str:
    h = hashlib.sha1()
    for n in (old, new):
        h.update((n["title"] + "\x00" + n["body"][:_CHARS] + "\x01").encode("utf-8", "replace"))
    return "c1:" + h.hexdigest()[:16]


def _note(db, nid, arrived=frozenset()):
    """A note of the person's own that can hold a decision, else None."""
    if nid in arrived:
        return None
    r = db.execute(
        "SELECT n.id, n.body, n.created_at, (SELECT title FROM enrichments WHERE note_id=n.id "
        "ORDER BY enriched_at DESC, rowid DESC LIMIT 1) t FROM notes n WHERE n.id=? AND n.hidden=0 "
        "AND n.protected=0 AND COALESCE(n.is_daily,0)=0 AND COALESCE(n.note_type,'text')<>'checklist'", (nid,)).fetchone()
    body = note_words(r["body"]).strip() if r else ""
    if len(body.split()) < 4 or received(body):
        return None
    return {"id": r["id"], "title": (r["t"] or "").strip(), "body": body, "at": r["created_at"] or ""}


def candidates(db, now: datetime, limit: int = 3, min_rel: float = MIN_REL, across: bool = False) -> list:
    """(old, new, hash) pairs still to compare: newest notes first, their closest older notes only.
    `min_rel` is the search model's own cut-off for a link; `across` says it reads Telugu and English,
    so a link between the two is worth a look though they share no word."""
    out, arrived = [], _arrived(db)
    since = _iso(now - timedelta(days=NEW_DAYS))
    for r in db.execute("SELECT id FROM notes WHERE created_at >= ? AND archived=0 AND hidden=0 AND EXISTS "
                        "(SELECT 1 FROM enrichments e WHERE e.note_id=notes.id) ORDER BY created_at DESC LIMIT 60",
                        (since,)).fetchall():
        new = _note(db, r["id"], arrived)
        if not new:
            continue
        nat = _native(new["body"])
        nw = topic_words(new["title"] + " " + new["body"])
        try:
            cut = _iso(datetime.fromisoformat(new["at"].replace("Z", "+00:00")) - timedelta(days=GAP_DAYS))
        except ValueError:
            continue
        near = {}
        for q in ("SELECT note_id_b o, score FROM relationships WHERE note_id_a=?",
                  "SELECT note_id_a o, score FROM relationships WHERE note_id_b=?"):
            for x in db.execute(q, (new["id"],)):
                near[x["o"]] = max(near.get(x["o"], 0.0), float(x["score"] or 0))
        # Notes on the same tag too: relationships keep only the closest few, and the note a
        # decision reverses is often a short one that ranked fourth.
        for x in db.execute("SELECT DISTINCT b.note_id o FROM tags a JOIN tags b ON b.tag=a.tag JOIN notes n ON n.id=b.note_id "
                            "WHERE a.note_id=? AND b.note_id<>a.note_id AND n.created_at < ? "
                            "ORDER BY n.created_at DESC LIMIT 80", (new["id"], cut)):
            near.setdefault(x["o"], 0.0)
        scored = []
        for oid, rel in near.items():
            old = _note(db, oid, arrived)
            if not old or old["at"] >= cut:
                continue
            shared = len(nw & topic_words(old["title"] + " " + old["body"]))
            # "Keeping the Duster" / "Selling the Duster": one word in common, but it is what both are about.
            subject = bool(topic_words(new["title"]) & topic_words(old["title"]))
            other = across and rel >= min_rel and nat != _native(old["body"])
            if (shared < 1 and not other) or (rel < min_rel and shared < MIN_SHARED and not subject):
                continue                              # nothing in common to have changed
            scored.append((rel + 0.12 * min(shared, 5) + 0.2 * subject, old["at"], old))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        for _s, _at, old in scored[:PAIRS_PER_NOTE]:
            h = pair_hash(old, new)
            was = db.execute("SELECT status, src_hash FROM note_changes WHERE old_id=? AND new_id=?",
                             (old["id"], new["id"])).fetchone()
            if was and (was["src_hash"] == h or was["status"] in ("ok", "dismissed")):
                continue                              # compared already, or the person has answered
            out.append((old, new, h))
            if len(out) >= limit:
                return out
    return out


def state(db, now: datetime) -> tuple:
    """Changes when candidates() could give a new answer: a note, title, tag or relation changed, or the day."""
    one = lambda q: tuple(db.execute(q).fetchone())
    return (now.strftime("%Y-%m-%d"), one("SELECT COUNT(*), MAX(updated_at), SUM(hidden), SUM(archived), SUM(protected) FROM notes"),
            one("SELECT COUNT(*), MAX(enriched_at), MAX(rowid) FROM enrichments"), one("SELECT COUNT(*), MAX(rowid) FROM tags"),
            one("SELECT COUNT(*), MAX(computed_at) FROM relationships"), one("SELECT COUNT(*) FROM note_changes"))


def _cut(body: str) -> str:
    return body if len(body) <= _CHARS else body[:_CHARS].rsplit(" ", 1)[0] + " …"


def build_prompt(old: dict, new: dict) -> str:
    one = lambda name, n: f"{name} ({local_day(n['at'])})" + (f"\nTitle: {n['title']}" if n["title"] else "") + f"\n{_cut(n['body'])}"
    return one("OLD", old) + "\n\n" + one("NEW", new)


def _grounded(said: str, note: dict) -> bool:
    """Is `said` made of the note's own words? Six in ten topic words, and every number."""
    have = topic_words(note["title"] + " " + note["body"])
    w = topic_words(said)
    if not w:
        return False
    if any(any(c.isdigit() for c in x) and x not in have for x in w):
        return False
    return len(w & have) / len(w) >= 0.6


def parse(raw: str, old: dict, new: dict, notes_linked: bool = False):
    """{topic, before, after} when the reply claims a change both notes bear out, else None."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        o = json.loads(m.group(0)) if m else {}
    except ValueError:
        return None
    if not isinstance(o, dict) or o.get("changed") is not True:
        return None
    clean = lambda v: " ".join(str(v or "").split()).strip(" \"'“”.,;:-")
    topic, before, after = clean(o.get("topic")), clean(o.get("before")), clean(o.get("after"))
    if not before or not after or len(before.split()) > 18 or len(after.split()) > 18:
        return None
    if not _grounded(before, old) or not _grounded(after, new):
        return None
    if not same_subject(before, after, notes_linked):
        return None                                   # two different things
    a, b = topic_words(before), topic_words(after)
    if len(a & b) / max(1, len(a | b)) > 0.8:
        return None                                   # the same thing said twice
    if topic_words(after) <= topic_words(old["title"] + " " + old["body"]):
        return None                                   # the old note already said it
    up = lambda s: s[:1].upper() + s[1:]
    return {"topic": up(topic)[:48], "before": up(before)[:140], "after": up(after)[:140]}


def store(db, old: dict, new: dict, h: str, found) -> None:
    f = found or {"topic": "", "before": "", "after": ""}
    db.execute("INSERT INTO note_changes (old_id, new_id, topic, before_text, after_text, status, src_hash) "
               "VALUES (?,?,?,?,?,?,?) ON CONFLICT(old_id, new_id) DO UPDATE SET topic=excluded.topic, "
               "before_text=excluded.before_text, after_text=excluded.after_text, status=excluded.status, "
               "src_hash=excluded.src_hash, created_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
               (old["id"], new["id"], f["topic"], f["before"], f["after"], "pending" if found else "none", h))
    db.commit()


def recheck(db, min_rel: float = MIN_REL, across: bool = False) -> tuple:
    """(withdrawn, looked at): questions still waiting for an answer that the checks above would not
    ask today. They are put away as 'none'; one the person has answered is never touched."""
    arrived, rows, gone = _arrived(db), db.execute(
        "SELECT id, old_id, new_id, before_text, after_text FROM note_changes WHERE status='pending'").fetchall(), 0
    for r in rows:
        if (_note(db, r["old_id"], arrived) and _note(db, r["new_id"], arrived)
                and same_subject(r["before_text"], r["after_text"], across and linked(db, r["old_id"], r["new_id"], min_rel))):
            continue
        db.execute("UPDATE note_changes SET status='none' WHERE id=? AND status='pending'", (r["id"],))
        gone += 1
    db.commit()
    return gone, len(rows)
