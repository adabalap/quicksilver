#!/usr/bin/env python3
"""Archive and unarchive are filing, not editing.

Unarchiving a note must put it back exactly as it was: same "last updated",
same place in the list, not sent back through the agent. The same holds for
archive, pin, hide, colour and the per-note switches. Only the text, your
title, or text vs checklist count as a change. And an archived note shows
the way back where you look: on its card and at the top of the note.

    python archive_test.py
"""
import os, sys, tempfile, threading, time, sqlite3
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
db_path = os.path.join(tempfile.mkdtemp(), "a.db")
qs = load_app(db_path)
cl = qs.app.test_client()
c = sqlite3.connect(db_path)

def stamp(nid, ts="2026-11-01T10:00:00.000Z"):
    c.execute("DROP TRIGGER notes_updated")
    c.execute("UPDATE notes SET updated_at=? WHERE id=?", (ts, nid))
    from server.core import notes_updated_trigger
    c.execute(notes_updated_trigger(c)); c.commit()
def upd(nid): return c.execute("SELECT updated_at FROM notes WHERE id=?", (nid,)).fetchone()[0]

print("\n▸ Filing never counts as an edit")
nid = cl.post("/api/notes", json={"body": "Passport renewal papers"}).get_json()["id"]
stamp(nid)
cl.post(f"/api/notes/{nid}/archive")
check("archiving keeps 'last updated'", upd(nid) == "2026-11-01T10:00:00.000Z", upd(nid))
r = cl.post(f"/api/notes/{nid}/archive").get_json()
check("unarchiving restores it…", r["archived"] == 0)
check("…with 'last updated' untouched", upd(nid) == "2026-11-01T10:00:00.000Z", upd(nid))
for path in ("pin", "pin", "hide", "hide"):
    cl.post(f"/api/notes/{nid}/{path}")
check("pin and hide (and back) keep it too", upd(nid) == "2026-11-01T10:00:00.000Z", upd(nid))
for col, val in (("color_idx", 3), ("no_actions", 1), ("enrich_optout", 1), ("embedding", "x"), ("visibility", "public")):
    c.execute(f"UPDATE notes SET {col}=? WHERE id=?", (val, nid)); c.commit()
check("colour, switches, visibility and embeddings keep it", upd(nid) == "2026-11-01T10:00:00.000Z", upd(nid))

print("\n▸ Real edits still count")
c.execute("UPDATE notes SET body='Passport renewal papers, photo' WHERE id=?", (nid,)); c.commit()
check("editing the text updates it", upd(nid) > "2026-11-02", upd(nid))
stamp(nid)
c.execute("UPDATE notes SET user_title='Passport' WHERE id=?", (nid,)); c.commit()
check("your own title updates it", upd(nid) > "2026-11-02", upd(nid))
stamp(nid)
c.execute("UPDATE notes SET note_type='checklist' WHERE id=?", (nid,)); c.commit()
check("turning it into a checklist updates it", upd(nid) > "2026-11-02", upd(nid))

print("\n▸ Older databases get the same rule")
old = os.path.join(tempfile.mkdtemp(), "old.db")
o = sqlite3.connect(old)
o.executescript("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT, archived INTEGER DEFAULT 0, updated_at TEXT);"
                "CREATE TRIGGER notes_updated AFTER UPDATE ON notes BEGIN UPDATE notes SET updated_at='bumped' WHERE id=NEW.id; END;")
from server.dbinit import _fix_updated_trigger
_fix_updated_trigger(o)
o.execute("INSERT INTO notes VALUES ('o1','x',0,'t0')"); o.execute("UPDATE notes SET archived=1 WHERE id='o1'"); o.commit()
check("a database without user_title is migrated and archive keeps its date",
      o.execute("SELECT updated_at FROM notes").fetchone()[0] == "t0")
sql = o.execute("SELECT sql FROM sqlite_master WHERE name='notes_updated'").fetchone()[0]
check("…watching only the content columns it has", "NEW.body IS NOT OLD.body" in sql and "user_title" not in sql, sql)
_fix_updated_trigger(o)
check("running again changes nothing", o.execute("SELECT sql FROM sqlite_master WHERE name='notes_updated'").fetchone()[0] == sql)

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (browser part skipped: playwright not installed)"); sync_playwright = None
if sync_playwright:
    PORT = 5449
    threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
    time.sleep(1.2)
    a2 = cl.post("/api/notes", json={"body": "Old electricity bill scan"}).get_json()["id"]
    stamp(a2, "2026-10-01T10:00:00.000Z")
    cl.post(f"/api/notes/{a2}/archive")
    print("\n▸ In the app")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 390, "height": 844})
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1800)
        pg.evaluate("document.getElementById('menuLayer').classList.add('on')"); pg.wait_for_timeout(300)
        pg.locator('.mitem[data-lv="archived"]').click(); pg.wait_for_timeout(1400)
        btn = pg.locator(f'article.card[data-id="{a2}"] .c-act[data-act="archive"]')
        check("in the Archive, the card's action says Unarchive", btn.count() == 1 and btn.get_attribute("aria-label") == "Unarchive")
        pg.evaluate(f"openDetail('{a2}')"); pg.wait_for_timeout(900)
        check("the note itself says it is archived, with Unarchive at the top",
              pg.locator("#dBody .arch-band").count() == 1 and pg.locator("#unarchBtn").is_visible())
        pg.locator("#unarchBtn").click(); pg.wait_for_timeout(900)
        check("Unarchive brings it back", c.execute("SELECT archived FROM notes WHERE id=?", (a2,)).fetchone()[0] == 0)
        check("…untouched: 'last updated' is still the old date", upd(a2) == "2026-10-01T10:00:00.000Z", upd(a2))
        check("…and the band is gone", pg.locator("#dBody .arch-band").count() == 0)
        b.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
