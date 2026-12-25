#!/usr/bin/env python3
"""Easy on the battery: search, the notes list and the status indicators.

  * search-as-you-type: an older, slower answer never replaces the newer one
  * a query already embedded is not sent to the model again
  * nothing on Home or the notes list animates forever

    python battery_test.py
"""
import os, sys, json, time, tempfile, threading, sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (skipped: playwright not installed)"); sys.exit(0)
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
PORT, EMBED_PORT = 5417, 5418
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))


# ── a stand-in for the agent's embedding sidecar that counts model runs ─────
EMBEDS = []
EMBED_UP = [True]
class Embed(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not EMBED_UP[0]:
            self.send_response(503); self.end_headers(); return
        EMBEDS.append(body["text"])
        out = json.dumps({"embedding": [1.0, 0.0, 0.0, 0.0], "model": "test", "dim": 4}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", EMBED_PORT), Embed).serve_forever, daemon=True).start()
os.environ["HG_EMBED_URL"] = f"http://127.0.0.1:{EMBED_PORT}/embed"

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "b.db"))
db = sqlite3.connect(os.environ["QS_DB"])
for nid, body, st in [("h1", "ham sandwich recipe with mustard", "approved"),
                      ("h2", "hampi trip in december with the family", "approved"),
                      ("w1", "waiting for the agent to read this one", "pending"),
                      ("w2", "and this one is being processed right now", "force")]:
    db.execute("INSERT INTO notes (id, body) VALUES (?, ?)", (nid, body))
    db.execute("INSERT INTO note_state (note_id, status) VALUES (?, ?)", (nid, st))
db.commit()

from flask import request as _rq
SLOW = {}
SLOW_PAGE = [0]
@qs.app.before_request
def _slow():
    if _rq.path == "/api/search" and _rq.args.get("q") in SLOW:
        time.sleep(SLOW[_rq.args.get("q")])
    if _rq.path == "/api/notes" and _rq.args.get("offset", "0") != "0" and SLOW_PAGE[0]:
        time.sleep(SLOW_PAGE[0])
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
time.sleep(1.2)
B = f"http://127.0.0.1:{PORT}"
cl = qs.app.test_client()

print("\n▸ The query embedding is reused")
EMBEDS.clear()
for q in ["hampi", "ham", "hampi", "ham", "hampi trip"]:
    cl.get("/api/search?q=" + q.replace(" ", "+"))
check("typing back and forth over 5 searches runs the model 3 times, once per distinct query",
      EMBEDS == ["hampi", "ham", "hampi trip"], str(EMBEDS))
EMBEDS.clear(); EMBED_UP[0] = False
cl.get("/api/search?q=goa+beach")
EMBED_UP[0] = True
r = cl.get("/api/search?q=goa+beach").get_json()
check("a failed embedding is not remembered: the next search uses the model once it is back",
      EMBEDS == ["goa beach"], str(EMBEDS))
check("…and search still answers while the model is down (keyword only)", r is not None)
s = qs.search
s._qcache.clear()
for i in range(s._QCACHE_MAX + 10): s._qcache[("u", f"q{i}")] = (time.monotonic(), {"embedding": [1]})
EMBEDS.clear(); cl.get("/api/search?q=fresh+one")
check(f"the cache stays bounded at {s._QCACHE_MAX} queries", len(s._qcache) <= s._QCACHE_MAX, str(len(s._qcache)))
s._qcache[(os.environ["HG_EMBED_URL"], "old query")] = (time.monotonic() - s._QCACHE_TTL - 1, {"embedding": [1], "model": "x"})
EMBEDS.clear(); cl.get("/api/search?q=old+query")
check("an expired entry is fetched again", EMBEDS == ["old query"], str(EMBEDS))

_db = sqlite3.connect(os.environ["QS_DB"])
def _active(m): _db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('embed_active', ?)", (json.dumps({"model": m, "dim": 1}),)); _db.commit()
_was = _db.execute("SELECT value FROM settings WHERE key='embed_active'").fetchone()
s._qcache[(os.environ["HG_EMBED_URL"], "same question")] = (time.monotonic(), {"embedding": [1], "model": "old model", "dim": 1})
_active("new model"); EMBEDS.clear(); cl.get("/api/search?q=same+question")
check("search moved to another model: a question asked just before is asked again, not left to its words for 15 minutes", EMBEDS == ["same question"], str(EMBEDS))
s._qcache[(os.environ["HG_EMBED_URL"], "same question")] = (time.monotonic(), {"embedding": [1], "model": "new model", "dim": 1})
EMBEDS.clear(); cl.get("/api/search?q=same+question")
check("…and only then", EMBEDS == [], str(EMBEDS))
_db.execute("DELETE FROM settings WHERE key='embed_active'")
if _was: _db.execute("INSERT INTO settings (key, value) VALUES ('embed_active', ?)", _was)
_db.commit()

