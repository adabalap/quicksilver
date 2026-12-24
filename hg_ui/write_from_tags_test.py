#!/usr/bin/env python3
"""Write from tags: a note drafted from the notes chosen by tag.

"All tags that contain #work", or "#work, #gcc, #citizens": the notes are
picked by tag (a term matches every tag containing it; Any or All of the
terms), newest first, and handed to the same on-device section writer as
Write. Nothing here calls a model: the request is queued exactly like Write.

    python write_from_tags_test.py      (SHOTS=dir to save a screenshot)
"""
import json, os, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
db_path = os.path.join(tempfile.mkdtemp(), "w.db")
qs = load_app(db_path)
cl = qs.app.test_client()
import sqlite3
c = sqlite3.connect(db_path)

def note(body, tags, days_ago, hidden=0):
    nid = cl.post("/api/notes", json={"body": body}).get_json()["id"]
    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - days_ago * 86400))
    c.execute("UPDATE notes SET created_at=?, hidden=? WHERE id=?", (ts, hidden, nid))
    for t in tags: c.execute("INSERT INTO tags (note_id, tag) VALUES (?, ?)", (nid, t))
    c.commit()
    return nid

N = {
    "w1": note("Sprint review for the infra team", ["work"], 1),
    "w2": note("Hyderabad trip for the offsite", ["work-travel"], 2),
    "g1": note("GCC hiring plan for the India hub", ["gcc", "work"], 3),
    "c1": note("Citizens leadership visit agenda", ["citizens"], 4),
    "h1": note("Grocery list", ["home"], 5),
    "hw": note("Kid's homework schedule", ["homework"], 6),
    "u1": note("A tag with an underscore", ["work_life"], 7),
    "x1": note("Hidden work note", ["work"], 8, hidden=1),
}

def scope(*terms, match="any"):
    from urllib.parse import quote
    q = "&".join("t=" + quote(t) for t in terms)
    return cl.get(f"/api/tags/scope?{q}&match={match}").get_json()

print("\n▸ Which notes a set of tags picks")
r = scope("work")
tags = {t["tag"] for t in r["tags"]}
check("'work' picks every tag containing it (#work, #work-travel, #homework, #work_life)",
      tags == {"work", "work-travel", "homework", "work_life"} and r["notes"] == 5, f"{tags} {r['notes']}")
check("…but never a hidden note", r["notes"] == 5)
r = scope("#Work")
check("a leading # and capitals are ignored", r["terms"] == ["work"] and r["notes"] == 5, str(r["terms"]))
r = scope("gcc", "citizens")
check("Any: notes with a tag for either term", r["notes"] == 2 and r["match"] == "any")
r = scope("work", "gcc", match="all")
check("All: only notes with a tag for every term", r["notes"] == 1)
r = scope("work_")
check("'_' is a letter, not a wildcard", r["notes"] == 1 and [t["tag"] for t in r["tags"]] == ["work_life"], str(r))
r = scope("nothing-like-this")
check("no match: zero notes, no tags", r["notes"] == 0 and r["tags"] == [])
r = scope(*[f"t{i}" for i in range(12)])
check("at most 8 terms", len(r["terms"]) == 8)

print("\n▸ Drafting")
res = cl.post("/api/ask", json={"mode": "write", "question": "", "scope": {"tags": ["gcc", "citizens"], "match": "any"}}).get_json()
check("a draft is queued for the on-device writer", res.get("status") == "pending" and res.get("mode") == "write", str(res)[:200])
row = c.execute("SELECT * FROM ask_requests WHERE id=?", (res["request_id"],)).fetchone()
ctx = json.loads(row[2]) if row else []
cols = [d[1] for d in c.execute("PRAGMA table_info(ask_requests)")]
row = dict(zip(cols, row)) if row else {}
got = [e["id"] for e in json.loads(row.get("context_json") or "[]")]
check("…with exactly the tagged notes, newest first", got == [N["g1"], N["c1"]], str(got))
check("…and a request to bring them together when none was typed", "brings these notes together" in (row.get("question") or ""), row.get("question"))
check("…the reply says what it was written from", res.get("scope") == {"terms": ["gcc", "citizens"], "match": "any", "total": 2, "shown": 2}, str(res.get("scope")))
check("…full note text goes to the writer, not a snippet", all(e.get("text") for e in json.loads(row["context_json"])))
res = cl.post("/api/ask", json={"mode": "write", "question": "A one-page brief for my manager",
                                "scope": {"tags": ["work"], "match": "any"}}).get_json()
