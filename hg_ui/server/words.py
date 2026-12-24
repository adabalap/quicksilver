"""One idea of a word, for every script the notes are written in.

Python's \\w leaves out combining marks, so it breaks Telugu, Hindi and other Indic
words at every vowel sign: "పెండింగ్" came out as five loose consonants. Ask (since
1.6.17) then searched for single letters, called every Telugu note a strong match,
and could not tell what a Telugu question was about. The full-text index has kept
such words whole since 1.4 (fts.FTS_TOKENIZE); this is the same rule for Python.
"""
import re

_MARKS = "\u0300-\u036f\u0591-\u05c7\u0610-\u061a\u064b-\u065f\u0670\u0900-\u0963\u0966-\u0dff\u0e31-\u0e4e\u200c\u200d"
WORD = f"(?:[^\\W_]|[{_MARKS}])+"
WORD_RE = re.compile(WORD)
WORD_APOS_RE = re.compile(f"{WORD}(?:'{WORD})?")

# Endings Telugu adds to a noun ("కారులో" in the car, "కారుకి" to the car). Longest first.
_TE_ENDINGS = ("గురించి", "నుంచి", "నుండి", "లోని", "లకు", "లను", "లతో", "లలో", "కోసం", "మీద", "తో", "లో", "కి", "కు",
               "ని", "ను", "లు", "ల", "గా")


def words(text):
    """The words of `text`, lower-cased, whole in any script."""
    return WORD_RE.findall((text or "").lower())


# A #tag typed in a note: whole in any script, hyphens kept, and only where a "#" starts a word, so
# a link's "#section", "C#" or "&#39;" is not a tag.
HASHTAG_RE = re.compile(f"(?:^|(?<=[^\\w/&#]))#((?:{WORD}|[_-])+)")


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


def te_base(w):
    """A Telugu word without its case ending, or None ("కారులో" → "కారు")."""
    if not w or not "\u0c00" <= w[0] <= "\u0c7f":
        return None
    for e in _TE_ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[:-len(e)]
    return None
