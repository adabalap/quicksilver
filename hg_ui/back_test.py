#!/usr/bin/env python3
"""The phone's Back button: one press closes one thing, and only a press of yours closes anything.

    python back_test.py

A layer closed on the screen (its arrow, Save, a tap outside) takes its step out of the browser's history itself. That step
back arrives late on a busy phone; it must never close what was opened in the meantime. Needs Playwright.
"""
import os, sys, tempfile, threading, time

os.chdir(os.path.dirname(os.path.abspath(__file__)))
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("Playwright not installed — skipped"); sys.exit(0)
from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "b.db")); cl = qs.app.test_client()
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond:
        _ok += 1; print(f"  \033[32m✓\033[0m {name}")
    else:
        _bad += 1; print(f"  \033[31m✗ {name}\033[0m" + (f"  → {detail}" if detail != "" else ""))


PORT = 5496
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
nid = cl.post("/api/notes", json={"body": "Paint for the kitchen\nmatte, not gloss"}).get_json()["id"]

with sync_playwright() as pw:
    pg = pw.chromium.launch().new_page(viewport={"width": 393, "height": 851}); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto("data:text/html,before"); pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1000)
    J, wait = pg.evaluate, pg.wait_for_timeout
    on = lambda i: J("i => $(i).classList.contains('on')", i)
    level = lambda: J("[_depth(), _openLayers()]")                     # steps in the history, open layers
    late = lambda ms: J("ms => { const g = History.prototype.go; window.__go ??= g; history.go = ms ? n => setTimeout(() => window.__go.call(history, n), ms) : n => window.__go.call(history, n); }", ms)

    print("▸ One press, one layer")
    J("n => openDetail(n)", nid); wait(400); J("openEditor('edit', S.cur)"); wait(300)
    check("a note, the editor over it: two steps", level() == [2, 2], level())
    pg.go_back(); wait(600); check("Back: the editor closes, the note is there", not on("edLayer") and on("dSheet") and level() == [1, 1], level())
    pg.go_back(); wait(400); check("Back: the notes", not on("dSheet") and level() == [0, 0], level())
    pg.locator("#burgerBtn").click(); wait(300); J("(() => { $('menuLayer').classList.remove('on'); $('trashSheet').classList.add('on'); })()"); wait(400)
    check("the menu opens a page: that is one step, not two", level() == [1, 1], level())
    pg.go_back(); wait(300); check("Back closes it, and no press is left that does nothing", not on("trashSheet") and level() == [0, 0], level())
    J("n => openDetail(n)", nid); wait(300); J("openEditor('edit', S.cur)"); wait(300); pg.locator("#edDone").click(); wait(600)
    check("closed by its arrow, with a note under it: its step is gone too", on("dSheet") and level() == [1, 1], level())
    J("closeDetail()"); wait(300); check("all closed on the screen", level() == [0, 0], level())

    print("\n▸ The step back arrives late")
    late(250); J("n => openDetail(n)", nid); wait(400); J("closeDetail()"); wait(60); J("openEditor('new')"); wait(900)
    check("a new note opened right after closing one stays open", on("edLayer") and J("document.activeElement.id") == "edText", J("document.activeElement.id"))
    check("…and Back still belongs to it", level() == [1, 1], level())
    pg.keyboard.type("half a thought"); pg.locator("[data-ed=draw]").click(); wait(300)
    b = pg.locator("#skCv").bounding_box(); pg.mouse.move(b["x"] + 60, b["y"] + 60); pg.mouse.down(); pg.mouse.move(b["x"] + 160, b["y"] + 90, steps=5); pg.mouse.up()
    pg.locator("#skSave").click(); wait(1200); check("saving a drawing leaves the editor open", on("edLayer") and not on("sketchSheet") and level() == [1, 1], level())
    late(0); pg.go_back(); wait(900); check("your Back closes it, saved", not on("edLayer") and level() == [0, 0] and any("half a thought" in n["body"] for n in cl.get("/api/notes?limit=9").get_json()["notes"]), level())
    r = J("""async () => { const ids = ['trashSheet','healthSheet','digestSheet','dupSheet','tagsSheet','importSheet'], want = new Set(), lost = []; let x = 7; const rnd = n => (x = (x * 48271) % 2147483647) % n;
      history.go = n => setTimeout(() => window.__go.call(history, n), rnd(60));
      for (let i = 0; i < 160; i++){ const id = ids[rnd(ids.length)]; if (want.has(id)){ want.delete(id); $(id).classList.remove('on'); } else { want.add(id); $(id).classList.add('on'); }
        await new Promise(r => setTimeout(r, rnd(35))); for (const k of want) if (!$(k).classList.contains('on')){ lost.push([i, k]); want.delete(k); } }
      await new Promise(r => setTimeout(r, 900)); const mid = [_depth(), _openLayers()]; for (const k of want) $(k).classList.remove('on'); await new Promise(r => setTimeout(r, 900)); return [lost, mid, _depth(), _openLayers()]; }""")
    check("160 quick openings and closings: nothing closes by itself, the count is right", r[0] == [] and r[1][0] == r[1][1] and r[2:] == [0, 0], r); late(0)

    print("\n▸ Something to lose")
    J("openSketch(null)"); wait(300); b = pg.locator("#skCv").bounding_box(); pg.mouse.move(b["x"] + 60, b["y"] + 60); pg.mouse.down(); pg.mouse.move(b["x"] + 160, b["y"] + 90, steps=5); pg.mouse.up()
    for k in (1, 2):
        pg.go_back(); wait(350); check(f"Back on a drawing asks first ({k})", on("modalLayer") and on("sketchSheet")); pg.locator("#modalCancel").click(); wait(350)
        check("…“no” keeps it, and Back asks again", on("sketchSheet") and not on("modalLayer") and level() == [1, 1], level())
    pg.go_back(); wait(350); pg.locator("#modalOk").click(); wait(400); check("“discard” closes it", not on("sketchSheet") and level() == [0, 0], level())
    J("n => openEditor('edit', S.notes.find(x => x.id === n))", nid); wait(300); pg.keyboard.type(" and brushes")
    J("(() => { window.__p = patchNote; patchNote = async () => null; })()"); pg.go_back(); wait(500)
    check("the save fails: the editor stays, and Back is still its own", on("edLayer") and level() == [1, 1], level())
    J("(() => { patchNote = window.__p; })()"); pg.go_back(); wait(900); check("then it works, and nothing was lost", not on("edLayer") and "brushes" in cl.get(f"/api/notes/{nid}").get_json()["body"] and level() == [0, 0], level())
    check("no script errors", errs == [], errs)
    pg.go_back(); wait(500); check("with nothing open, one Back leaves the app", pg.url.startswith("data:"), pg.url)

print(f"\n{_ok}/{_ok + _bad} passed" + ("  all green ✨" if not _bad else ""))
sys.exit(1 if _bad else 0)
