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


def te_base(w):
    """A Telugu word without its case ending, or None ("కారులో" → "కారు")."""
    if not w or not "\u0c00" <= w[0] <= "\u0c7f":
        return None
    for e in _TE_ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[:-len(e)]
    return None
