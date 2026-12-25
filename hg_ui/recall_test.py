#!/usr/bin/env python3
"""The older note that matters, while you write: when it speaks, when it keeps quiet, and that it never gets in the way.

How often it is right is measured with the real search model (hg_agent: python -m memos_daemon.evalkit.recall);
here a stand-in gives each subject its own direction, so every score is known.

    python recall_test.py
"""
import json, math, os, sqlite3, struct, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
PORT, EMBED_PORT = 5427, 5428
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:300]}" if detail != "" else ""))

DIM = 6                                                     # car, home, trip, money, talk, everything else
SUBJ = [("duster", "కారు", "car"), ("flat", "house"), ("goa", "beach"), ("loan", "bank"), ("talk", "students")]
ASKED, SIM, MODEL, DELAY = [], {"v": 0.45}, {"tag": "e5/c1"}, {"s": 0.0}
def unit(k): return [1.0 if i == k else 0.0 for i in range(DIM)]
def subject(t):
    t = t.lower(); return next((i for i, ws in enumerate(SUBJ) if any(w in t for w in ws)), DIM - 1)
def vec(text):                                               # SIM["v"] close to its subject, the rest pointing nowhere
    k, s = subject(text), SIM["v"]; v = [0.0] * DIM; v[k] = s; v[DIM - 1] += math.sqrt(max(0, 1 - s * s)) * (1 if k < DIM - 1 else 0)
    return v
