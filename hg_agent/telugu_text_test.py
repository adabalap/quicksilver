#!/usr/bin/env python3
"""Telugu titles stay Telugu.

Ask's sources showed Telugu notes titled "à°ªà±‹à°¤à°¨…". The agent's fallback
for a broken model reply un-escaped the rescued title with "unicode_escape",
which reads UTF-8 as Latin-1, and stored the result. Now: the fallback parses
the text as JSON, and the app repairs what was already stored, at start-up.

    python telugu_text_test.py          (needs ../hg_ui beside the agent)
"""
import os, sys, json, sqlite3, tempfile, importlib.util, logging
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0
def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))
def section(t): print(f"\n{Y}▸ {t}{X}")

from memos_daemon.engine import GemmaEngine, _json_unescape
TITLE = "పోతన భాగవతం: గజేంద్ర మోక్షం"
GARBLED = TITLE.encode("utf-8").decode("latin-1")

section("A broken model reply with a Telugu title")
cut = ('{"title": "' + TITLE + '", "tags": ["literature", "pothana"], '
       '"action_items": [{"task": "పద్యం చదవాలి"}], "summary": "ఒక పద్యం \\"గజేంద్ర\\"')     # cut off mid-summary
out = GemmaEngine._parse(cut)
check("the rescued title is the Telugu it was", out.get("title") == TITLE, repr(out.get("title")))
check("…and the rescued action item too", out.get("action_items") == ["పద్యం చదవాలి"], repr(out.get("action_items")))
check("escapes still become characters (\\n, \\\", \\u0c24)", _json_unescape('a\\nb \\"q\\" \\u0c24') == 'a\nb "q" త')
check("a reply cut inside an escape loses only that escape", _json_unescape("పద్యం \\u0c") == "పద్యం ")
check("an intact reply was never affected", GemmaEngine._parse(json.dumps({"title": TITLE, "tags": []}, ensure_ascii=False))["title"] == TITLE)

PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — repair part skipped")
    print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}"); sys.exit(1 if _bad else 0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "t.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
pwa.init_db()
from server.textfix import unmangle

section("Telling garbled text from real text")
check("garbled Telugu is recognised and restored", unmangle(GARBLED) == TITLE)
check("real Telugu is left alone", unmangle(TITLE) == TITLE)
check("accented Latin text is left alone (café, Zürich, naïve)", all(unmangle(w) == w for w in ("café", "Zürich", "naïve", "Ångström")))
check("plain English is left alone", unmangle("Quarterly review") == "Quarterly review")
check("a garbled word inside English is restored", unmangle("Pothana " + "పద్యం".encode().decode("latin-1")) == "Pothana పద్యం")

section("What was already stored is repaired when the app starts")
db = sqlite3.connect(dbp)
db.execute("INSERT INTO notes (id, body) VALUES ('t1', ?)", ("పోతన భాగవతం పద్యాలు",))
db.execute("INSERT INTO enrichments (note_id, title, summary, enriched_at) VALUES ('t1', ?, ?, '2026-12-13T08:00:00Z')",
           (GARBLED, "ఒక పద్యం".encode().decode("latin-1")))
db.execute("INSERT INTO action_items (id, note_id, text) VALUES ('a1', 't1', ?)", ("పద్యం చదవాలి".encode().decode("latin-1"),))
db.execute("INSERT INTO reminders (id, note_id, title) VALUES ('r1', 't1', ?)", ("సభ".encode().decode("latin-1"),))
db.execute("INSERT INTO enrichments (note_id, title, enriched_at) VALUES ('t1', 'Café notes', '2026-12-12T08:00:00Z')")
db.execute("INSERT INTO ask_requests (id, question, context_json, status) VALUES ('q1', 'Pothana', ?, 'done')",
           (json.dumps([{"id": "t1", "title": GARBLED, "text": "x"}]),))
db.commit(); db.close()
pwa.init_db()
db = sqlite3.connect(dbp)
check("the AI title is Telugu again", db.execute("SELECT title FROM enrichments WHERE enriched_at LIKE '2026-12-13%'").fetchone()[0] == TITLE)
check("…and its summary", db.execute("SELECT summary FROM enrichments WHERE enriched_at LIKE '2026-12-13%'").fetchone()[0] == "ఒక పద్యం")
check("…its action item and reminder", db.execute("SELECT text FROM action_items").fetchone()[0] == "పద్యం చదవాలి"
      and db.execute("SELECT title FROM reminders").fetchone()[0] == "సభ")
check("a real accented title is untouched", db.execute("SELECT title FROM enrichments WHERE title LIKE 'Caf%'").fetchone()[0] == "Café notes")
cl = pwa.app.test_client()
refs = cl.get("/api/ask/q1").get_json().get("retrieved") or []
check("an answer given before the fix now shows its source's Telugu title", refs and refs[0]["title"] == TITLE, str(refs[:1]))
before = [r for r in db.execute("SELECT title FROM enrichments ORDER BY rowid")]
pwa.init_db()
check("running the repair again changes nothing", [r for r in db.execute("SELECT title FROM enrichments ORDER BY rowid")] == before)

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
