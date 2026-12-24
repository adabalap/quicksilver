#!/usr/bin/env python3
"""Tags are read as they are written: whole in Telugu, with hyphens, spaces and dots; and days are
the person's own, not UTC's.

25 Dec review: "#ప్రయాణం" was stored as "ప", "#work-travel" as "work", a link's "#section" became a
tag, and Write from tags found nothing for "nagaram hc", "adabala.com" or any Telugu tag, which are
the very tags its own "Write it up" card offers.

    python tags_test.py
"""
import os, sqlite3, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, "..", "hg_agent"))
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:220]}" if detail != "" else ""))

from e2e_test import load_app
dbp = os.path.join(tempfile.mkdtemp(), "t.db")
qs = load_app(dbp); cl = qs.app.test_client()
from server.words import hashtags
from memos_daemon.util import hashtags as agent_tags
c = sqlite3.connect(dbp, timeout=10); c.row_factory = sqlite3.Row
new = lambda body: cl.post("/api/notes", json={"body": body}).get_json()
tags = lambda nid: {r[0] for r in c.execute("SELECT tag FROM tags WHERE note_id=?", (nid,))}

print("▸ Tags typed in a note")
TEXT = ("Trip #ప్రయాణం, (#work-travel) #నా_ఇల్లు\n#Start of a line, C# and issue#42, &#39; https://x.com/page#anchor "
        "https://x.com/#section\n# A heading\n## Another\n#302 #nagaram hc gate, #nagaram hcx #goa- #_draft_")
want = {"ప్రయాణం", "work-travel", "నా_ఇల్లు", "start", "302", "nagaram", "goa", "draft"}
check("whole in Telugu, hyphens kept; links, headings, C# and entities are not tags", hashtags(TEXT) == want, hashtags(TEXT))
check("a tag in use that has a space is read whole, and only when it is all there", hashtags(TEXT, ["nagaram hc"]) == want | {"nagaram hc"},
      hashtags(TEXT, ["nagaram hc"]))
check("the agent reads them the same way (it re-reads the tags on every pass)",
      agent_tags(TEXT) == hashtags(TEXT) and agent_tags(TEXT, ["nagaram hc"]) == hashtags(TEXT, ["nagaram hc"]))
check("nothing in, nothing out", hashtags("") == hashtags(None) == set() and hashtags("# - #- #_") == set(), hashtags("# - #- #_"))
n = new("కొత్త ఊరు #ప్రయాణం #work-travel")
check("saving a note stores the whole tags", tags(n["id"]) == {"ప్రయాణం", "work-travel"}, tags(n["id"]))
c.execute("INSERT INTO tags (note_id, tag) VALUES (?, 'nagaram hc')", (n["id"],)); c.commit()
cl.patch(f"/api/notes/{n['id']}", json={"body": "Gate pass #nagaram hc and #ప్రయాణం"})
check("editing keeps them, a tag with a space included", tags(n["id"]) == {"ప్రయాణం", "nagaram hc"}, tags(n["id"]))

print("\n▸ Tags already cut are put back")
c.execute("INSERT INTO notes (id, body) VALUES ('cut', 'పాత నోట్ #ప్రయాణం #home')")
c.executemany("INSERT INTO tags (note_id, tag) VALUES ('cut', ?)", [("ప",), ("home",), ("family",)]); c.commit()
before = c.execute("SELECT updated_at FROM notes WHERE id='cut'").fetchone()[0]
with qs.app.app_context():
    from server.core import get_db
    from server.textfix import repair_tags
    k1, k2 = repair_tags(get_db()), repair_tags(get_db())
check("at start-up the piece is replaced by the tag, the others stay", tags("cut") == {"ప్రయాణం", "home", "family"} and (k1, k2) == (1, 0), (tags("cut"), k1, k2))
check("…and the note is not re-dated", c.execute("SELECT updated_at FROM notes WHERE id='cut'").fetchone()[0] == before)

print("\n▸ Write from tags")
c.execute("INSERT INTO notes (id, body) VALUES ('dot', 'Exclude a category from the home page')")
c.execute("INSERT INTO tags (note_id, tag) VALUES ('dot', 'adabala.com')"); c.commit()
for t, k in (("ప్రయాణం", 2), ("nagaram hc", 1), ("adabala.com", 1), ("#Nagaram  HC", 1)):
    r = cl.get("/api/tags/scope", query_string={"t": t}).get_json()
    a = cl.post("/api/ask", json={"question": "", "mode": "write", "scope": {"tags": [t]}}).get_json()
    check(f"“{t}” finds its {k} note{'s' if k > 1 else ''}, and a draft is started", r["notes"] == k and a["status"] == "pending" and len(a["retrieved"]) == k, (r, a.get("answer")))
r = cl.get("/api/tags/scope", query_string={"t": "%"}).get_json()
check("a % is a character, not a wildcard", r["notes"] == 0, r)

print("\n▸ In the page")
from playwright.sync_api import sync_playwright
PORT = 5487
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
with sync_playwright() as pw:
    b = pw.chromium.launch(); ctx = b.new_context(viewport={"width": 393, "height": 851}, timezone_id="Asia/Kolkata", locale="en-IN")
    pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.clock.set_fixed_time("2026-12-24T20:00:00Z")          # 1:30 in the morning on the 25th, in India
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1500)
    check("a note saved offline gets the same tags the server would give it", set(pg.evaluate("t=>bodyTags(t)", TEXT)) == hashtags(TEXT), pg.evaluate("t=>bodyTags(t)", TEXT))
    pv = pg.evaluate("plainPreview('మామిడి #ప్రయాణం కొన్నాను #work-travel, see C# notes')")
    check("cards leave out the whole tag, not half of it", "ప్ర" not in pv and "travel" not in pv and "C# notes" in pv and "కొన్నాను" in pv, pv)
    pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300)
    pg.locator("#edText").fill("ఊరు #ప్ర"); pg.wait_for_timeout(500)
    check("typing a Telugu tag offers the ones in use", "#ప్రయాణం" in pg.locator("#tagSug").inner_text(), pg.locator("#tagSug").inner_text())
    pg.locator("#tagSug button").first.click(); pg.wait_for_timeout(200)
    check("…and completes it", pg.locator("#edText").input_value() == "ఊరు #ప్రయాణం ", repr(pg.locator("#edText").input_value()))
    pg.evaluate("closeOverlays(); openQuickEvent()"); pg.wait_for_timeout(300)
    check("after midnight a new event starts on today, not yesterday (UTC)", pg.locator("#evDate").input_value() == "2026-12-25", pg.locator("#evDate").input_value())
    check("…and so does every other day the page works out", pg.evaluate("localDay()") == "2026-12-25" and pg.evaluate("fuDay('2026-12-25')") == "today")
    check("no script errors", not errs, "; ".join(errs))
    b.close()
import re
js = "".join(open(os.path.join(HERE, "static", "js", f), encoding="utf-8").read() for f in sorted(os.listdir(os.path.join(HERE, "static", "js"))))
check("no page code takes a day from a UTC time", not re.search(r"toISOString\(\)\.(slice|substr|substring|split)\(", js))

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
