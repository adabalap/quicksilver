#!/usr/bin/env python3
"""What you write without a connection arrives: once, in order, and whatever the server answers in between.

    python offline_test.py

Needs Playwright (the queue lives in the page). Skips cleanly without it.
"""
import io, json, os, sys, tempfile, threading, time

os.chdir(os.path.dirname(os.path.abspath(__file__)))
from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "o.db")); cl = qs.app.test_client()
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond:
        _ok += 1; print(f"  \033[32m✓\033[0m {name}")
    else:
        _bad += 1; print(f"  \033[31m✗ {name}\033[0m" + (f"  → {detail}" if detail != "" else ""))


PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc000000301010018dd8db00000000049454e44ae426082")
def form(aid, n, **more):
    s = {"w": 10, "h": 10, "s": [{"c": "#111", "k": 3, "p": [[1, 1, .5], [i + 2, 3, .5]]} for i in range(n)]}
    return {"kind": "sketch", "meta": json.dumps({"id": aid, "width": 10, "height": 10, "strokes": s}), "file": (io.BytesIO(PNG), "s.png", "image/png"), **more}


strokes = lambda aid: len(cl.get(f"/api/attachments/{aid}/strokes").get_json()["strokes"]["s"])

print("▸ The same drawing sent twice")
import mediastore
nid = cl.post("/api/notes", json={"body": "a plan"}).get_json()["id"]
both, real, got = threading.Barrier(2, timeout=8), mediastore.save_stream, []
def slow(*a):
    r = real(*a); both.wait(); return r                 # both have found no such drawing by now
mediastore.save_stream = slow
ts = [threading.Thread(target=lambda: got.append(qs.app.test_client().post(f"/api/notes/{nid}/attachments", data=form("Aa11Bb22Cc", 1), content_type="multipart/form-data").status_code)) for _ in (1, 2)]
[t.start() for t in ts]; [t.join() for t in ts]; mediastore.save_stream = real
check("at the same moment: stored once, and no error", sorted(got) == [200, 201] and len(cl.get(f"/api/notes/{nid}").get_json()["attachments"]) == 1, got)
r = cl.post(f"/api/notes/{nid}/attachments", data=form("Aa11Bb22Cc", 3), content_type="multipart/form-data")
check("again later, as it was: nothing changes", r.status_code == 200 and strokes("Aa11Bb22Cc") == 1)
r = cl.post(f"/api/notes/{nid}/attachments", data=form("Aa11Bb22Cc", 3, replace="1"), content_type="multipart/form-data")
check("drawn on while it waited: the new lines count", r.status_code == 200 and strokes("Aa11Bb22Cc") == 3, (r.status_code, strokes("Aa11Bb22Cc")))
other = cl.post("/api/notes", json={"body": "another"}).get_json()["id"]
check("another note can't take it over", cl.post(f"/api/notes/{other}/attachments", data=form("Aa11Bb22Cc", 1, replace="1"), content_type="multipart/form-data").status_code == 409 and strokes("Aa11Bb22Cc") == 3)

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("Playwright not installed — the rest skipped"); sys.exit(1 if _bad else 0)
PORT = 5498
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)