print("\n▸ Less to send over the phone's link")
import gzip as _gz
for i in range(60):
    cl.post("/api/notes", json={"body": f"gzip note {i}: call the bank about the home loan papers, then the school about fees"})
plain = cl.get("/api/notes?limit=200")
packed = cl.get("/api/notes?limit=200", headers={"Accept-Encoding": "gzip, deflate, br"})
check(f"the notes list goes out compressed: {len(plain.data)} -> {len(packed.data)} bytes",
      packed.headers.get("Content-Encoding") == "gzip" and len(packed.data) < len(plain.data) / 3,
      f"{packed.headers.get('Content-Encoding')} {len(packed.data)}")
check("…and unpacks to exactly the same answer", _gz.decompress(packed.data) == plain.data)
check("…telling caches it depends on the client", "Accept-Encoding" in packed.headers.get("Vary", ""))
check("a client that doesn't ask for gzip gets plain JSON", plain.headers.get("Content-Encoding") is None)
small = cl.get("/api/version", headers={"Accept-Encoding": "gzip"})
check("tiny answers aren't worth compressing", small.headers.get("Content-Encoding") is None)
js = cl.get("/static/js/10-store.js", headers={"Accept-Encoding": "gzip"})
check("files sent as-is (scripts the app caches, attachments) are left alone", js.status_code == 200 and js.headers.get("Content-Encoding") is None)
cors = cl.get("/api/notes?limit=200", headers={"Accept-Encoding": "gzip", "Origin": "https://example.test"})
check("cross-origin answers keep both Vary entries", set(x.strip() for x in cors.headers.get("Vary", "").split(",")) >= {"Origin", "Accept-Encoding"},
      cors.headers.get("Vary"))
import urllib.request as _ur
_req = _ur.Request(f"{B}/api/events", headers={"Accept-Encoding": "gzip"})
with _ur.urlopen(_req, timeout=5) as _r:
    first = _r.readline()
    check("the live stream is never compressed (it would sit in a buffer instead of arriving)",
          _r.headers.get("Content-Encoding") is None and first.startswith(b"event: connected"), str(first[:40]))

print("\n▸ The server at rest")
import subprocess, urllib.request
def _ctx(pid):
    n = 0
    for t in os.listdir(f"/proc/{pid}/task"):
        try:
            for l in open(f"/proc/{pid}/task/{t}/status"):
                if l.startswith(("voluntary_ctxt", "nonvoluntary_ctxt")): n += int(l.split()[1])
        except OSError: pass
    return n
