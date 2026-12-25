#!/usr/bin/env python3
"""1.7.0: the dashboard's facts, notes that change earlier notes, Telugu questions, app colours,
note fonts and sizes, the drawer and the Write screen.

24 Dec, from screenshots: "Move to Mon 21 Dec" on the 24th; a bill listed twice as "due in 2 days"
eight days early; ₹906,227.70; a theme offer that came back a minute after Dismiss; a box inside
the tag box; buttons on top of buttons.

    python look_test.py
"""
import json, os, re, sqlite3, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:260]}" if detail != "" else ""))

from e2e_test import load_app
db_path = os.path.join(tempfile.mkdtemp(), "l.db")
qs = load_app(db_path); cl = qs.app.test_client()
c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
import server.askq as aq, server.followups as fu
from server.core import inr
from server.words import te_base, words
today = datetime.now().date(); D = lambda n: (today + timedelta(days=n)).isoformat()
iso = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
def note(body, tags=(), days=1, title=None):
    nid = cl.post("/api/notes", json={"body": body}).get_json()["id"]
    c.execute("UPDATE notes SET created_at=? WHERE id=?", (iso(days), nid))
    for t in tags: c.execute("INSERT OR IGNORE INTO tags (note_id, tag) VALUES (?,?)", (nid, t))
    if title: c.execute("INSERT INTO enrichments (id, note_id, title, summary) VALUES (?,?,?,'')", ("e" + nid, nid, title))
    c.commit(); return nid

print("▸ Plans offer a day that is still to come")
W = lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M")
check("a card written for Mon 21 Dec offers Fri 25 Dec on Thu 24 Dec", fu.live_date("reschedule", "2026-12-21", W("2026-12-24 21:14")) == "2026-12-25")
check("'do it today' in the evening means the next working day", fu.live_date("today", "2026-12-21", W("2026-12-25 21:00")) == "2026-12-28")
check("a day still ahead is left as it was", fu.live_date("reschedule", "2026-12-30", W("2026-12-24 21:14")) == "2026-12-30")
check("the age counts on", fu._live_reason({"reason": "Open 9 days · mentions a deadline", "created_at": iso(3)}) == "Open 12 days · mentions a deadline", fu._live_reason({"reason": "Open 9 days", "created_at": iso(3)}))
n1 = note("Chores to do", days=20, title="Chores")
c.execute("INSERT INTO action_items (id, note_id, text) VALUES ('t1', ?, 'Fix the gate')", (n1,))
c.execute("INSERT INTO followups (note_id, note_title, text, key, move, move_date, reason) VALUES (?,?,?,?,?,?,?)", (n1, "Chores", "Fix the gate", n1 + "|fix the gate", "reschedule", D(-3), "Open 9 days")); c.commit()
r = cl.post("/api/followups/1/accept", json={"date": D(-5)}).get_json()
check("picking a day already gone is ignored, not planned", r["date"] > today.isoformat(), r)

print("\n▸ Coming up is one list, from the data")
check("money is grouped the Indian way", [inr(906227.7), inr(18450), inr(500), inr(12345678), inr(999.999)] == ["₹9,06,227.70", "₹18,450", "₹500", "₹1,23,45,678", "₹1,000"], [inr(906227.7), inr(12345678), inr(999.999)])
c.execute("DELETE FROM reminders"); c.commit()
cl.post("/api/bills", json={"merchant": "ICICI credit card", "amount": 906227.70, "due_date": D(8)})
cl.post("/api/bills", json={"merchant": "Far bill", "amount": 10, "due_date": D(40)})
c.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved) VALUES ('r1', ?, 'Call Ravi', ?)", (n1, D(1) + "T10:00"))
c.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved) VALUES ('r2', ?, 'call ravi', ?)", (n1, D(1) + "T11:00"))
c.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved) VALUES ('r3', ?, 'Long gone', ?)", (n1, D(-4)))
c.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved, dismissed) VALUES ('r4', ?, 'Dismissed', ?, 1)", (n1, D(2))); c.commit()
it = cl.get("/api/today").get_json()["items"]
check("a bill appears once, on its due day, not once per reminder", [x["title"] for x in it] == ["Call Ravi", "ICICI credit card"] and it[1]["date"] == D(8) and it[1]["days"] == 8, it)
check("the same reminder found twice is one line; past, dismissed and far ones are left out", len(it) == 2, [x["title"] for x in it])

