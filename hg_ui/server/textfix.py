"""Repair text that was stored garbled: UTF-8 read as Latin-1 ("mojibake").

The agent's fallback for a broken model reply un-escaped the rescued title
with Python's "unicode_escape" codec, which reads UTF-8 bytes as Latin-1.
Every Telugu title (or summary, or action item) that went down that path was
stored as "à°ªà±‹à°¤à°¨…" instead of "పోతన". The agent is fixed
(engine._json_unescape); this undoes what is already in the database.

Safe by construction: text garbled this way consists only of characters
U+0000..U+00FF that, re-encoded as Latin-1, form valid UTF-8 with at least one
character that Latin-1 cannot hold. Genuine text never does both: "café"
re-encodes to bytes that are not valid UTF-8, and Telugu cannot be encoded as
Latin-1 at all, so neither is touched.
"""
from .core import log

# (table, key column, text column)
FIELDS = (("enrichments", "rowid", "title"), ("enrichments", "rowid", "summary"),
          ("action_items", "id", "text"), ("reminders", "id", "title"), ("reminders", "id", "description"))


def unmangle(s):
    """The original text if `s` is UTF-8 that was read as Latin-1, else `s`."""
    if not isinstance(s, str) or not s or s.isascii():
        return s
    try:
        fixed = s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s
    return fixed if fixed != s and any(ord(c) > 0xFF for c in fixed) else s


def repair(db) -> int:
    """Fix every garbled value in FIELDS; returns how many were fixed."""
    fixed = 0
    for table, key, col in FIELDS:
        try:
            rows = db.execute(f"SELECT {key}, {col} FROM {table} WHERE {col} IS NOT NULL").fetchall()
        except Exception:
            continue                      # an older database without this table
        for k, v in rows:
            good = unmangle(v)
            if good is not v and good != v:
                db.execute(f"UPDATE {table} SET {col}=? WHERE {key}=?", (good, k))
                fixed += 1
    # Answers already given keep a copy of each source's title and excerpt.
    try:
        import json
        for rid, ctx in db.execute("SELECT id, context_json FROM ask_requests WHERE context_json IS NOT NULL").fetchall():
            try:
                items = json.loads(ctx)
            except ValueError:
                continue
            changed = False
            for it in items if isinstance(items, list) else []:
                for f in ("title", "text"):
                    if isinstance(it, dict) and unmangle(it.get(f)) != it.get(f):
                        it[f] = unmangle(it[f]); changed = True
            if changed:
                db.execute("UPDATE ask_requests SET context_json=? WHERE id=?", (json.dumps(items, ensure_ascii=False), rid))
                fixed += 1
    except Exception:
        pass                              # no ask_requests table yet
    if fixed:
        db.commit()
        log.info(f"repaired {fixed} garbled title(s)/text(s) (UTF-8 that had been read as Latin-1)")
    return fixed
