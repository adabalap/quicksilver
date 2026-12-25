#!/usr/bin/env python3
"""The agent reads words and gives back words; colours and drawings in a note survive both.

    python marks_test.py

The rules of marks.py itself are tested in ../hg_ui/marks_test.py. Needs ../hg_ui/schema.sql.
"""
import os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCHEMA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "schema.sql"))
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond:
        _ok += 1; print(f"  \033[32m✓\033[0m {name}")
    else:
        _bad += 1; print(f"  \033[31m✗ {name}\033[0m" + (f"  → {detail}" if detail != "" else ""))


if not os.path.exists(SCHEMA):
    print("hg_ui/schema.sql not found beside the agent — marks tests skipped")
    sys.exit(0)

import sqlite3
from memos_daemon import marks as M
from memos_daemon.anchor import content_hash
from memos_daemon.qs_client import QuicksilverClient

path = os.path.join(tempfile.mkdtemp(), "m.db")
db = sqlite3.connect(path); db.row_factory = sqlite3.Row
db.executescript(open(SCHEMA).read())
for col in ("protected INTEGER NOT NULL DEFAULT 0", "archived INTEGER NOT NULL DEFAULT 0",
            "hidden INTEGER NOT NULL DEFAULT 0", "is_daily INTEGER NOT NULL DEFAULT 0"):
    try: db.execute(f"ALTER TABLE notes ADD COLUMN {col}")
    except sqlite3.OperationalError: pass
try: db.execute("ALTER TABLE enrichments ADD COLUMN user_polish INTEGER NOT NULL DEFAULT 0")
except sqlite3.OperationalError: pass
db.commit()
qc = QuicksilverClient(path)

RED, D = 1, "![drawing](att:Ab12Cd34Ef)"
PLAIN = f"renew insurence of duster\n{D}\ncall ravi"


def red(text, word):
    p = bytearray(len(text)); i = text.index(word); p[i:i + len(word)] = bytes([RED]) * len(word)
    return M.build(text, p)


def seen(body):
    t, p = M.parse(body)
    return {t[s:e]: v for s, e, v in M._runs(p)}


def add(nid, body):
    db.execute("INSERT INTO notes (id, body) VALUES (?,?)", (nid, body))
    db.execute("INSERT OR IGNORE INTO note_state (note_id, status) VALUES (?, 'raw')", (nid,)); db.commit()


body = lambda nid: db.execute("SELECT body FROM notes WHERE id=?", (nid,)).fetchone()[0]
offer = lambda nid: db.execute("SELECT polished FROM enrichments WHERE note_id=?", (nid,)).fetchone()[0]
WORDS = "renew insurence of duster\ncall ravi"
TIDY = "Renew the insurance of the Duster.\n\nCall Ravi."
OUT = {"title": "Renewal", "tags": ["car"], "summary": "Renew it.", "polished": TIDY}

print("\n▸ What the agent is given")
add("n1", red(PLAIN, "insurence"))
check("words, nothing else", qc.get_memo("n1")["content"] == WORDS, repr(qc.get_memo("n1")["content"]))
check("a colour or a drawing is no change to it", content_hash(body("n1")) == content_hash(WORDS))

print("\n▸ What it gives back")
check("the write works", qc.write_enrichment("n1", dict(OUT)) is not False)
check("the version offered for review has your colour and drawing", M.words(offer("n1")) == TIDY and seen(offer("n1")) == {"insurance": RED}
      and M.drawings(offer("n1")) == ["Ab12Cd34Ef"], repr(offer("n1")))
check("…the note itself is untouched", body("n1") == red(PLAIN, "insurence"))
db.execute("UPDATE notes SET body=? WHERE id='n1'", (red(PLAIN, "ravi"),)); db.commit()      # recoloured since
got = qc.adopt_polished("n1")
check("approved: the colours are as they are now, not as they were", seen(body("n1")) == {"Ravi": RED} and M.drawings(body("n1")) == ["Ab12Cd34Ef"], repr(body("n1")))
check("…and what it goes on working with is words", got == TIDY, repr(got))

add("n2", red(PLAIN, "duster"))
qc.update_content("n2", WORDS + "\nadded by the agent")
check("words it writes into a note leave the rest as it was", M.words(body("n2")) == WORDS + "\nadded by the agent" and seen(body("n2")) == {"duster": RED}
      and M.drawings(body("n2")) == ["Ab12Cd34Ef"], repr(body("n2")))

add("n3", WORDS); qc.write_enrichment("n3", dict(OUT))
check("a plain note stays plain", offer("n3") == TIDY and qc.adopt_polished("n3") == TIDY and body("n3") == TIDY)

print("\n▸ A drawing alone has nothing to read")
from datetime import datetime, timedelta, timezone
from memos_daemon import daybrief, insights
now = datetime.now(timezone.utc)
ago = lambda d: (now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
D2 = "![drawing](att:Zz12Cd34Ef)"
for nid, b, d in (("d1", D, 1), ("d2", f"{D}\n{D2}", 60), ("w1", f"{D}\nThe plumber comes on Friday morning, keep the keys ready", 60)):
    add(nid, b); db.execute("UPDATE notes SET created_at=? WHERE id=?", (ago(d), nid)); db.execute("INSERT INTO tags (note_id, tag) VALUES (?, 'home')", (nid,))
db.commit()
got = [r["id"] for r in daybrief.gather(db, now)["recent"]]
check("the morning brief passes it over", "d1" not in got and "n3" in got, got)
week = insights.gather(db, now)
check("so does Revisit, but not a note with words under its drawing", [r["id"] for r in week["revisit"]] == ["w1"], week["revisit"])

print(f"\n{_ok}/{_ok + _bad} passed" + ("  all green ✨" if not _bad else ""))
sys.exit(1 if _bad else 0)