print("\n▸ A newer note that changes an earlier one")
old = note("Decided to keep the Duster for two more years. Service due in March.", ["car"], 380, "Keeping the Duster")
new = note("Changed my mind: selling the Duster in January, looking at an EV.", ["car"], 1, "Selling the Duster")
c.execute("INSERT INTO note_changes (old_id, new_id, topic, before_text, after_text) VALUES (?,?,?,?,?)", (old, new, "The Duster", "Keep the Duster for two more years", "Selling the Duster in January"))
c.execute("INSERT INTO note_changes (old_id, new_id, status) VALUES (?,?,'none')", (n1, new)); c.commit()
ch = cl.get("/api/changes").get_json()["items"]
check("the dashboard asks about it, and not about pairs with no change", len(ch) == 1 and ch[0]["old_title"] == "Keeping the Duster", ch)
check("until it is answered neither note says a word about it", cl.get(f"/api/notes/{old}").get_json()["changes"] == [] == cl.get(f"/api/notes/{new}").get_json()["changes"])
def ask(q, **k): return cl.post("/api/ask", json={"question": q, "mode": "notes", **k}).get_json()
with patch.object(qs.search, "_embed_query_info", return_value=None):
    cid = ch[0]["id"]
    r = ask("why did I keep the duster")
    ctx = {e["id"]: e for e in json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0])}
    check("…and Ask isn't told: a guess must not colour an answer", old in ctx and "Changed later" not in ctx[old]["text"])
    cl.post(f"/api/changes/{cid}/ok")
    check("after Yes both notes carry it", cl.get(f"/api/notes/{old}").get_json()["changes"][0]["new_id"] == new and cl.get(f"/api/notes/{new}").get_json()["changes"][0]["old_id"] == old)
    r = ask("why did I keep the duster")
    ctx = {e["id"]: e for e in json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0])}
    check("Ask tells the model the old note was overtaken, and by what", "Changed later" in ctx[old]["text"] and "Selling the Duster in January" in ctx[old]["text"] and "Changed later" not in ctx[new]["text"], ctx.get(old))
    cl.post(f"/api/changes/{cid}/dismiss")
    r = ask("why did I keep the duster")
    ctx = {e["id"]: e for e in json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0])}
    check("'Not a change' takes it off the notes and out of Ask", "Changed later" not in ctx[old]["text"] and cl.get(f"/api/notes/{old}").get_json()["changes"] == [])
    cl.post(f"/api/changes/{cid}/undo")
    check("…and Undo brings the question back", len(cl.get("/api/changes").get_json()["items"]) == 1)
_more = [note(f"Another thought about something, number {i}", [], 1) for i in range(6)]
for _n in _more: c.execute("INSERT INTO note_changes (old_id, new_id, topic, before_text, after_text) VALUES (?,?,'t','b','a')", (old, _n))
c.commit(); _r = cl.get("/api/changes").get_json()
check("the number on the card is all that wait, not the five it is sent", len(_r["items"]) == 5 and _r["count"] == 7, (len(_r["items"]), _r["count"]))
c.execute("DELETE FROM note_changes WHERE before_text='b'"); c.commit()
for _n in _more: cl.delete(f"/api/notes/{_n}")
check("an unknown change is a 404", cl.post("/api/changes/999/ok").status_code == 404)

