"""Full-text search index (FTS5) setup and tokenizer migration."""

import re

from .core import log


# Module flag: does this SQLite build have FTS5? Set by _init_fts. Search
# consults it to pick the FTS path vs the LIKE fallback, so a build WITHOUT FTS5
# (some Termux/Android SQLite builds) still searches, just without ranking.
HAS_FTS5 = False
HAS_ABOUT_FTS = False     # notes_about_fts over note_aka (what the agent says a note is about)

# FTS5's default unicode61 tokenizer treats combining marks (Unicode Mn/Mc) as
# separators, which shatters Indic-script words at every vowel sign: Telugu
# "గమనికల" (of-notes) is indexed as "గమన" + "కల", so a search for "కల" (dream)
# wrongly matches it. Adding Mn/Mc to the token categories keeps words whole.
# It's a strict superset of the default (L* N* Co), so English is unaffected.
FTS_TOKENIZE = "unicode61 categories 'L* N* Mn Mc Co'"

# Colour marks (marks.py) are invisible characters, and the tokenizer takes them for word breaks: with "Dus"
# of "Duster" in red, a search for Duster found nothing. So the index reads the notes through this view, without
# them. Plain replace() and no function of ours: the agent's connection fires these triggers too.
def _unmarked(col):
    for c in range(0x2060, 0x2065):
        col = f"replace({col},char({c}),'')"
    return col

_FTS_VIEW = f"CREATE VIEW IF NOT EXISTS notes_plain AS SELECT rowid AS rid, {_unmarked('body')} AS body FROM notes"
_FTS_FROM = "body, content='notes_plain', content_rowid='rid'"

def _migrate_fts_tokenizer(db) -> bool:
    """Create notes_fts with the Indic-safe tokenizer over the unmarked text, upgrading an existing
    index built with the old default tokenizer or over the raw text (before 1.10). Returns True when the index was (re)created
    and therefore needs a rebuild. Falls back to the default tokenizer on SQLite
    builds too old to know the `categories` option, so FTS is never lost."""
    row = db.execute("SELECT sql FROM sqlite_master WHERE name='notes_fts'").fetchone()
    existing = (row[0] if row and not hasattr(row, "keys") else (row["sql"] if row else None))
    db.execute(_FTS_VIEW)
    if existing and "categories" in existing and "notes_plain" in existing:
        return False                      # already migrated
    if existing:
        # An older index: drop it and its sync triggers (recreated below).
        for trig in ("notes_fts_ai", "notes_fts_ad", "notes_fts_au"):
            db.execute(f"DROP TRIGGER IF EXISTS {trig}")
        db.execute("DROP TABLE notes_fts")
    try:
        db.execute("CREATE VIRTUAL TABLE notes_fts USING fts5("
                   f'{_FTS_FROM}, tokenize="{FTS_TOKENIZE}")')
    except Exception as e:
        log.info(f"FTS5 without categories option ({e}); using default tokenizer.")
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5("
                   f"{_FTS_FROM})")
    return True

def _init_fts(db):
    """Create the FTS5 full-text index + sync triggers, if the build supports it.

    Search over note bodies used to be `LIKE %q%` — a full table scan, unranked,
    that degrades linearly (dead at 100k). FTS5 gives an inverted index with BM25
    ranking. But FTS5 is a compile-time option and some SQLite builds lack it, so
    this is entirely optional: on failure we leave HAS_FTS5 False and search
    falls back to LIKE. Never fatal.
    """
    global HAS_FTS5
    try:
        # Body-only index. Keeping it to one column makes the sync triggers
        # trivially correct (no title/tags mismatch to corrupt the external-
        # content index), and body is where nearly all searchable text lives.
        # Title/tags still participate in search via the keyword-id union in the
        # search endpoint, so nothing is lost.
        migrated = _migrate_fts_tokenizer(db)
    except Exception as e:
        log.info(f"FTS5 unavailable ({e}); search will use LIKE fallback.")
        HAS_FTS5 = False
        return
    HAS_FTS5 = True
    # With an external content view, FTS reads the body straight from the notes table;
    # triggers only need to tell it which rowids changed. This is the canonical,
    # corruption-proof external-content pattern from the SQLite docs.
    try:
        new, old = _unmarked("new.body"), _unmarked("old.body")
        db.executescript(f"""
        CREATE TRIGGER IF NOT EXISTS notes_fts_ai AFTER INSERT ON notes BEGIN
          INSERT INTO notes_fts (rowid, body) VALUES (new.rowid, {new});
        END;
        CREATE TRIGGER IF NOT EXISTS notes_fts_ad AFTER DELETE ON notes BEGIN
          INSERT INTO notes_fts (notes_fts, rowid, body) VALUES ('delete', old.rowid, {old});
        END;
        CREATE TRIGGER IF NOT EXISTS notes_fts_au AFTER UPDATE OF body ON notes BEGIN
          INSERT INTO notes_fts (notes_fts, rowid, body) VALUES ('delete', old.rowid, {old});
          INSERT INTO notes_fts (rowid, body) VALUES (new.rowid, {new});
        END;
        """)
    except Exception as e:
        log.info(f"FTS triggers not created ({e}).")
    # Backfill from existing notes via 'rebuild' (canonical for external-content
    # FTS). We can't gate on `SELECT COUNT(*) FROM notes_fts` — for an external-
    # content table that returns the CONTENT table's row count even when the
    # index itself is empty, so it would falsely look "already built". Instead we
    # probe the index directly and rebuild if a known-present term finds nothing.
    needs_build = migrated
    probe = db.execute("SELECT body FROM notes WHERE body != '' LIMIT 1").fetchone()
    if probe and not needs_build:
        body = re.sub("[\u2060-\u2064]", "", (probe[0] if not hasattr(probe, "keys") else probe["body"]) or "")
        # Split on whitespace and trim punctuation — NOT on \W, which treats
        # Telugu/Indic vowel signs (combining marks) as separators and would
        # hand the index a mangled fragment to look for.
        term = ((body or "").split() or [""])[0].strip(".,;:!?()[]{}\"'“”‘’-–—/\\")
        if term:
            try:
                hit = db.execute("SELECT 1 FROM notes_fts WHERE notes_fts MATCH ? LIMIT 1",
                                 ('"' + term.replace('"', '""') + '"',)).fetchone()
                needs_build = hit is None
            except Exception:
                needs_build = True
    if needs_build:
        db.execute("INSERT INTO notes_fts (notes_fts) VALUES ('rebuild')")
        db.commit()
    return


