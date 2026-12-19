#!/usr/bin/env python3
"""A re-extracted task is the same task: re-enriching a note keeps each task's
id, age and done state (v1.6.8). Before, every run deleted and re-inserted the
rows, so a 35-day-old task showed as "10m" on the brief, a Done tapped on the
widget pointed at an id that no longer existed, and ticked-off tasks came back.

Runs against hg_ui's real schema.sql."""
import os, sqlite3, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
G, R, X = "\033[32m", "\033[31m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond:
        _ok += 1; print(f"  {G}✓{X} {name}")
    else:
        _bad += 1; print(f"  {R}✗ {name}{X}" + (f"\n      {detail}" if detail else ""))


tmp = tempfile.mkdtemp()
db_path = os.path.join(tmp, "notes.db")
schema = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hg_ui", "schema.sql")
con = sqlite3.connect(db_path); con.executescript(open(schema).read())
try:      # hg_ui adds this by migration at start-up
    con.execute("ALTER TABLE enrichments ADD COLUMN user_polish INTEGER NOT NULL DEFAULT 0")
except sqlite3.OperationalError:
    pass
con.execute("INSERT INTO notes (id, body) VALUES ('n1', 'Renew the Vi SIM. Book train tickets.')")
con.commit(); con.close()

from memos_daemon.qs_client import QuicksilverClient
qc = QuicksilverClient(db_path=db_path, webhook_url="")


def enrich(tasks):
    qc.write_enrichment("n1", {"title": "T", "summary": "s", "polished": "p", "confidence": 0.9,
                               "priority": "low", "tags": [], "corrections": [],
                               "action_items": [{"task": t, "category": "personal", "blocked_by": ""} for t in tasks]})


def rows():
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    out = {r["text"]: dict(r) for r in c.execute("SELECT * FROM action_items WHERE note_id='n1'")}
    c.close(); return out


enrich(["Renew the Vi SIM", "Book train tickets"])
first = rows()
c = sqlite3.connect(db_path)
c.execute("UPDATE action_items SET created_at='2026-11-15T09:00:00.000Z' WHERE text='Renew the Vi SIM'")
c.execute("UPDATE action_items SET done=1, done_at='2026-12-01T10:00:00Z' WHERE text='Book train tickets'")
c.commit(); c.close()

enrich(["Renew the Vi SIM", "Book train tickets", "Pay the deposit"])
second = rows()
check("the same task keeps its id (the brief's Done finds it)",
      second["Renew the Vi SIM"]["id"] == first["Renew the Vi SIM"]["id"], str(second))
check("…and its age (35 days stays 35 days, not '10m')",
      second["Renew the Vi SIM"]["created_at"] == "2026-11-15T09:00:00.000Z", second["Renew the Vi SIM"]["created_at"])
check("a done task stays done", second["Book train tickets"]["done"] == 1 and second["Book train tickets"]["done_at"])
check("a new task is new: fresh id, not done", second["Pay the deposit"]["done"] == 0
      and second["Pay the deposit"]["id"] not in {r["id"] for r in first.values()})
check("matching ignores case and a trailing full stop",
      (enrich(["renew the vi sim.", "Book train tickets"]) or True)
      and rows()["renew the vi sim."]["id"] == first["Renew the Vi SIM"]["id"])
enrich(["Book train tickets"])
check("a task the model no longer finds is gone", set(rows()) == {"Book train tickets"}, str(set(rows())))
enrich(["Renew the Vi SIM", "Book train tickets"])
check("…and if it comes back later it is new (nothing to carry over)",
      rows()["Renew the Vi SIM"]["id"] != first["Renew the Vi SIM"]["id"])

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