print("\n▸ Theme offers")
for i in range(4): note(f"RTA slot number {i}", ["rta"], i)
for i in range(6): note(f"An old RTA note {i}", ["rta"], 60 + i)
S = lambda k, v: (c.execute("INSERT INTO settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, json.dumps(v))), c.commit())
S("consolidation_offer", {"tag": "rta", "note_count": 10, "ts": time.time()})
o = cl.get("/api/consolidation").get_json()["offer"]
check("'this week' counts this week's notes, not every note with the tag", o and o["note_count"] == 4, o)
cl.post("/api/consolidation/dismiss")
row = c.execute("SELECT value FROM settings WHERE key='consolidation_answered'").fetchone()
check("Dismiss is remembered, so the agent doesn't offer it again next minute", row and "rta" in json.loads(row[0]) and cl.get("/api/consolidation").get_json()["offer"] is None)

print("\n▸ Telugu questions")
te = note("కారు సర్వీస్ మార్చిలో చేయించాలి, బ్రేకులు కూడా చూడాలి", [], 5, "కారు సర్వీస్")
te2 = note("ఉదయం ధ్యానం, సాయంత్రం నడక. మనసు తేలికగా ఉంది.", [], 4, "ధ్యానం")
check("words stay whole", words("పెండింగ్ ఏమి ఉంది") == ["పెండింగ్", "ఏమి", "ఉంది"], words("పెండింగ్ ఏమి ఉంది"))
check("a case ending comes off", te_base("కారులో") == "కారు" and te_base("ధ్యానం") is None and te_base("car") is None, (te_base("కారులో"), te_base("ధ్యానం")))
_d = sqlite3.connect(db_path); _d.row_factory = sqlite3.Row
I = lambda q: aq.parse(_d, q)["intent"]
got = [I("కారు గురించి నోట్స్ చూపించు"), I("పెండింగ్ ఏమి ఉంది"), I("కారు గురించి నేను ఏమి నిర్ణయించాను"), I("కారు సర్వీస్ ఎప్పుడు చేయించాలి"), I("కారు సర్వీస్")]
check("find, pending, decide, ask, and a few bare words", got == ["find", "pending", "decide", "ask", "find"], got)
with patch.object(qs.search, "_embed_query_info", return_value=None):
    r = ask("కారులో ఏం చూడాలి ఎప్పుడు")
    ids = [x["id"] for x in r["notes"]]
    check("a Telugu question finds its note and not the other Telugu note", te in ids and te2 not in ids, ids)

print("\n▸ App colours")
css = open(os.path.join(here, "static", "css", "schemes.css"), encoding="utf-8").read()
from playwright.sync_api import sync_playwright
PORT = 5474
import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
B = f"http://127.0.0.1:{PORT}/"
RATIO = """((a,b)=>{const cv=document.createElement('canvas');cv.width=cv.height=1;const x=cv.getContext('2d',{willReadFrequently:true});
  const px=c=>{x.clearRect(0,0,1,1);x.fillStyle=c;x.fillRect(0,0,1,1);return [...x.getImageData(0,0,1,1).data].slice(0,3)};
  const L=c=>{const [r,g,b]=px(c).map(v=>{v/=255;return v<=.03928?v/12.92:Math.pow((v+.055)/1.055,2.4)});return .2126*r+.7152*g+.0722*b};
  const m=L(a),n=L(b);return (Math.max(m,n)+.05)/(Math.min(m,n)+.05)})"""
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 360, "height": 740}, locale="en-IN", timezone_id="Asia/Kolkata", has_touch=True, is_mobile=True)
    pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("try{if(!localStorage.getItem('hg_tour')){localStorage.setItem('hg_tour','1');localStorage.setItem('hg_theme','light')}}catch(e){}")
    pg.goto(B); pg.wait_for_timeout(1300)
    sch = pg.evaluate("SCHEMES")
    vals = {"mercury": re.search(r":root\{(--p:[^}]+)\}", css).group(1), **dict(re.findall(r'data-scheme="(\w+)"\]\{(--p:[^}]+)\}', css))}
    parse = lambda s: [dict(re.findall(r"--(\w+):(#\w+)", s))[k].upper() for k in ("p", "pd", "h", "hd", "g")]
    check(f"the page and the settings agree on all {len(sch)} schemes", {k: parse(v) for k, v in vals.items()} == {k: [x.upper() for x in v[1:]] for k, v in sch.items()})
    bad = pg.evaluate("""()=>{ const R=%s, out=[], d=document.documentElement;
      const val=n=>{const e=document.createElement('i');e.style.color='var('+n+')';document.body.append(e);const c=getComputedStyle(e).color;e.remove();return c};
      for (const s of Object.keys(SCHEMES)) for (const [t,k] of [['light',0],['dark',0],['dark',1]]){
        d.dataset.scheme=s; d.dataset.theme=t; if(k) d.dataset.black='1'; else delete d.dataset.black;
        for (const [fg,bg,min] of [['--ink','--bg',7],['--ink2','--card',4.5],['--mut','--card',4.5],['--violet','--bg',4.5],['--violet','--card',4.5],['--on-tint','--tint',4.5],['--on-violet','--violet',4.5],['--ink2','--prism-soft',4.5]]){
          const r=R(val(fg),val(bg)); if(r<min) out.push(`${s}/${t}${k?'/black':''} ${fg} on ${bg} ${r.toFixed(2)}`);}
        const w=R('#fff',val('--hdr')); if(w<4.5) out.push(`${s}/${t} white on the top bar ${w.toFixed(2)}`); }
      return out; }""" % RATIO)
    check("text is readable in every scheme: light, dark and pure black", not bad, bad[:5])
    left = [f for f in os.listdir("static/css") if f not in ("schemes.css",) and re.search(r"rgba\(108, ?92, ?231", open("static/css/" + f, encoding="utf-8").read())]
    check("no violet is written as numbers, so nothing stays violet in a green app", not left, left)
    pg.evaluate("location.reload()"); pg.wait_for_timeout(1200)
    pg.evaluate("openSettings()"); pg.wait_for_timeout(700)
    pg.locator('#schemeOpts [data-v="banyan"]').click(); pg.wait_for_timeout(300)
    check("choosing a colour recolours the app and the phone's bars at once", pg.evaluate("[document.documentElement.dataset.scheme, document.querySelector('meta[name=theme-color]').content.toUpperCase()]") == ["banyan", "#2B7A3F"])
    pg.locator('[data-note-theme-set="tonal"]').click(); pg.wait_for_timeout(500)
    t1 = pg.evaluate("pastel('abc')"); pg.evaluate("setLook('hg_scheme','hibiscus')"); t2 = pg.evaluate("pastel('abc')")
    check("'Match app' cards take their colours from the scheme", t1 != t2, (t1, t2))
    pg.locator('[data-theme-set="dark"]').click(); pg.wait_for_timeout(400)
    pg.evaluate("renderSettings()"); pg.locator('[data-look="hg_black"]').click(); pg.wait_for_timeout(300)
    check("pure black is really black", pg.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(0, 0, 0)", pg.evaluate("getComputedStyle(document.body).backgroundColor"))
    pg.reload(); pg.wait_for_load_state("domcontentloaded")
    check("the choice is applied before the first paint after a reload", pg.evaluate("[document.documentElement.dataset.scheme, document.documentElement.dataset.black]") == ["hibiscus", "1"])
    pg.wait_for_timeout(900); pg.evaluate("setLook('hg_black','0');setLook('hg_scheme','mercury');localStorage.setItem('hg_theme','light');applyTheme('light');setNoteTheme('colorful')")

    print("\n▸ Note fonts and sizes")
    pg.evaluate(f"openDetail('{te}')"); pg.wait_for_timeout(900)
    size = lambda: pg.evaluate("parseFloat(getComputedStyle(document.querySelector('.ntext')).fontSize)")
    s0 = size(); pg.evaluate("setLook('hg_note_size','xl')"); s1 = size(); pg.evaluate("setLook('hg_note_size','m')")
    check("Largest is larger, Normal goes back", s0 == 16 and s1 > 20 and size() == 16, (s0, s1))
    for f, fam in (("anek", "Anek Telugu"), ("tiro", "Tiro Telugu"), ("serif", "Lora")):
        pg.evaluate(f"setNoteFont('{f}')"); pg.wait_for_timeout(500)
        check(f"{fam} is used and its file loads", fam in pg.evaluate("getComputedStyle(document.querySelector('.ntext')).fontFamily") and (fam == "Lora" or pg.evaluate(f"[...document.fonts].some(x=>x.family.includes('{fam}') && x.status==='loaded')")))
    pg.evaluate("setNoteFont('system')")
    check("the name is set in its own cut", pg.evaluate("[...document.fonts].some(x=>x.family.includes('Padarasam') && x.status==='loaded')"))
    c.execute("UPDATE note_changes SET status='ok' WHERE old_id=? AND new_id=?", (old, new)); c.commit()
    pg.evaluate(f"openDetail('{old}')"); pg.wait_for_timeout(800)
    check("an overtaken note says so at the top, with the way to the newer one", "You changed this on" in pg.locator(".chg-band").inner_text() and "Selling the Duster" in pg.locator(".chg-band").inner_text())
    pg.locator(".chg-go").click(); pg.wait_for_timeout(800)
    check("…which opens it", pg.evaluate("S.cur.id") == new)
    c.execute("UPDATE note_changes SET status='pending' WHERE old_id=? AND new_id=?", (old, new)); c.commit()
    pg.evaluate("closeOverlays()")

    print("\n▸ Dashboard")
    S("daily_brief", {"v": 2, "ts": time.time(), "thought": "The Duster keeps coming back: kept a year ago, now for sale.", "ask": "What did I decide about the Duster?"})
    S("consolidation_offer", {"tag": "rta", "note_count": 4, "ts": time.time()})
    c.execute("INSERT INTO settings (key,value) VALUES ('agent_heartbeat',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (iso(0),))
    S("agent_telemetry", {"medha_ok": False, "avg_latency_s": 49.8, "soc_temp_c": 33.8}); S("embed_active", {"model": "all-MiniLM-L6-v2", "dim": 384, "profile": {}})
    pg.evaluate("openPulse()"); pg.wait_for_timeout(1400)
    txt = pg.locator("#pulseBody").inner_text()
    check("the thought leads, with its question", pg.locator(".db-th-t").inner_text().startswith("The Duster keeps") and pg.locator(".db-th-q").count() == 1)
    check("the bill shows once, with its day and the exact amount", txt.count("ICICI credit card") == 1 and "₹9,06,227.70" in txt and "in 8 days" in txt)
    check("the card says what a Yes does", "Ask will use the newer one" in pg.locator(".chg-why").inner_text())
    check("then and now stand side by side", pg.locator(".chg-r.was").inner_text().endswith("two more years") and pg.locator(".chg-r.now").count() == 1)
    pg.locator('[data-chg-act="ok"]').click(); pg.wait_for_timeout(700)
    check("one tap answers it", pg.locator(".chg-p").count() == 0 and c.execute("SELECT status FROM note_changes WHERE after_text<>''").fetchone()[0] == "ok")
    check("the agent is one line that says Medha is off", "Medha is off" in pg.locator(".db-ag > summary").inner_text())
    pg.locator(".db-ag > summary").click(); pg.wait_for_timeout(200)
    check("…and says what that means for Telugu search", "Telugu notes by their words" in pg.locator(".db-ag").inner_text(), pg.locator(".db-ag").inner_text()[:200])
    check("no sideways scroll at 360px", pg.evaluate("(e=>e.scrollWidth<=e.clientWidth+1)(document.querySelector('#pulseBody'))"))
    pg.locator("#consolYes").click(); pg.wait_for_timeout(1000)
    last = c.execute("SELECT mode, question FROM ask_requests ORDER BY rowid DESC LIMIT 1").fetchone()
    check("'Write it up' starts Write from that tag", last["mode"] == "write" and pg.evaluate("S.askScope.tags[0]") == "rta" and pg.evaluate("S.askThread.length") == 1, dict(last))
    pg.evaluate("exitAskMode();setSearchOpen(false)"); pg.evaluate("openPulse()"); pg.wait_for_timeout(1200)
    pg.locator(".db-th-q").click(); pg.wait_for_timeout(900)
    check("the thought's question goes to Ask", c.execute("SELECT question FROM ask_requests ORDER BY rowid DESC LIMIT 1").fetchone()[0].startswith("What did I decide about the Duster?") and not pg.locator("#pulseSheet.on").count())

    print("\n▸ Write, and the drawer")
    for i in range(3): note(f"Plumber quote {i} for the house", ["nagaram hc"], i)
    pg.evaluate("exitAskMode();setSearchOpen(false);S.tagList=null;S.askScope={tags:[],match:'any'}")
    pg.evaluate("setReturn(true);setAskKind('notes');setAskMode(true);setAskKind('write')"); pg.wait_for_timeout(900)
    eg = pg.locator(".ask-empty .eg").inner_text()
    check("examples are about their own subjects", "rta" in eg and "Fedora" not in eg and "cloud costs" not in eg, eg)
    check("no floating button sits on the page", not pg.locator("#fabBtn").is_visible() and not pg.locator("#backPill").is_visible())
    pg.locator("#aspIn").click(); pg.locator("#aspIn").fill("nagaram hc, rta"); pg.wait_for_timeout(700)
    check("a tag with a space in it is one tag", pg.evaluate("S.askScope.tags") == ["nagaram hc", "rta"], pg.evaluate("S.askScope.tags"))
    check("…and words that aren't one tag are still separate", pg.evaluate("scopeTerms('gcc rta')") == ["gcc", "rta"])
    check("one focus ring, not a box in a box", pg.evaluate("getComputedStyle(document.querySelector('#aspIn')).outlineStyle") == "none")
    pg.evaluate("exitAskMode();setSearchOpen(false);setReturn(false)")
    pg.evaluate("document.querySelector('#burgerBtn').click()"); pg.wait_for_timeout(500)
    row = pg.evaluate("[...document.querySelectorAll('.menu-scroll .mitem:not([hidden])')].map(e=>[Math.round(e.querySelector('svg').getBoundingClientRect().left), Math.round(e.querySelector('span').getBoundingClientRect().left), e.getBoundingClientRect().height])")
    check("every drawer row starts on the same two edges and is 44px or taller", len({(a, x) for a, x, _ in row}) == 1 and min(h for *_, h in row) >= 44, row[:3])
    pg.evaluate("S.stats={...S.stats,pending:0,raw:0};renderStats()"); z = pg.locator("#miPend").is_visible() or pg.locator("#miRaw").is_visible()
    pg.evaluate("S.stats={...S.stats,pending:2};renderStats()")
    check("'Waiting for review' appears only when something is", not z and pg.locator("#miPend").is_visible())
    check("no script errors", not errs, errs)
    if os.environ.get("SHOTS"): pg.screenshot(path=os.environ["SHOTS"] + "/look.png")
    b.close()
print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
os._exit(1 if F else 0)