try:
    import waitress  # noqa: F401  the phone runs waitress; the dev server polls on its own
    env = dict(os.environ, QS_DB=os.path.join(tempfile.mkdtemp(), "idle.db"), QS_PORT="5419")
    srv = subprocess.Popen([sys.executable, os.path.join(here, "app.py")], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try: urllib.request.urlopen("http://127.0.0.1:5419/api/version", timeout=1); break
        except Exception: time.sleep(0.25)
    stream = urllib.request.urlopen("http://127.0.0.1:5419/api/events")   # the app is open
    time.sleep(2); c0 = _ctx(srv.pid); time.sleep(15); idle = _ctx(srv.pid) - c0
    t0 = time.perf_counter(); urllib.request.urlopen("http://127.0.0.1:5419/api/version").read(); lat = time.perf_counter() - t0
    srv.terminate(); srv.wait(5)
    check(f"idle with the app open, the server wakes at most 6 times in 15 s (was ~17, once a second): {idle}", idle <= 6, str(idle))
    check("…and still answers at once", lat < 0.2, f"{lat*1000:.0f} ms")
except ImportError:
    print("  (waitress not installed: skipped)")
hb = __import__("server.core", fromlist=["x"]).SSE_HEARTBEAT_S
check(f"the live stream's heartbeat ({hb} s) is as rare as the proxies allow: over 40 s, under nginx's 60 s", 40 <= hb < 60, str(hb))

with sync_playwright() as pw:
    b = pw.chromium.launch()

    print("\n▸ Search-as-you-type keeps the newest answer")
    pg = b.new_page(viewport={"width": 390, "height": 844})
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    sent = []
    pg.on("request", lambda r: "/api/search" in r.url and sent.append(r.url.split("q=")[1].split("&")[0]))
    pg.goto(B + "/"); pg.wait_for_timeout(2500)
    pg.evaluate("switchView('vNotes'); setSearchOpen(true)"); pg.wait_for_timeout(300)
    SLOW["ham"] = 1.5                      # the earlier, shorter query answers last
    box = pg.locator("#srchIn")
    box.fill("ham"); box.dispatch_event("input"); pg.wait_for_timeout(400)
    box.fill("hampi"); box.dispatch_event("input"); pg.wait_for_timeout(2600)
    SLOW.clear()
    shown = pg.evaluate("S.notes.map(n => n.id)")
    check("both searches went out, the slower first", sent[:2] == ["ham", "hampi"], str(sent))
    check("the list shows the answer for what the box says ('hampi'), not the late 'ham' one",
          shown == ["h2"], str(shown))
    pg.close()

    print("\n▸ A page of notes that arrives late")
    pg = b.new_page(viewport={"width": 390, "height": 844})
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto(B + "/"); pg.wait_for_timeout(2500)
    pg.evaluate("switchView('vNotes')"); pg.wait_for_timeout(300)
    SLOW_PAGE[0] = 3.0                     # page 2 answers well after the search does
    pg.evaluate("S.total = 999; S.loadedCount = 2; void loadMore()")   # scrolled to the end: page 2 requested (void: do not wait for it)
    pg.wait_for_timeout(200)
    pg.evaluate("S.q = 'hampi'; void loadNotes()")                    # what the search box does on input
    pg.wait_for_timeout(1500)
    searched = pg.evaluate("S.notes.map(n => n.id)")
    pg.wait_for_timeout(3000)
    SLOW_PAGE[0] = 0
    shown = pg.evaluate("S.notes.map(n => n.id)")
    check("the search answered first", searched == ["h2"], str(searched))
    check("a page requested before a search doesn't land in the search results when it arrives later", shown == ["h2"], str(shown))
    check("…and the loading spinner is cleared", pg.locator("#moreSpin").count() == 0)
    pg.close()

    print("\n▸ Waiting for an Ask answer")
    def polls_over(minutes, live):
        pg = b.new_page(viewport={"width": 390, "height": 844})
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        pg.clock.install()
        hits = []
        pg.route("**/api/ask/wait1", lambda r: (hits.append(1), r.fulfill(json={"status": "pending"})))
        pg.goto(B + "/"); pg.clock.run_for(3000); pg.wait_for_timeout(500)
        pg.evaluate(f"""() => {{ sseLive = {'true' if live else 'false'};
            const t = {{id:'wait1', status:'pending', kind:'write'}}; S.askActive = t; watchAsk(t); }}""")
        for _ in range(minutes * 60):           # step 1 s at a time so each check's fetch lands before the next timer
            pg.clock.run_for(1000); pg.wait_for_timeout(15)
            pg.evaluate("sseLive = %s" % ("true" if live else "false"))   # the test server's own stream must not flip it
        pg.close(); return len(hits)
    live_n, down_n = polls_over(5, True), polls_over(5, False)
    print(f"     5 minutes of a long write: {live_n} checks with the live channel up, {down_n} with it down")
    check("with the live channel up, a 5-minute wait checks at most 30 times (was 100, every 3 s)", live_n <= 30, str(live_n))
    check("with the live channel down, it still checks every 3 s", down_n >= 90, str(down_n))

    print("\n▸ Nothing animates forever")
    COUNT = """() => document.getAnimations().filter(a => a.playState === 'running'
                 && a.effect && a.effect.getComputedTiming().iterations === Infinity).length"""
    pg = b.new_page(viewport={"width": 390, "height": 844})
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto(B + "/"); pg.wait_for_timeout(2500)
    pg.evaluate("switchView('vNotes'); renderNotes()"); pg.wait_for_timeout(800)
    dots = pg.locator(".dot.pending, .dot.force").count()
    check("the notes list marks the two notes waiting for the AI", dots >= 2, str(dots))
    check("…with a pulse that ends: no never-ending animation on the list", pg.evaluate(COUNT) == 0, str(pg.evaluate(COUNT)))
    pg.wait_for_timeout(7000)
    running = pg.evaluate("() => document.getAnimations().filter(a => a.playState === 'running').length")
    check("after a few seconds nothing on screen is animating at all", running == 0, str(running))
    pg.evaluate("""() => { const d = document.createElement('div');
        d.innerHTML = '<div class="hs hs-agent stalled"><div class="hs-row"><span class="hs-dot"></span><span>x</span></div></div>';
        document.body.appendChild(d); }""")
    pg.wait_for_timeout(200)
    check("Home's status dot pulses a few times and stops", pg.evaluate(COUNT) == 0, str(pg.evaluate(COUNT)))
    pg.close()

    b.close()

print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
