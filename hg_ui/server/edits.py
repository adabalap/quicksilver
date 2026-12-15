"""Is an edit cosmetic? -- one definition, shipped twice.

hg_ui (server/edits.py) and hg_agent (memos_daemon/edits.py) each carry this
file because they deploy as separate folders; edits_test checks that the two
copies are identical.

An approved note that is edited goes back through the model: a full enrichment,
tens of seconds of phone CPU. That is right when the meaning changed, and pure
waste when someone fixed "tommorow" or added a full stop. A cosmetic edit here
is deliberately narrow, so nothing a person meant is ever skipped:

  * the same lines (ignoring blank ones), and the same checkboxes, ticked or not
  * the same words, apart from at most a few that were respelled, re-cased or
    re-punctuated -- each changed word must look like its replacement
  * no word added or taken away ("will attend" -> "will not attend" is not
    cosmetic), and no digit in anything that changed (dates, times, amounts)
"""
import difflib
import re
from collections import Counter

MAX_RESPELLED = 3          # words that may change spelling in one edit
WORD_LIKENESS = 0.75       # how alike a respelled word must stay (0..1)

_WORD = re.compile(r"\w+", re.UNICODE)
_BOX = re.compile(r"^\s*[-*+]?\s*\[( |x|X)\]")


def _lines(text):
    return [ln for ln in (text or "").splitlines() if ln.strip()]


def _box(line):
    m = _BOX.match(line)
    return m.group(1).lower() if m else None


def is_cosmetic_edit(before, after, threshold=0.90):
    """True when `after` differs from `before` only by spelling, case,
    punctuation or spacing. Identical text is not an edit, so False."""
    if before is None or after is None or before == after:
        return False
    a, b = _lines(before), _lines(after)
    if len(a) != len(b):
        return False
    if [_box(x) for x in a] != [_box(x) for x in b]:
        return False
    if difflib.SequenceMatcher(None, before.casefold(), after.casefold(), autojunk=False).ratio() < threshold:
        return False
    wa = Counter(w.lower() for w in _WORD.findall(before))
    wb = Counter(w.lower() for w in _WORD.findall(after))
    gone, new = list((wa - wb).elements()), list((wb - wa).elements())
    if len(gone) != len(new) or len(new) > MAX_RESPELLED:
        return False
    if any(ch.isdigit() for w in gone + new for ch in w):
        return False
    for w in new:                              # pair each new word with the gone word it most resembles
        best = max(gone, key=lambda g: difflib.SequenceMatcher(None, g, w).ratio())
        if difflib.SequenceMatcher(None, best, w).ratio() < WORD_LIKENESS:
            return False
        gone.remove(best)
    return True


# The text the note had when the model last read it: the newest 'edit'
# revision, provided it was written after the newest enrichment. Older than
# that, missing, or a note never enriched (MAX is NULL, so nothing compares
# greater), and there is no trustworthy baseline -- the caller re-enriches.
BASELINE_SQL = (
    "SELECT r.body FROM revisions r WHERE r.note_id=? AND r.kind='edit' "
    "AND r.created_at > (SELECT MAX(enriched_at) FROM enrichments WHERE note_id=?) "
    "ORDER BY r.created_at DESC, r.rowid DESC LIMIT 1")


def baseline(db, note_id):
    row = db.execute(BASELINE_SQL, (note_id, note_id)).fetchone()
    if not row:
        return None
    return row[0] if not hasattr(row, "keys") else row["body"]