row = c.execute("SELECT question FROM ask_requests WHERE id=?", (res["request_id"],)).fetchone()
check("what you type is what it writes", row[0] == "A one-page brief for my manager", row[0])
for i in range(20): note(f"Work log {i}", ["work"], 0.01 * (i + 1))
res = cl.post("/api/ask", json={"mode": "write", "question": "", "scope": {"tags": ["work"]}}).get_json()
check("many notes: the newest 14 are read, and it says so", res["scope"]["total"] == 25 and res["scope"]["shown"] == 14
      and len(res["retrieved"]) == 14, str(res["scope"]))
res = cl.post("/api/ask", json={"mode": "write", "question": "", "scope": {"tags": ["zzz"]}}).get_json()
check("nothing tagged: answered at once, no model call", res["status"] == "done" and "zzz" in res["answer"], res.get("answer"))
r = cl.post("/api/ask", json={"mode": "write", "question": "", "scope": {"tags": []}})
check("no tags at all is refused", r.status_code == 400)
res = cl.post("/api/ask", json={"mode": "notes", "question": "hiring plan", "scope": {"tags": ["home"]}}).get_json()
check("a scope only applies to Write (Ask stays a search)", res.get("scope") is None)

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (browser part skipped: playwright not installed)"); sync_playwright = None
if sync_playwright:
    PORT = 5447
    threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
    time.sleep(1.2)
    print("\n▸ In the app")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        posted = []
        pg.on("request", lambda rq: rq.url.endswith("/api/ask") and rq.method == "POST" and posted.append(rq.post_data_json))
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(2000)
        pg.evaluate("document.getElementById('menuLayer').classList.add('on')"); pg.wait_for_timeout(300)
        check("the menu has 'Draft from tags'", pg.locator("#draftTagsItem").count() == 1)
        pg.locator("#draftTagsItem").click(); pg.wait_for_timeout(600)
        check("…which opens Write at the tag box", pg.locator("#aspIn").count() == 1
              and pg.evaluate("document.activeElement && document.activeElement.id") == "aspIn")
        check("Write offers 'Or write from tags'", pg.locator(".asp").count() == 1 and pg.locator("#aspIn").is_visible())
        check("…starting from your most used tags", pg.locator("[data-asp-add]").count() >= 3)
        check("…and nothing to draft until a tag is picked", pg.locator("#aspGo").is_disabled())
        pg.locator("[data-asp-add='gcc']").click(); pg.wait_for_timeout(500)
        check("tapping a tag adds it", pg.locator("#aspIn").input_value() == "gcc")
        pg.fill("#aspIn", "gcc, citizens"); pg.wait_for_timeout(700)
        prev = pg.locator("#aspPrev").inner_text()
        check("typing tags previews how many notes they pick", "2 notes" in prev, prev)
        check("…and the button says so", pg.locator("#aspGo").inner_text() == "Draft a note from 2 notes" and not pg.locator("#aspGo").is_disabled())
        pg.locator("[data-asp-match='all']").click(); pg.wait_for_timeout(600)
        prev = pg.locator("#aspPrev").inner_text()
        check("All of these narrows it (no note has both)", "No notes have" in prev and pg.locator("#aspGo").is_disabled(), prev)
        pg.locator("[data-asp-match='any']").click(); pg.wait_for_timeout(600)
        if os.environ.get("SHOTS"): pg.screenshot(path=os.path.join(os.environ["SHOTS"], "write-from-tags.png"), full_page=True)
        pg.locator("#aspGo").click(); pg.wait_for_timeout(1200)
        check("Draft sends the tags to Write", posted and posted[-1].get("scope") == {"tags": ["gcc", "citizens"], "match": "any"}
              and posted[-1].get("mode") == "write", str(posted[-1:]))
        q = pg.locator(".ask-q").first.inner_text() if pg.locator(".ask-q").count() else ""
        check("…and the turn names what it is written from", "#gcc or #citizens" in q, q)
        b.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
