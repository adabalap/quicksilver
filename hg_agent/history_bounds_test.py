#!/usr/bin/env python3
"""History tables stay bounded, and nothing anyone can see or rely on is lost.

Three tables were only ever inserted into:
  enrichments   a full row (title, summary, the polished rewrite) per run; every reader takes the newest
  revisions     a row per edit, restore and merge; the history sheet shows the newest 30
  ask_requests  a row per question, with the note excerpts given to the model; read only while open

    python history_bounds_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, json, sqlite3, tempfile, importlib.util, logging, threading
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))


def section(t): print(f"\n{Y}▸ {t}{X}")


PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — skipped"); sys.exit(0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "h.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
pwa.init_db()
cl = pwa.app.test_client()
from memos_daemon import qs_client as qc
import server.core as uicore

db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row
c = qc.QuicksilverClient(dbp)


def n(sql, *a): return db.execute(sql, a).fetchone()[0]


section("The app and the agent prune revisions the same way")
check("one SQL statement, shared by both", qc.PRUNE_REVISIONS_SQL == uicore.PRUNE_REVISIONS_SQL)
check("…with the same limit", qc.REVISIONS_KEPT == uicore.REVISIONS_KEPT)

section("Enrichments: the newest two per note")
db.execute("INSERT INTO notes (id, body) VALUES ('e1', 'Plan the Hampi trip')")
db.execute("INSERT INTO note_state (note_id, status) VALUES ('e1', 'raw')"); db.commit()
for i in range(6):
    c.write_enrichment("e1", {"title": f"Hampi plan v{i}", "summary": "s", "tags": [], "action_items": []}, "approved")
check("six runs leave two rows", n("SELECT COUNT(*) FROM enrichments WHERE note_id='e1'") == 2,
      str(n("SELECT COUNT(*) FROM enrichments WHERE note_id='e1'")))
check("…and the newest is the one shown", cl.get("/api/notes/e1").get_json()["enrichment"]["title"] == "Hampi plan v5")

section("Revisions: the newest 30, and always the newest edit")
db.execute("INSERT INTO notes (id, body) VALUES ('r1', 'v0')")
db.execute("INSERT INTO note_state (note_id, status) VALUES ('r1', 'approved')"); db.commit()
for i in range(1, 41):
    cl.patch("/api/notes/r1", json={"body": f"v{i}"})
    db.execute("UPDATE note_state SET status='approved' WHERE note_id='r1'"); db.commit()
check("forty edits keep thirty versions", n("SELECT COUNT(*) FROM revisions WHERE note_id='r1'") == 30,
      str(n("SELECT COUNT(*) FROM revisions WHERE note_id='r1'")))
hist = cl.get("/api/notes/r1/revisions").get_json()["revisions"]
check("…which are exactly the thirty the history sheet shows", [h["body"] for h in hist] == [f"v{i}" for i in range(39, 9, -1)],
      str([h["body"] for h in hist][:3]))
db.execute("INSERT INTO notes (id, body) VALUES ('r2', 'mine')")
db.execute("INSERT INTO note_state (note_id, status) VALUES ('r2', 'approved')")
db.execute("INSERT INTO revisions (id, note_id, body, kind, created_at) VALUES ('edit0', 'r2', 'my words', 'edit', '2026-01-01T00:00:00.000Z')")
for i in range(35):
    db.execute("INSERT INTO revisions (id, note_id, body, kind, created_at) VALUES (?, 'r2', ?, 'pre_adopt', ?)",
               (f"pa{i}", f"x{i}", f"2026-02-{i % 28 + 1:02d}T00:00:{i:02d}.000Z"))
db.commit()
gone = c.prune_history()
check("the sweep trims a note written before pruning existed", n("SELECT COUNT(*) FROM revisions WHERE note_id='r2'") == 31,
      str(n("SELECT COUNT(*) FROM revisions WHERE note_id='r2'")))
check("…and keeps the person's newest edit, however old: the note stays protected from rewrites",
      n("SELECT COUNT(*) FROM revisions WHERE id='edit0'") == 1)
check("so the agent still sees the note as edited by its owner",
      db.execute("SELECT 1 FROM revisions WHERE note_id='r2' AND kind='edit' LIMIT 1").fetchone() is not None)

section("Finished questions after 30 days; open ones never")
old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
new = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
for rid, st, at in (("q-old-done", "done", old), ("q-old-err", "error", old), ("q-old-open", "pending", old),
                    ("q-new-done", "done", new)):
    db.execute("INSERT INTO ask_requests (id, question, context_json, status, created_at) VALUES (?,?,?,?,?)",
               (rid, "q", json.dumps([{"id": "e1", "text": "x" * 500}]), st, at))
db.commit()
gone = c.prune_history()
left = {r[0] for r in db.execute("SELECT id FROM ask_requests")}
check("old answered and failed questions go", "q-old-done" not in left and "q-old-err" not in left, str(left))
check("…an open one stays, however old, so its answer can still arrive", "q-old-open" in left)
check("…and recent ones stay", "q-new-done" in left)
check("a second sweep finds nothing more to do", not any(c.prune_history().values()))

section("Bloat that existed before")
db.execute("INSERT INTO notes (id, body) VALUES ('b1', 'old note')"); db.commit()
for i in range(12):
    db.execute("INSERT INTO enrichments (id, note_id, title, enriched_at) VALUES (?, 'b1', ?, ?)",
               (f"old{i}", f"t{i}", f"2026-03-{i + 1:02d}T00:00:00.000Z"))
db.commit()
c.prune_history()
kept = [r[0] for r in db.execute("SELECT title FROM enrichments WHERE note_id='b1' ORDER BY enriched_at DESC")]
check("an existing pile of enrichments is trimmed to the newest two", kept == ["t11", "t10"], str(kept))

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
