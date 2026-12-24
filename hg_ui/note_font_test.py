#!/usr/bin/env python3
"""Note text reads like a native notes app, with the serif as a choice.

The phone's own font (system-ui), 16px on a 1.5 line, the note's colour edge
to edge. Settings > Appearance > Note text switches to the book serif (Lora)
with its own reading layout, and the choice survives a reload.

    python note_font_test.py      (SHOTS=dir for before/after screenshots)
"""
import os, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "f.db"))
cl = qs.app.test_client()
BODY = ("Nobody knew everything\nLearned\nMade mistakes\nAsked questions\nFound mentors\nGrew\n\n"
        "4. OPPORTUNITY + OWNERSHIP\n\nWe can open doors. You walk through them.\n\n"
        "Say:\n\u201cA lot of people are investing their time in helping you with skills, technology, "
        "interviews and career readiness.\u201d")
nid = cl.post("/api/notes", json={"body": BODY}).get_json()["id"]

from playwright.sync_api import sync_playwright
PORT = 5451
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
time.sleep(1.2)
shots = os.environ.get("SHOTS")
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 393, "height": 851}, device_scale_factor=2.75)
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1500)

    def look():
        return pg.evaluate("""(() => { const t = document.getElementById('noteReadText'), c = document.getElementById('noteRead'),
            sh = document.getElementById('dBody'); const s = getComputedStyle(t), k = getComputedStyle(c);
            return {font: s.fontFamily, size: s.fontSize, lh: s.lineHeight, cw: c.getBoundingClientRect().width,
                    sw: sh.getBoundingClientRect().width, radius: k.borderTopLeftRadius, border: k.borderTopWidth}; })()""")

    print("\n▸ By default: the phone's own font, native size and spacing")
    pg.evaluate(f"openDetail('{nid}')"); pg.wait_for_timeout(900)
    a = look()
    check("note text uses the phone's font (system-ui first)", a["font"].startswith("system-ui"), a["font"])
    check("16px on a 24px line (Material body text)", a["size"] == "16px" and a["lh"] == "24px", f"{a['size']} / {a['lh']}")
    check("the note's colour runs edge to edge (no inset card)", abs(a["cw"] - a["sw"]) < 1 and a["radius"] == "0px" and a["border"] == "0px", str(a))
    if shots: pg.screenshot(path=os.path.join(shots, "note-native.png"))

    print("\n▸ Serif, chosen in Settings")
    pg.evaluate("setNoteFont('serif')"); pg.wait_for_timeout(500)
    a = look()
    check("Lora, at its reading size and spacing", a["font"].startswith("Lora") and a["size"] == "15.5px", f"{a['font'][:30]} {a['size']}")
    check("…in its card", a["radius"] == "16px", a["radius"])
    if shots: pg.screenshot(path=os.path.join(shots, "note-serif.png"))
    pg.reload(); pg.wait_for_timeout(1500)
    check("the choice survives a reload, set before first paint", pg.evaluate("document.documentElement.dataset.nf") == "serif")
    pg.evaluate("setNoteFont('system')"); pg.wait_for_timeout(300)
    check("and switches back", pg.evaluate("document.documentElement.dataset.nf") == "system")

    print("\n▸ In Settings")
    pg.evaluate("openSettings ? openSettings() : null"); pg.wait_for_timeout(700)
    check("Appearance offers four note fonts, the phone's chosen", pg.locator("#noteFontOpts button").count() == 4
          and pg.locator("#noteFontOpts button.on span").inner_text() == "Phone")
    b.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
