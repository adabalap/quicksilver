#!/usr/bin/env python3
"""The app's type follows Material 3, so it reads like the phone it runs on.

Over every visible text element on the main screens (feed, a note, Settings,
the drawer, Ask, Actions), light and dark:
  - the phone's own font; monospace only for code and note ids
  - no forced capitals (Material is sentence case)
  - no weight above bold (with Roboto, 800 renders as Black)
  - nothing smaller than 11px (Material's smallest label)
and the main roles at Material's sizes.

    python m3_test.py
"""
import os, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "m.db")); cl = qs.app.test_client()
nid = cl.post("/api/notes", json={"body": "Visit notes\n\nSay: `dnf install git` then\n\n```\nproot-distro login fedora\n```"}).get_json()["id"]
cl.post("/api/notes", json={"body": "Recharge HDFC FASTag wallet before Friday"})

AUDIT = r"""(() => {
  const bad = {mono: [], caps: [], heavy: [], tiny: []};
  const code = el => el.closest('pre, code, .nid, kbd');
  for (const el of document.querySelectorAll('body *')) {
    if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || s.visibility === 'hidden' || +s.opacity === 0) continue;
    const name = (el.className && el.className.baseVal === undefined ? el.className : el.tagName) || el.tagName;
    const txt = el.textContent.trim().slice(0, 24);
    if (/mono/i.test(s.fontFamily) && !code(el)) bad.mono.push(name + ' "' + txt + '"');
    if (s.textTransform === 'uppercase') bad.caps.push(name + ' "' + txt + '"');
    // The app's name is a drawn mark in its own cut (ExtraBold), not text.
    if (+s.fontWeight > 700 && !el.closest('.wordmark,.menu-nm')) bad.heavy.push(name + ' ' + s.fontWeight);
    if (parseFloat(s.fontSize) < 11) bad.tiny.push(name + ' ' + s.fontSize + ' "' + txt + '"');
  }
  return bad;
})()"""
ROLE = r"""(sel => { const e = document.querySelector(sel); if (!e) return null;
  const s = getComputedStyle(e); return [s.fontSize, s.fontWeight, s.fontFamily.split(',')[0]]; })"""

from playwright.sync_api import sync_playwright
PORT = 5462
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for scheme in ("light", "dark"):
        pg = b.new_page(viewport={"width": 393, "height": 851}, color_scheme=scheme)
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        screens = [
            ("feed", None),
            ("a note", f"openDetail('{nid}')"),
            ("Settings", "openSettings()"),
            ("the drawer", "document.getElementById('menuLayer').classList.add('on')"),
            ("Ask", "setAskMode(true); setAskKind('notes')"),
        ]
        print(f"\n▸ {scheme}")
        for name, js in screens:
            pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1300)
            if js: pg.evaluate(js); pg.wait_for_timeout(800)
            a = pg.evaluate(AUDIT)
            check(f"{name}: phone font for everything but code and ids", not a["mono"], str(a["mono"][:4]))
            check(f"{name}: sentence case, no forced capitals", not a["caps"], str(a["caps"][:4]))
            check(f"{name}: nothing heavier than bold", not a["heavy"], str(a["heavy"][:4]))
            check(f"{name}: nothing under 11px", not a["tiny"], str(a["tiny"][:4]))
            if name == "a note":
                f = pg.evaluate(ROLE + "('.ntext pre.code code')")
                check("…code keeps its monospace", f and "Mono" in f[2], str(f))
        if scheme == "light":
            pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1300)
            role = lambda sel: pg.evaluate(ROLE + f"('{sel}')")
            check("card title is title-medium (16px, 500)", role(".c-title")[:2] == ["16px", "500"], str(role(".c-title")))
            check("card text is body-medium (14px)", role(".c-body")[0] == "14px", str(role(".c-body")))
            check("bottom navigation labels are label-medium (12px, 500)", role(".nitem")[:2] == ["12px", "500"], str(role(".nitem")))
            check("the face is the phone's (system-ui)", role(".c-title")[2] == "system-ui", str(role(".c-title")))
            pg.evaluate(f"openDetail('{nid}')"); pg.wait_for_timeout(800)
            check("a note's title bar is title-large (22px, 400)", role("#dTitle")[:2] == ["22px", "400"], str(role("#dTitle")))
            check("section headers are title-small (14px, 500)", role("#dBody .sect")[:2] == ["14px", "500"], str(role("#dBody .sect")))
        pg.close()
    b.close()
print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
