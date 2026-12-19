#!/usr/bin/env python3
"""Share to Quicksilver: a shared link or text is filed into the note it belongs to.

Before: every share became a new one-line note. Now it opens a sheet with a
search bar to find the note to add it to, suggestions before you type, New
note, a line of your own, and Undo; closed without choosing, it waits in
Arrived. Offline: nothing fetches the page.

    python sharein_test.py            (SHOTS=dir to save screenshots)
"""
import os, sys, re, io, tempfile, threading, time, sqlite3
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
PORT = 5443
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "si.db"))
cl = qs.app.test_client()
from server import share_in as si
db = sqlite3.connect(os.environ["QS_DB"]); db.row_factory = sqlite3.Row
def notes(): return db.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
def body(nid): return db.execute("SELECT body FROM notes WHERE id=?", (nid,)).fetchone()[0]
def share(**kw):
    from urllib.parse import urlencode
    r = cl.get("/share-target?" + urlencode(kw))
    loc = r.headers.get("Location", "")
    return loc.split("share=")[1] if "share=" in loc else None, loc

print("\n▸ Reading what the sharing app sent")
check("a link in the url field, with a title", si.compose("ISRO crew test", "", "https://x.org/a")[2] == "ISRO crew test https://x.org/a")
lab, url, b = si.compose("", "Look at this https://www.thehindu.com/a/b.ece?utm_source=wa&id=7 later", "")
check("a link inside the text is found, and the words around it kept", url == "https://www.thehindu.com/a/b.ece?id=7" and lab == "Look at this later", (lab, url))
check("…tracking parameters removed from the saved link", "utm_source" not in b, b)
check("plain text with no link is kept as written", si.compose("", "Buy rice and dal", "")[2] == "Buy rice and dal")
check("the same page shared two ways is one link",
      si.normalize_url("https://www.thehindu.com/a/b.ece/?utm_source=wa#top") == si.normalize_url("http://thehindu.com/a/b.ece"))
check("…but a different page is not", si.normalize_url("https://x.org/a?id=1") != si.normalize_url("https://x.org/a?id=2"))
src = open(os.path.join(here, "server", "share_in.py")).read()
check("nothing in the share path fetches the web", not re.search(r"^\s*(import|from)\s+(requests|urllib\.request|http\.client)", src, re.M)
      and "urlopen" not in src)

print("\n▸ Sharing opens the sheet instead of making a note")
rl = cl.post("/api/notes", json={"body": "Reading list\nhttps://arstechnica.com/ai/x on-device AI\nhttps://example.org/y another"}).get_json()["id"]
trip = cl.post("/api/notes", json={"body": "Hampi trip plan\nBook the Kamalapur stay"}).get_json()["id"]
n0 = notes()
fp, loc = share(title="ISRO Gaganyaan crew module test", url="https://www.thehindu.com/sci-tech/gaganyaan/article9.ece?utm_source=whatsapp")
check("a shared link goes to the sheet, not straight to a new note", fp and loc.startswith("/?share=") and notes() == n0, loc)
info = cl.get(f"/api/share/{fp}").get_json()
check("the sheet knows the link, its site and title", info["host"] == "thehindu.com" and info["title"].startswith("ISRO") and "utm_" not in info["url"])
sug = {s["id"]: s for s in info["suggestions"]}
check("before you type it suggests the note that collects links", rl in sug and sug[rl]["why"] == "2 links", str(info["suggestions"]))
check("…and notes edited lately", trip in sug and sug[trip]["why"] == "Edited lately", str(info["suggestions"]))
d = cl.post(f"/api/saved/{fp}/decide", json={"as": "append", "note_id": rl, "extra": "for the weekend"}).get_json()
check("Save adds it to the chosen note, as one link line, with your own line under it",
      d.get("ok") and body(rl).endswith("ISRO Gaganyaan crew module test https://www.thehindu.com/sci-tech/gaganyaan/article9.ece\nfor the weekend"), body(rl)[-140:])
check("…and makes no new note", notes() == n0)

print("\n▸ It remembers")
fp2, _ = share(title="Chandrayaan update", url="https://www.thehindu.com/sci-tech/chandrayaan/a2.ece")
i2 = cl.get(f"/api/share/{fp2}").get_json()
check("the next link from that site suggests the same note first, saying why",
      i2["suggestions"] and i2["suggestions"][0]["id"] == rl and i2["suggestions"][0]["why"] == "Links from thehindu.com went here once", str(i2["suggestions"][:2]))
fp3, _ = share(text="Read again: http://thehindu.com/sci-tech/gaganyaan/article9.ece/#comments")
i3 = cl.get(f"/api/share/{fp3}").get_json()
check("a link already saved says where it is", [a["id"] for a in i3["already"]] == [rl], str(i3["already"]))
check("…and that note isn't offered again as a suggestion", rl not in [s["id"] for s in i3["suggestions"]])

