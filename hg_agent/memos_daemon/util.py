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
