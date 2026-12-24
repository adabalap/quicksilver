"""Small text helpers shared by the daemon modules."""


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        s = line.strip().lstrip("#").strip()
        if s:
            return _clip(s, 60)
    return "(untitled)"


def _clip(s: str, n: int) -> str:
    """Trim to n chars on a word boundary, adding an ellipsis if shortened."""
    s = s.strip()
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(",.;:")
    return f"{cut}…"


def local_day(stamp) -> str:
    """The person's own day for a stored (UTC) time, "YYYY-MM-DD". Until 5:30 in the morning in
    India the first ten characters of the stamp are still yesterday."""
    from datetime import datetime
    try:
        d = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
        return (d.astimezone() if d.tzinfo else d).strftime("%Y-%m-%d")
    except ValueError:
        return str(stamp or "")[:10]


# One idea of a word for every script. Python's \\w leaves out combining marks, so it broke
# Telugu and other Indic words at every vowel sign ("కారు" → "క", "ర"): related notes, duplicate
# checks and search words compared loose consonants. Same rule as the app's server/words.py.
import re as _re
_MARKS = "\u0300-\u036f\u0591-\u05c7\u0610-\u061a\u064b-\u065f\u0670\u0900-\u0963\u0966-\u0dff\u0e31-\u0e4e\u200c\u200d"
WORDCH = f"(?:[^\\W_]|[{_MARKS}])"
WORD_RE = _re.compile(WORDCH + "+")


def words(text) -> list:
    """The words of `text`, lower-cased, whole in any script."""
    return WORD_RE.findall((text or "").lower())


# A #tag typed in a note: whole in any script, hyphens kept, and only where a "#" starts a word, so
# a link's "#section", "C#" or "&#39;" is not a tag. Same rule as the app's server/words.py.
HASHTAG_RE = _re.compile(f"(?:^|(?<=[^\\w/&#]))#((?:{WORDCH}+|[_-])+)")


def hashtags(text, spaced=()):
    """The #tags typed in `text`, lower-cased. `spaced` lists existing tags with a space in them
    ("nagaram hc"): typed in full after a "#", such a tag is that tag and not its first word."""
    text, out = text or "", set()
    low = text.lower()
    longest = sorted((t.lower() for t in spaced), key=len, reverse=True)
    for m in HASHTAG_RE.finditer(text):
        at = m.start(1)
        whole = next((t for t in longest if low.startswith(t, at) and not WORD_RE.match(low, at + len(t))), None)
        t = whole or m.group(1).lower().strip("-_")
        if t:
            out.add(t)
    return out