print("\n▸ New note, Undo, and nothing lost")
n1 = notes()
d = cl.post(f"/api/saved/{fp2}/decide", json={"as": "note"}).get_json()
check("New note makes one note holding the link", d.get("ok") and notes() == n1 + 1 and "chandrayaan" in body(d["note_id"]))
before = body(rl)
fp4, _ = share(text="Quick idea for the trip: carry a tripod")
cl.post(f"/api/saved/{fp4}/decide", json={"as": "append", "note_id": trip})
u = cl.post(f"/api/saved/{fp4}/undo")
check("Undo takes the addition back out exactly", u.status_code == 200 and body(trip) == "Hampi trip plan\nBook the Kamalapur stay", body(trip))
waiting = [i["fp"] for i in cl.get("/api/saved").get_json()["items"]]
check("…and the share waits in Arrived again", fp4 in waiting, str(waiting))
check("a share closed without choosing also waits in Arrived", fp3 in waiting)
check("sharing a filed link again keeps the first filing's Undo intact", fp3 != fp)
cl.post(f"/api/saved/{fp}/undo")
check("…so that Undo still takes the first addition back out", "Gaganyaan" not in body(rl), body(rl)[-80:])
fp5, _ = share(title="ISRO Gaganyaan crew module test", url="https://www.thehindu.com/sci-tech/gaganyaan/article9.ece")
fp6, _ = share(text="https://thehindu.com/sci-tech/gaganyaan/article9.ece?utm_medium=x")
check("the same link shared twice while waiting is one capture", fp5 == fp6 or fp6 == fp, (fp, fp5, fp6))

print("\n▸ Files still make a note")
n2 = notes()
r = cl.post("/share-target", data={"text": "a photo of the receipt", "media": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "r.png", "image/png")},
            content_type="multipart/form-data")
check("a shared photo becomes a note with the photo, as before", r.status_code == 302 and "shared=" in r.headers["Location"] and notes() == n2 + 1, r.headers.get("Location"))
r = cl.post("/share-target", data={"title": "A post", "url": "https://example.com/p/1"}, content_type="multipart/form-data")
check("a link posted by an app that uses multipart opens the sheet too", "share=" in r.headers["Location"], r.headers.get("Location"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (browser part skipped: playwright not installed)")
    print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
time.sleep(1.2)
B = f"http://127.0.0.1:{PORT}"
SHOTS = os.environ.get("SHOTS")
with sync_playwright() as pw:
    b = pw.chromium.launch()
    print("\n▸ The sheet on a phone")
    pg = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    fpA, loc = share(title="Mars sample return delayed", url="https://www.nasa.gov/news/msr-update/")
    pg.goto(B + loc); pg.wait_for_timeout(2200)
    check("sharing in opens the sheet", pg.locator("#addSheet.on").count() == 1)
    check("…with the cursor in the search bar", pg.evaluate("document.activeElement && document.activeElement.id") == "siQ")
    check("…showing the link as a site chip", "nasa.gov" in pg.locator(".si-what").inner_text())
    check("…suggestions before you type", pg.locator(".si-list [data-si-pick]").count() >= 2)
    check("…and New note chosen until you pick something", "Save as a new note" in pg.locator("#addSave").inner_text())
    if SHOTS: pg.screenshot(path=os.path.join(SHOTS, "share-sheet.png"))
    pg.locator("#siQ").type("Hampi", delay=40); pg.wait_for_timeout(900)
    rows = pg.locator(".si-list [data-si-pick]")
    check("typing searches your notes as you type", rows.count() >= 1 and "Hampi trip plan" in rows.first.inner_text(), pg.locator(".si-list").inner_text()[:120])
    rows.first.click(); pg.wait_for_timeout(200)
    check("picking a note names it on the button", pg.locator("#addSave").inner_text() == "Add to Hampi trip plan", pg.locator("#addSave").inner_text())
    pg.locator("#siExtra").fill("for the rover talk")
    if SHOTS: pg.screenshot(path=os.path.join(SHOTS, "share-picked.png"))
    pg.locator("#addSave").click(); pg.wait_for_timeout(900)
    check("Save closes the sheet and says where it went", pg.locator("#addSheet.on").count() == 0 and "Added to Hampi trip plan" in pg.locator("#toasts").inner_text())
    check("…the note now holds the link and your line", "nasa.gov/news/msr-update" in body(trip) and body(trip).endswith("for the rover talk"), body(trip)[-120:])
    pg.locator("#toasts .toast-act").click(); pg.wait_for_timeout(900)
    check("Undo from the toast takes it back out", "nasa.gov" not in body(trip), body(trip)[-80:])
    cl.post(f"/api/saved/{fpA}/decide", json={"as": "append", "note_id": rl})
    fpB, locB = share(text="https://www.nasa.gov/news/msr-update/?utm_campaign=x")      # the same page, shared again later
    pg.goto(B + f"/?share={fpB}"); pg.wait_for_timeout(2000)
    check("a link already saved shows where, with Open", pg.locator(".si-dup").count() == 1 and "Already in" in pg.locator(".si-dup").inner_text() and pg.locator("[data-si-open]").count() == 1)
    pg.locator("#addBack").click(); pg.wait_for_timeout(400)
    check("closing without choosing keeps it in Arrived and says so", "Kept in Arrived" in pg.locator("#toasts").inner_text())
    pg.goto(B + "/"); pg.wait_for_timeout(2500)
    card = pg.locator(f'[data-sv="{fpB}"]')
    if card.count() == 0:
        pg.evaluate("showSaved()"); pg.wait_for_timeout(1500)
    card = pg.locator(f'[data-sv="{fpB}"]')
    check("in Arrived it says you shared it, from which site", card.count() == 1 and "You shared from nasa.gov" in card.inner_text(),
          card.inner_text()[:80] if card.count() else "not shown")
    if card.count():
        card.locator("[data-si-reopen]").click(); pg.wait_for_timeout(1500)
    check("…and 'Add to a note' reopens the same search sheet", pg.locator("#addSheet.on").count() == 1 and pg.locator("#siQ").count() == 1)
    pg.close(); b.close()

print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