with sync_playwright() as pw:
    ctx = pw.chromium.launch().new_context(viewport={"width": 393, "height": 851}, service_workers="block")
    ctx.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    # MODE: ok, down, or what the server says to anything that writes
    MODE = {"is": "ok"}; SENT = []
    def gate(route):
        q, m = route.request, MODE["is"]
        if m == "down": return route.abort()
        if q.method == "GET": return route.fallback()
        path = q.url.split("/api", 1)[1].split("?")[0]; SENT.append((q.method, path))
        if m == "ok": return route.fallback()
        if m == "lost": route.fetch(); return route.abort()       # it arrives, the answer does not
        if m == "signin": return route.fulfill(status=200, content_type="text/html", body="<html>Sign in</html>")
        if isinstance(m, tuple) and m[0] == "create": return route.fulfill(status=m[1], body="{}") if (q.method, path) == ("POST", "/notes") else route.fallback()
        route.fulfill(status=m, content_type="text/html", body="<html>Bad gateway</html>")
    pg.route("**/api/**", gate)
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1000)
    J, wait = pg.evaluate, pg.wait_for_timeout
    queued = lambda: J("async () => (await idb.all('outbox')).map(o => o.kind)")
    find = lambda w: [n for n in cl.get("/api/notes?limit=50").get_json()["notes"] if w in n["body"]]
    def offline_note(words):
        MODE["is"] = "down"; J("setOnline(false)")
        i = J("async w => (await createNote(w, 'on', true)).id", words); J("async ([i, w]) => { await patchNote(i, {body: w + ', second line'}, true); }", [i, words])
        J("async i => { const c = document.createElement('canvas'); c.width = c.height = 4; const b = await new Promise(r => c.toBlob(r)); await uploadAttachment(i, 'sketch', b, {width:4, height:4, strokes:{w:4,h:4,s:[{c:'#111',k:1,p:[[1,1,.5],[2,2,.5]]}]}}); }", i)
        return i

    print("\n▸ Back online, and the server isn't ready")
    for mode, name in ((502, "a bad gateway"), (503, "busy"), ("signin", "a sign-in page in between"), (429, "too many requests")):
        i = offline_note(f"kept through {name}"); before = queued(); MODE["is"] = mode; J("setOnline(true)"); J("flushOutbox()"); wait(300)
        check(f"{name}: everything is still waiting", before == queued() == ["create", "patch", "attach"], (before, queued()))
        SENT.clear(); MODE["is"] = "ok"; J("flushOutbox()"); wait(400); g = cl.get(f"/api/notes/{i}").get_json()
        check("…and then it arrives, whole", queued() == [] and g["body"].endswith("second line") and len(g["attachments"]) == 1, (queued(), g))
    i = offline_note("the note before its changes"); MODE["is"] = ("create", 500); SENT.clear(); J("setOnline(true)"); J("flushOutbox()"); wait(400)
    check("the note itself fails: its changes don't run ahead of it", queued() == ["create", "patch", "attach"] and set(SENT) == {("POST", "/notes")}, (queued(), SENT))

    print("\n▸ Without your help")
    MODE["is"] = "ok"; SENT.clear(); pg.reload(); wait(1800)
    check("still waiting when the app was closed: sent when it starts", queued() == [] and len(find("the note before its changes")) == 1, queued())
    offline_note("two at once"); MODE["is"] = "ok"; SENT.clear(); J("(() => { NET.online = true; flushOutbox(); flushOutbox(); flushOutbox(); })()"); wait(700)
    check("asked three times at once, each thing is sent once", len(SENT) == 3 and queued() == [], SENT)

    MODE["is"] = "lost"; aid = "Lost11Lost"; J("setOnline(false)")
    put = "async ([i, a, n, old]) => { const c = document.createElement('canvas'); c.width = c.height = 4; const b = await new Promise(r => c.toBlob(r)), m = {width:4, height:4, strokes:{w:4,h:4,s:[{c:'#111',k:1,p:Array.from({length:n}, (_, k) => [k, 1, .5])}]}}; return old ? saveInText(b, m, {id:a}, 0) : uploadAttachment(i, 'sketch', b, m, a); }"
    points = lambda: len(cl.get(f"/api/attachments/{aid}/strokes").get_json()["strokes"]["s"][0]["p"])
    J(put, [nid, aid, 2, False]); first = points(); J(put, [nid, aid, 4, True]); MODE["is"] = "ok"; J("setOnline(true)"); J("flushOutbox()"); wait(700)
    check("a drawing that did arrive, though the phone never heard: what you drew on it since arrives too", first == 2 and points() == 4 and queued() == [], (first, points(), queued()))

    print("\n▸ A clear no")
    MODE["is"] = "down"; J("setOnline(false)"); J("i => patchNote(i, {body: 'too late'}, true)", other); MODE["is"] = "ok"; cl.delete(f"/api/notes/{other}"); cl.delete(f"/api/trash/{other}")
    J("$('toasts').innerHTML = ''"); J("setOnline(true)"); wait(500); check("a change to a note that is gone ends there", queued() == [], queued())
    J("idb.queue({kind:'create', id:'Toolong123', body:'x'.repeat(5_000_000)})"); J("flushOutbox()"); wait(900)
    check("a note the server can't take: you are told", queued() == [] and "too long" in pg.inner_text("#toasts"), (queued(), pg.inner_text("#toasts")))
    check("no script errors", errs == [], errs)

print(f"\n{_ok}/{_ok + _bad} passed" + ("  all green ✨" if not _bad else ""))
sys.exit(1 if _bad else 0)