def _init_about_fts(db):
    """Index what the agent says each note is about (note_aka.text: title, summary,
    other words, full forms of shorthand) for keyword search.

    note_aka is written by the agent (about.py); rows are created here too, from
    the title and summary notes already have, so those are searchable at once and
    the agent fills in the other words in the background. External-content FTS
    with sync triggers, like notes_fts. The agent upserts (never REPLACE), so the
    update trigger fires. Never fatal: without it search uses the body alone."""
    global HAS_ABOUT_FTS
    HAS_ABOUT_FTS = False
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS note_aka (
            id INTEGER PRIMARY KEY,
            note_id TEXT NOT NULL UNIQUE REFERENCES notes(id) ON DELETE CASCADE,
            aka TEXT NOT NULL DEFAULT '[]', expansions TEXT NOT NULL DEFAULT '{}',
            text TEXT NOT NULL DEFAULT '', src_hash TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            made_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))""")
    except Exception as e:
        log.info(f"note_aka not created ({e}).")
        return
    if not HAS_FTS5:
        return
    fresh = not db.execute("SELECT 1 FROM sqlite_master WHERE name='notes_about_fts'").fetchone()
    try:
        if fresh:
            try:
                db.execute("CREATE VIRTUAL TABLE notes_about_fts USING fts5("
                           "text, content='note_aka', content_rowid='id', "
                           f'tokenize="{FTS_TOKENIZE}")')
            except Exception:
                db.execute("CREATE VIRTUAL TABLE notes_about_fts USING fts5("
                           "text, content='note_aka', content_rowid='id')")
        db.executescript("""
        CREATE TRIGGER IF NOT EXISTS note_aka_ai AFTER INSERT ON note_aka BEGIN
          INSERT INTO notes_about_fts (rowid, text) VALUES (new.id, new.text);
        END;
        CREATE TRIGGER IF NOT EXISTS note_aka_ad AFTER DELETE ON note_aka BEGIN
          INSERT INTO notes_about_fts (notes_about_fts, rowid, text) VALUES ('delete', old.id, old.text);
        END;
        CREATE TRIGGER IF NOT EXISTS note_aka_au AFTER UPDATE OF text ON note_aka BEGIN
          INSERT INTO notes_about_fts (notes_about_fts, rowid, text) VALUES ('delete', old.id, old.text);
          INSERT INTO notes_about_fts (rowid, text) VALUES (new.id, new.text);
        END;
        """)
        # Notes enriched before this (or since the agent last ran): their title and
        # summary now, the other words when the agent gets to them.
        db.execute("""
            INSERT INTO note_aka (note_id, text)
            SELECT n.id, TRIM(COALESCE(e.title,'') || char(10) || COALESCE(e.summary,''))
            FROM notes n JOIN enrichments e ON e.id = (
                SELECT e2.id FROM enrichments e2 WHERE e2.note_id = n.id
                ORDER BY e2.enriched_at DESC, e2.rowid DESC LIMIT 1)
            WHERE NOT EXISTS (SELECT 1 FROM note_aka a WHERE a.note_id = n.id)
              AND TRIM(COALESCE(e.title,'') || COALESCE(e.summary,'')) <> ''""")
        if fresh:
            db.execute("INSERT INTO notes_about_fts (notes_about_fts) VALUES ('rebuild')")
        db.commit()
        HAS_ABOUT_FTS = True
    except Exception as e:
        log.info(f"about index not created ({e}); search uses note text alone.")
        try:
            db.rollback()
        except Exception:
            pass
