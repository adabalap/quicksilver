"""The thought at the top of the dashboard.

The daily brief used to ask the model for everything: a greeting, a focus and bullets.
It answered with what a small model answers: "Here is your brief for today", "the
payment for your Amex card is due" with no date and no amount, "Medha Debug Log is
available". Dates, amounts and tasks are facts the app already has, exactly; it now
lists them itself (hg_ui server/today.py), live and tappable.

What a language model is good for is the part no query can do: reading the last few
notes beside older ones on the same subject and saying, in a sentence or two, what the
person has been circling. Plus one question their own notes could answer, offered as a
tap into Ask. Both are checked before they are kept; a thought that fails is not shown.
"""
from __future__ import annotations
import re
from datetime import datetime, timedelta, timezone

from .marks import words as note_words
from .util import local_day, words

RECENT_DAYS = 3
MAX_RECENT, MAX_OLDER = 8, 4

PROMPT = """You read someone's recent notes and tell them one thing worth noticing. Talk to them as "you".
Reply with exactly two lines, nothing else:
THOUGHT: <one or two sentences, at most 40 words. Connect at least two of the notes: a thread, a tension, a pattern, or how a recent note relates to an older one. Name the subjects.>
ASK: <one question of at most 12 words, that their notes could answer, about a subject above>
Rules: use only what the notes say. Never greet. Never list tasks, bills or reminders; those are shown separately. Never give advice they did not write. If the notes have nothing in common, say what the most recent one is about."""

_FILLER = re.compile(r"^(here('?s| is)|good (morning|afternoon|evening)|hello|hi\b|today('s)? brief|your (daily )?brief|"
                     r"in summary|this is)", re.I)
_VIS = "n.archived=0 AND n.hidden=0 AND n.protected=0 AND COALESCE(n.is_daily,0)=0"
_TITLE = ("(SELECT title FROM enrichments WHERE note_id=n.id ORDER BY enriched_at DESC, rowid DESC LIMIT 1) t, "
          "(SELECT summary FROM enrichments WHERE note_id=n.id ORDER BY enriched_at DESC, rowid DESC LIMIT 1) s")


def _iso(dt) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _line(r, n=170) -> str:
    body = " ".join(note_words(r["body"]).split())
    # Their own words when they fit; the agent's summary only for a long note.
    text = body if len(body) <= n else (" ".join((r["s"] or "").split()) or body)
    text = text[:n].rsplit(" ", 1)[0] + "…" if len(text) > n else text
    t = (r["t"] or "").strip()
    return f"{t}: {text}" if t and not text.startswith(t) else (text or t)


def gather(db, now: datetime) -> dict:
    """The last few days' notes, and older notes close to them. `ids` says which went in."""
    recent = db.execute(f"SELECT n.id, n.body, n.created_at, {_TITLE} FROM notes n WHERE {_VIS} AND n.created_at >= ? "
                        "AND length(trim(n.body)) >= 15 ORDER BY n.created_at DESC LIMIT ?",
                        (_iso(now - timedelta(days=RECENT_DAYS)), MAX_RECENT)).fetchall()
    recent = [r for r in recent if len(note_words(r["body"]).strip()) >= 15]      # a drawing alone has nothing to read
    ids = [r["id"] for r in recent]
    older = []
    if ids:
        q = ",".join("?" * len(ids))
        older = db.execute(
            f"SELECT n.id, n.body, n.created_at, {_TITLE}, MAX(r.score) sc FROM relationships r JOIN notes n ON n.id=r.note_id_b "
            f"WHERE r.note_id_a IN ({q}) AND r.note_id_b NOT IN ({q}) AND {_VIS} AND n.created_at < ? "
            "GROUP BY n.id ORDER BY sc DESC LIMIT ?",
            (*ids, *ids, _iso(now - timedelta(days=14)), MAX_OLDER)).fetchall()
    return {"recent": recent, "older": older, "ids": ids + [r["id"] for r in older]}


def build_prompt(g: dict) -> str:
    day = lambda r: local_day(r["created_at"])
    out = ["Recent notes:"] + [f"- ({day(r)}) {_line(r)}" for r in g["recent"]]
    if g["older"]:
        out += ["", "Older notes close to them:"] + [f"- ({day(r)}) {_line(r, 120)}" for r in g["older"]]
    return "\n".join(out)


def _numbers(s: str) -> set:
    return {x for x in words(s) if any(c.isdigit() for c in x)}


def parse(raw: str, material: str) -> dict:
    """{thought, ask} from the reply, each "" when it doesn't hold up against the notes."""
    thought = ask = ""
    for ln in (raw or "").splitlines():
        ln = ln.strip().lstrip("*-# ").replace("**", "")
        m = re.match(r"(?i)(thought|ask)\s*[:\-]\s*(.+)$", ln)
        if m and m.group(1).lower() == "thought":
            thought = thought or m.group(2).strip()
        elif m:
            ask = ask or m.group(2).strip()
    have = {w[:5] for w in words(material)}
    nums = _numbers(material)
    share = lambda s: [w[:5] for w in words(s) if len(w) > 3 or not w.isascii()]
    thought = thought.strip(" \"“”")
    if thought and (_FILLER.match(thought) or len(thought) > 360 or len(words(thought)) < 6
                    or _numbers(thought) - nums                          # a number the notes don't have
                    or sum(w in have for w in share(thought)) < 2):      # nothing of theirs in it
        thought = ""
    ask = ask.strip(" \"“”")
    if ask and (not ask.endswith("?") or len(ask) > 100 or _numbers(ask) - nums
                or not any(w in have for w in share(ask))):
        ask = ""
    return {"thought": thought, "ask": ask}
