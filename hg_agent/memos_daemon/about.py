"""What a note is about, in the words someone would search with.

A note is written the way its author thinks: "fn.php excl cat frm home pg".
Search used to see only those words. The agent already writes a title and a
summary for each note; this adds the rest of what a person might type to find
it later, so both searches (words and meaning) can match on it:

* aka: other words for what the note is about — the general topic, the full
  name of a thing it abbreviates, an English word for a Telugu one and the
  reverse. A few, short.
* expansions: shorthand the note itself uses, with its full form
  ({"wp": "WordPress"}). The app learns the person's shorthand from these, so
  "wp" in a question also searches "wordpress" — learned from their notes,
  not from a list someone wrote.

Runs in the background, a few notes at a time, after enrichment. Everything is
checked before it is kept: an expansion whose short form isn't in the note is
dropped (the model can't teach shorthand the person never used).
"""
import hashlib
import json
import re

ABOUT_PROMPT = """You help a person find their own notes later. Given one note, list the words they might type in a search to find it that are NOT already in the note. Return ONE JSON object, nothing else:
{"aka": ["<2 to 6 search words or short phrases: the general topic, the full name of anything the note abbreviates, the English word for a non-English term and the reverse, a common synonym. Each 1-3 words. Never repeat words already in the note. Never invent facts.>"],
 "expansions": {"<a shorthand or abbreviation exactly as written in the note>": "<its full form>"}}
Only include an expansion when you are sure what the shorthand means in this note. {} and [] are fine answers."""

_MAX_AKA, _MAX_EXP = 6, 6
_BODY_CHARS = 1400


def src_hash(title: str, summary: str, tags, body: str) -> str:
    """What the about-words were made from. A change to any of it makes them again."""
    h = hashlib.sha1()
    for part in (title or "", summary or "", " ".join(sorted(tags or [])), (body or "")[:_BODY_CHARS]):
        h.update(part.encode("utf-8", "replace")); h.update(b"\x00")
    return "a1:" + h.hexdigest()[:16]


def build_prompt(title: str, tags, summary: str, body: str) -> str:
    parts = []
    if title:
        parts.append(f"Title: {title}")
    if tags:
        parts.append("Tags: " + ", ".join(tags))
    if summary:
        parts.append(f"Summary: {summary}")
    b = (body or "").strip()
    if len(b) > _BODY_CHARS:
        b = b[:_BODY_CHARS].rsplit(" ", 1)[0] + " …"
    parts.append("Note:\n" + b)
    return "\n".join(parts)


def _words(s: str) -> list:
    return re.findall(r"[^\W_]+", (s or "").lower())


def _in_note(short: str, text: str) -> bool:
    """Is this shorthand written in the note, as a word (any case)?"""
    if not short:
        return False
    return re.search(r"(?<![^\W_])" + re.escape(short.lower()) + r"(?![^\W_])", text.lower()) is not None


def parse(raw: str, body: str, title: str = "") -> tuple:
    """(aka, expansions) from the model's reply, checked against the note.

    Unparseable replies give ([], {}). aka entries already wholly in the note
    add nothing and are dropped; expansions need their short form in the note."""
    raw = (raw or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        obj = json.loads(m.group(0)) if m else {}
    except Exception:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    text = f"{title}\n{body}"
    have = set(_words(text))
    aka, seen = [], set()
    for a in obj.get("aka") or []:
        if not isinstance(a, str):
            continue
        a = " ".join(a.split()).strip(" .,;:-")
        w = _words(a)
        if not a or len(a) > 40 or not 1 <= len(w) <= 3 or a.lower() in seen:
            continue
        if all(x in have for x in w):
            continue                       # nothing new: the note already says it
        aka.append(a); seen.add(a.lower())
        if len(aka) >= _MAX_AKA:
            break
    exp = {}
    e = obj.get("expansions") or {}
    if isinstance(e, list):                # [{"short":…, "long":…}] or [["wp","WordPress"]]
        pairs = []
        for x in e:
            if isinstance(x, dict):
                pairs.append((x.get("short") or x.get("from"), x.get("long") or x.get("to")))
            elif isinstance(x, (list, tuple)) and len(x) == 2:
                pairs.append(tuple(x))
        e = dict(p for p in pairs if all(isinstance(v, str) for v in p))
    if isinstance(e, dict):
        for k, v in e.items():
            if not (isinstance(k, str) and isinstance(v, str)):
                continue
            k, v = k.strip(), " ".join(v.split()).strip(" .")
            if not (1 < len(k) <= 10 and 2 < len(v) <= 40) or k.lower() == v.lower():
                continue
            if len(_words(k)) != 1 or not _in_note(k, text):
                continue                   # only shorthand the person actually wrote
            if v.lower().startswith(k.lower()) and len(v) - len(k) <= 1:
                continue                   # "doc" → "docs" teaches nothing
            exp[k.lower()] = v
            if len(exp) >= _MAX_EXP:
                break
    return aka, exp


def compose_text(title: str, summary: str, aka, expansions) -> str:
    """The searchable "about" text: the agent's title and summary, other words, full forms."""
    parts = [title or "", summary or "", " · ".join(aka or [])]
    parts += [f"{k} {v}" for k, v in (expansions or {}).items()]
    return "\n".join(p for p in parts if p).strip()