class Embed(BaseHTTPRequestHandler):
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); ASKED.append(b["text"]); time.sleep(DELAY["s"])
        out = json.dumps({"embedding": vec(b["text"]), "model": MODEL["tag"], "dim": DIM}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", EMBED_PORT), Embed).serve_forever, daemon=True).start()
os.environ["HG_EMBED_URL"] = f"http://127.0.0.1:{EMBED_PORT}/embed"
from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "r.db")); cl = qs.app.test_client()
import server.recall as rc
db = sqlite3.connect(os.environ["QS_DB"], timeout=10)
ago = lambda **k: (datetime.now(timezone.utc) - timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
def note(nid, body, title, at, tags=(), hidden=0, parts=None):
    db.execute("INSERT INTO notes (id, body, created_at, updated_at, hidden) VALUES (?,?,?,?,?)", (nid, body, at, at, hidden))
    db.execute("INSERT INTO note_state (note_id, status) VALUES (?, 'approved')", (nid,))
    db.execute("INSERT INTO enrichments (id, note_id, title, summary) VALUES (?,?,?,'')", ("e" + nid, nid, title))
    for t in tags: db.execute("INSERT INTO tags (note_id, tag) VALUES (?,?)", (nid, t))
    for i, p in enumerate(parts or [body]):
        k = subject(p); db.execute("INSERT INTO note_chunks (id, note_id, idx, text, embedding, model, body_hash) VALUES (?,?,?,?,?,'e5/c1','h')", (f"{nid}:{i}", nid, i, p, struct.pack(f"<{DIM}f", *(unit(k) if k < DIM - 1 else [0.0] * DIM))))
    db.commit()
def active(profile): db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('embed_active', ?)", (json.dumps({"model": "e5/c1", "dim": DIM, "profile": profile}),)); db.commit()
GOOD = {"floor_search": .26, "floor_ask": .15, "meaning": [.28, .22], "recall": [.37, .28]}
active(GOOD)
note("car1", "Decided to keep the Duster for two more years, service in March.", "Keeping the Duster", ago(days=290), ["car"])
note("goa1", "Goa in December with the family, hotel near Colva beach.", "Goa plan", ago(days=400), ["travel"])
note("loan1", "Loan rate from the bank is 8.4 percent, reset every April.", "Home loan", ago(days=90))
note("hid1", "Private: talk to the students about the scandal.", "Private talk", ago(days=60), hidden=1)
note("fresh1", "Rent for the flat goes up in June, told the house owner.", "Flat rent", ago(minutes=20))
for i in range(6): note(f"f{i}", f"Something else entirely, number {i}, about nothing here", f"Other {i}", ago(days=30 + i))
ask = lambda text, **k: cl.post("/api/recall", json=dict(text=text, **k)).get_json()["note"]
reset = lambda: (db.execute("DELETE FROM recalls"), db.commit())
DR = "Test drove an EV today, thinking about selling the Duster in January"

print("▸ When it speaks")
n = ask(DR)
check("an older note about the same thing, with its title and when it was written", n and n["id"] == "car1" and n["title"] == "Keeping the Duster" and n["at"][:10] == ago(days=290)[:10], n)
check("a short note is read whole: no passage picked out of it", n["passage"] == "")
SIM["v"] = 0.30
check("fairly close is enough when both have a word few notes have", (ask(DR) or {}).get("id") == "car1")
check("…and not without one", ask("కారు జనవరిలో అమ్మేయాలని అనుకుంటున్నాను ఇంట్లో అడిగాను") is None)
SIM["v"] = 0.40; check("close enough by meaning alone, in another language", (ask("కారు జనవరిలో అమ్మేయాలని అనుకుంటున్నాను ఇంట్లో అడిగాను") or {}).get("id") == "car1")
SIM["v"] = 0.27; check("below both bars there is nothing, whatever the words", ask(DR) is None)
SIM["v"] = 0.30
for i in range(5): note(f"d{i}", f"Duster thing {i}, nothing to do with it", f"D{i}", ago(days=20), parts=["x"])
check("a word many notes have is no evidence", ask(DR) is None)
for i in range(5): db.execute("DELETE FROM notes WHERE id=?", (f"d{i}",))
db.commit(); SIM["v"] = 0.45

print("\n▸ When it keeps quiet")
check("nothing in the notebook: nothing", ask("Haircut at the new saloon beside the metro station") is None)
n0 = len(ASKED)
check("too little written yet", ask("Selling the Duster") is None and ask("buy it now or later this week") is None and ask("") is None and len(ASKED) == n0)
check("…and that costs no model run", len(ASKED) == n0)
check("a hidden note is never offered", ask("Preparing the talk for engineering students next month, slides pending") is None)
check("nor one from the last hour", ask("The flat needs painting before the house owner visits again") is None)
check("nor the note being written, nor one already seen in this sitting", ask(DR, note_id="car1") is None and ask(DR, seen=["car1"]) is None)
active({k: v for k, v in GOOD.items() if k != "recall"}); check("a search model whose scores weren't measured for this shows nothing", ask(DR) is None); active(GOOD)
MODEL["tag"] = "other"; check("nor does one that isn't the index's", ask(DR) is None); MODEL["tag"] = "e5/c1"
for bad in (b"", b"[]", b"nonsense", b'{"text": 5}', b'{"text": "Selling the Duster in January now", "seen": 3}'):
    r = cl.post("/api/recall", data=bad, content_type="application/json"); check(f"odd request {bad[:22]!r}", r.status_code == 200)
ASKED.clear(); ask("- [ ] sell the **Duster** https://spinny.example/offer/duster?ref=mail\n- [x] ask for the papers in January")
check("links and list marks are not part of what you wrote", ASKED and "http" not in ASKED[0] and "[" not in ASKED[0] and "*" not in ASKED[0], ASKED)

print("\n▸ What it remembers: which note, and what you did. Never what you wrote")
reset(); n = ask(DR); rows = lambda: [tuple(r) for r in db.execute("SELECT note_id, outcome FROM recalls ORDER BY id")]
check("shown once is one row", rows() == [("car1", "shown")], rows())
check("the same line still on the screen is not a second one", ask(DR + " maybe", showing="car1")["id"] == "car1" and len(rows()) == 1)
cols = [r[1] for r in db.execute("PRAGMA table_info(recalls)")]
check("no column could hold your text", cols == ["id", "note_id", "at", "outcome", "answered_at"], cols)
cl.post(f"/api/recall/{n['recall_id']}/opened"); check("opened is noted, and it may come back another day", rows() == [("car1", "opened")] and ask(DR)["id"] == "car1")
n = ask(DR); cl.post(f"/api/recall/{n['recall_id']}/dismissed"); check("“not this one” and it isn't offered again", ask(DR) is None)
db.execute("UPDATE recalls SET answered_at=? WHERE outcome='dismissed'", (ago(days=100),)); db.commit(); n = ask(DR)
check("…until three months have passed", n and n["id"] == "car1"); cl.post(f"/api/recall/{n['recall_id']}/dismissed")
db.execute("UPDATE recalls SET answered_at=? WHERE outcome='dismissed'", (ago(days=300),)); db.commit(); check("…and after a second time, never", ask(DR) is None)
check("other answers don't exist", cl.post("/api/recall/1/burn").status_code == 404 and cl.post("/api/recall/99999/opened").status_code == 404)

reset()
def closed(k, days=0):
    for i in range(k): db.execute("INSERT INTO recalls (note_id, at, outcome, answered_at) VALUES (?,?,'dismissed',?)", (("f0", "f2", "f3", "f4")[i], ago(days=days), ago(days=days, minutes=i)))
    db.commit()
closed(3); check("three closed in a row: still there", ask(DR) is not None)
reset(); closed(4); st = cl.get("/api/recall").get_json()
check("four in a row and it keeps quiet for a week, and Settings says until when", ask(DR) is None and st["quiet_until"][:10] == (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d"), st)
cl.post("/api/settings", json={"recall": "on"}); check("switching it on again ends that", ask(DR) is not None and cl.get("/api/recall").get_json()["quiet_until"] is None)
reset(); closed(4, days=8); check("so does the week passing", ask(DR) is not None)
reset(); closed(4); db.execute("INSERT INTO recalls (note_id, at, outcome, answered_at) VALUES ('f5',?,'opened',?)", (ago(), ago())); db.execute("DELETE FROM settings WHERE key='user_prefs'"); db.commit()
check("one opened among them means it is useful: no pause", ask(DR) is not None)
reset(); cl.post("/api/settings", json={"recall": "off"}); n0 = len(ASKED); check("off is off", ask(DR) is None and len(ASKED) == n0); cl.post("/api/settings", json={"recall": "on"})
ask(DR); db.commit(); db.execute("PRAGMA foreign_keys=ON"); db.execute("INSERT INTO recalls (note_id, at) VALUES ('f1',?)", (ago(),)); db.execute("DELETE FROM notes WHERE id='f1'"); db.commit()
check("a deleted note takes its rows with it", "f1" not in [r[0] for r in rows()])
long_ = ["Papers are in the blue file on the top shelf. " * 6, "The Goa villa idea: rent it out near the beach for eight months. " * 5]
note("long1", "\n\n".join(long_), "Money and other things", ago(days=200), parts=long_)
db.execute("DELETE FROM notes WHERE id='goa1'"); db.commit(); n = ask("Looking at places to rent near the beach in Goa for winter")
check("of a long note, the part that fits comes along", n and n["id"] == "long1" and n["passage"].startswith("The Goa villa idea"), n)

try: from playwright.sync_api import sync_playwright
except ImportError: sync_playwright = None
if sync_playwright:
    print("\n▸ In the editor, on a phone")
    reset(); threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 400, "height": 780}, has_touch=True, is_mobile=True, device_scale_factor=2)
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.add_init_script("localStorage.setItem('hg_tour','1')"); pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1500)
        shown = lambda: pg.evaluate("!$('recall').hidden && getComputedStyle($('recall')).display!=='none'")
        pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300); ASKED.clear()
        pg.keyboard.type("Test drove an EV today, thinking about", delay=15)
        check("while you type there is nothing, and nothing is asked", not shown() and not ASKED)
        pg.keyboard.type(" selling the Duster in January", delay=15); before = pg.evaluate("[$('edText').selectionStart, document.activeElement.id, $('edText').getBoundingClientRect().top]")
        pg.wait_for_timeout(2600)
        check("a pause, and there it is: the title and the day", shown() and pg.inner_text("#rcTitle") == "Keeping the Duster" and pg.inner_text("#rcDate"), pg.inner_text("#recall"))
        check("the text, the cursor and the keyboard didn't move", pg.evaluate("[$('edText').selectionStart, document.activeElement.id, $('edText').getBoundingClientRect().top]") == before, before)
        box = pg.evaluate("(()=>{const r=$('recall').getBoundingClientRect(),x=$('rcX').getBoundingClientRect(),f=$('edFmt').getBoundingClientRect();return [r.height,x.width,x.height,r.bottom<=f.top+1,r.right<=innerWidth]})()")
        check("one row above the formatting bar, with targets a thumb can hit", box[0] <= 54 and box[1] >= 44 and box[2] >= 44 and box[3] and box[4], box)
        if os.environ.get("SHOTS"): pg.screenshot(path=os.environ["SHOTS"] + "1.png")
        check("it says what it is", pg.inner_text("#rcDate").startswith("Older note, "), pg.inner_text("#rcDate"))
        check("nothing lies over the words: no banner for an autosave, no empty strip", pg.evaluate("!document.querySelector('.toast.on,.toast.show') && $('tagSug').getBoundingClientRect().height===0") and pg.evaluate("(()=>{const r=$('edText').getBoundingClientRect(); return document.elementFromPoint(r.left+60,r.top+10).id})()") == "edText")
        n0 = len(ASKED); pg.keyboard.type(" ok", delay=15); pg.wait_for_timeout(6200)
        check("one more word is not a new question", len(ASKED) == n0 and shown())
        pg.evaluate("$('edText').setSelectionRange(10,10)"); pg.tap("#rcGo"); pg.wait_for_timeout(700)
        check("a tap reads that note over yours", pg.evaluate("$('peekSheet').classList.contains('on') && Ed.open") and "two more years" in pg.inner_text("#pkBody"))
        if os.environ.get("SHOTS"): pg.screenshot(path=os.environ["SHOTS"] + "2.png")
        pg.go_back(); pg.wait_for_timeout(500)
        check("Back closes it, not the editor, and you are where you were", pg.evaluate("!$('peekSheet').classList.contains('on') && Ed.open && $('edText').selectionStart===10 && document.activeElement.id==='edText'"))
        check("your text is untouched", pg.input_value("#edText").endswith("in January ok"))
        check("having read it, the line is gone, and that is remembered", not shown() and ("car1", "opened") in rows(), rows())
        pg.evaluate("$('edText').setSelectionRange(9999,9999)"); pg.keyboard.type(". The Duster papers are in the cupboard", delay=10); pg.wait_for_timeout(5600)
        check("it doesn't come again in this sitting", not shown())
        pg.keyboard.type("\n\nThe bank wrote about the loan rate for the coming year", delay=10); pg.wait_for_timeout(5600)
        check("another subject brings another note, from the paragraph you are in", shown() and pg.inner_text("#rcTitle") == "Home loan" and "Duster" not in ASKED[-1], ASKED[-1:])
        pg.keyboard.type(" #", delay=10); pg.wait_for_timeout(500)
        if pg.evaluate("!$('tagSug').hidden"): check("tag suggestions take its place while you pick a tag", not shown())
        pg.keyboard.press("Backspace"); pg.wait_for_timeout(200); focus = pg.evaluate("document.activeElement.id"); pg.tap("#rcX"); pg.wait_for_timeout(400)
        check("✕ closes it and the keyboard stays", not shown() and pg.evaluate("document.activeElement.id") == focus == "edText" and ("loan1", "dismissed") in rows(), rows())
        pg.evaluate("closeEditor()"); pg.wait_for_timeout(700); pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300)
        DELAY["s"] = 1.2; pg.keyboard.type("Someone offered four lakhs for the Duster at the garage", delay=10); pg.wait_for_timeout(2000); pg.keyboard.type(" and I said", delay=170); pg.wait_for_timeout(150)
        check("an answer that arrives while you type waits for the next pause", not shown()); pg.wait_for_timeout(2200); check("…and then comes", shown()); DELAY["s"] = 0
        pg.tap("#rcGo"); pg.wait_for_timeout(600); pg.tap("#pkOpen"); pg.wait_for_timeout(1300)
        check("Open note saves yours and goes there", pg.evaluate("!Ed.open && S.cur && S.cur.id==='car1'") and db.execute("SELECT COUNT(*) FROM notes WHERE body LIKE 'Someone offered%and I said'").fetchone()[0] == 1)
        DELAY["s"] = 1.5; n0 = len(ASKED)
        pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300); pg.keyboard.type("The garage dealer brought papers for the Duster", delay=10); pg.wait_for_timeout(2100); asked = len(ASKED) > n0; pg.evaluate("closeEditor()"); pg.wait_for_timeout(2600); DELAY["s"] = 0
        check("an answer that comes after the editor closed is dropped", asked and pg.evaluate("$('recall').hidden && !Ed.open"), asked)
        line = "A line about nothing in particular, only to fill the page. "
        pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300); pg.evaluate(f"(()=>{{const t=$('edText'); t.value={json.dumps((line + chr(10)) * 40)}; autoGrow(t); t.setSelectionRange(99999,99999); const s=document.querySelector('.ed-sc'); s.scrollTop=s.scrollHeight;}})()")
        pg.keyboard.type("\n\nThe garage wants the Duster papers by Monday", delay=10); pg.evaluate("(()=>{const s=document.querySelector('.ed-sc'); s.scrollTop=s.scrollHeight;})()"); pg.wait_for_timeout(5600)
        gap = pg.evaluate("(()=>{const s=document.querySelector('.ed-sc'); return s.scrollHeight-s.scrollTop-s.clientHeight})()")
        check("at the end of a long note the line you are on stays in sight", shown() and gap < 3, (shown(), gap)); pg.evaluate("closeEditor()"); pg.wait_for_timeout(600)
        for th in ("dark",):
            pg.evaluate("document.documentElement.setAttribute('data-theme','dark')"); pg.evaluate("openEditor('new')"); pg.wait_for_timeout(300); pg.keyboard.type("Someone offered four lakhs for the Duster at the garage", delay=5); pg.wait_for_timeout(2600)
            if os.environ.get("SHOTS"): pg.screenshot(path=os.environ["SHOTS"] + "3.png")
            pg.evaluate("closeEditor()"); pg.wait_for_timeout(500)
        pg.evaluate("openSettings ? openSettings() : 0"); pg.wait_for_timeout(1200)
        check("Settings says what it does and how it has done", "shown" in pg.inner_text("#recallStatus"), pg.inner_text("#recallStatus"))
        if os.environ.get("SHOTS"): pg.evaluate("$('recallStatus').scrollIntoView({block:'center'})"); pg.wait_for_timeout(300); pg.screenshot(path=os.environ["SHOTS"] + "4.png")
        reset(); db.execute("DELETE FROM settings WHERE key='user_prefs'"); closed(4); pg.evaluate("recallStatusSoon()"); pg.wait_for_timeout(500); q = pg.inner_text("#recallStatus"); pg.tap("#recallAgain"); pg.wait_for_timeout(900)
        check("when it keeps quiet Settings says why, and one tap brings it back", "Quiet until" in q and "Quiet" not in pg.inner_text("#recallStatus"), (q, pg.inner_text("#recallStatus")))
        check("no script errors", not errs, errs); b.close()
else: print("  (screen checks skipped: playwright not installed)")
print(f"\n  {P}/{P+F} passed" + ("  all green ✨" if not F else "  FAILED"))
sys.exit(1 if F else 0)
