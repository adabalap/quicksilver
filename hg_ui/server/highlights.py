"""Highlight markers: invisible-character storage, stripping, and the one-time migration from the old ==text== form."""
import re

from . import marks
from .core import notes_updated_trigger, log


# ── Highlights ────────────────────────────────────────────────────────────────
# What the marks are, and how a text looks without them, is marks.py. Here: the one-time migration of the
# =={y}text== form, and short plain snippets.
HL_CHAR_OF = dict(zip(marks.PAPER, marks._A))
HL_RE = marks._PIECE
strip_hl = marks.words
_HL_CODE_SKIP = re.compile(r"(```[\s\S]*?```|`[^`\n]*`)|(?<![=!<>])==\{([ygpb])\}(?![\s=])([\s\S]*?)(?<![\s=])==(?!=)")

def _migrate_highlights(db) -> int:
    """One-time: =={c}text== -> invisible markers (code spans untouched). Keeps
    updated_at so the list order and the agent's change watermark don't move."""
    done = db.execute("SELECT value FROM settings WHERE key='hl_migrated_v2'").fetchone()
    if done:
        return 0
    rows = db.execute("SELECT id, body, updated_at FROM notes WHERE body LIKE '%=={%'").fetchall()
    todo = []
    for r in rows:
        def conv(m):
            if m.group(1) is not None:
                return m.group(1)
            return "\u2063" + HL_CHAR_OF[m.group(2)] + m.group(3) + "\u2063\u2063"
        nb = _HL_CODE_SKIP.sub(conv, r["body"] or "")
        if nb != r["body"]:
            todo.append((nb, r["updated_at"], r["id"]))
    if todo:
        db.execute("DROP TRIGGER IF EXISTS notes_updated")
        try:
            db.executemany("UPDATE notes SET body=?, updated_at=? WHERE id=?", todo)
        finally:
            db.execute(notes_updated_trigger(db))
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('hl_migrated_v2','1')")
    db.commit()
    if todo:
        log.info(f"highlights: migrated {len(todo)} note(s) to the new marker format")
    return len(todo)

def _plain_snip(text: str, n: int = 170) -> str:
    t = re.sub(r"[#*_`>=\[\]]+", "", strip_hl(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"
