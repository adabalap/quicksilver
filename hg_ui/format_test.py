#!/usr/bin/env python3
"""Simple formatting: the editor writes Markdown, the note view renders it.

The toolbar above the keyboard (bold, italic, heading, bullets, numbers,
checkboxes, indent, outdent, quote), smart lists on Enter, Tab / Shift+Tab,
and the renderer for numbered, nested and checkbox lists and indented lines.
Also: the editor writes at the reading metrics (16px on a 24px line).

    python format_test.py      (SHOTS=dir for screenshots)
"""
import json, os, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "fm.db")); cl = qs.app.test_client()
from playwright.sync_api import sync_playwright
PORT = 5463
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
shots = os.environ.get("SHOTS")
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 393, "height": 851}, device_scale_factor=2)
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1400)
    F_ = lambda fn, t, s, e, *a: pg.evaluate(f"([t,s,e,a]) => {{ const r = FMT.{fn}(t,s,e,...a); return r && [r.text, r.start, r.end]; }}", [t, s, e, list(a)])

    print("\n▸ The text operations (pure)")
    check("bold wraps a selection", F_("wrap", "say hi now", 4, 6, "**") == ["say **hi** now", 6, 8])
    check("bold again unwraps it", F_("wrap", "say **hi** now", 6, 8, "**")[0] == "say hi now")
    check("bold with nothing selected puts the caret inside", F_("wrap", "ab", 1, 1, "**") == ["a****b", 3, 3])
    check("italic inside bold is not mistaken for unwrapping", F_("wrap", "**x**", 2, 3, "*")[0] == "***x***")
    check("bullets on two lines", F_("line", "milk\neggs", 0, 9, "bullet")[0] == "- milk\n- eggs")
    check("…and off again", F_("line", "- milk\n- eggs", 0, 13, "bullet")[0] == "milk\neggs")
    check("numbers count 1, 2, 3", F_("line", "a\nb\nc", 0, 5, "num")[0] == "1. a\n2. b\n3. c")
    check("bullets become numbers, not both", F_("line", "- a\n- b", 0, 7, "num")[0] == "1. a\n2. b")
    check("checkboxes", F_("line", "call Ravi", 0, 0, "check")[0] == "- [ ] call Ravi")
    check("Bullet on an empty line starts a list", F_("line", "Plan\n", 5, 5, "bullet")[0] == "Plan\n- ")
    check("a blank line inside a selection stays blank", F_("line", "a\n\nb", 0, 4, "bullet")[0] == "- a\n\n- b")
    check("heading cycles # → ## → ### → none",
          [F_("heading", x, 0, 0)[0] for x in ("Plan", "# Plan", "## Plan", "### Plan")] == ["# Plan", "## Plan", "### Plan", "Plan"])
    check("indent nests a list item two spaces", F_("indent", "- a\n- b", 5, 5, False)[0] == "- a\n  - b")
    check("outdent brings it back", F_("indent", "- a\n  - b", 7, 7, True)[0] == "- a\n- b")
    check("Tab indents a plain line too", F_("indent", "note", 2, 2, False)[0] == "  note")
    check("Enter continues a bullet", F_("enter", "- milk", 6, 6) == ["- milk\n- ", 9, 9])
    check("Enter continues a number, counting on", F_("enter", "1. a", 4, 4)[0] == "1. a\n2. ")
    check("Enter after a ticked box starts an empty one", F_("enter", "- [x] done", 10, 10)[0] == "- [x] done\n- [ ] ")
    check("Enter keeps the depth", F_("enter", "- a\n  - b", 9, 9)[0] == "- a\n  - b\n  - ")
    check("Enter on an empty item ends the list", F_("enter", "- a\n- ", 6, 6)[0] == "- a\n")
    check("Enter on a nested empty item steps out a level", F_("enter", "- a\n  - ", 8, 8)[0] == "- a\n- ")
    check("Enter in the middle of an item splits it into two items", F_("enter", "- milk eggs", 6, 6)[0] == "- milk\n-  eggs")
    check("Enter outside a list is left to the keyboard", F_("enter", "hello", 5, 5) is None)

    print("\n▸ The note view renders it")
    md = lambda t: pg.evaluate("t => mdLite(t)", t)
    h = md("- a\n  - b\n    - c\n- d")
    check("nested bullets nest (an item's children inside it)", h == "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>", h)
    h = md("4. Opportunity\n5. Ownership")
    check("numbered lists keep their start", h.startswith('<ol start="4"><li>Opportunity</li><li>Ownership</li></ol>'), h)
    h = md("- [ ] call Ravi\n- [x] pay rent")
    check("checkboxes render as boxes, ticked or not", 'class="task"><input type="checkbox" disabled aria-label="Not done"/> call Ravi' in h and " checked" in h, h)
    h = md("Agenda\n- one\n- two\nThanks")
    check("a list right under a line of text is still a list (no <ul> inside <p>)", h == "<p>Agenda</p><ul><li>one</li><li>two</li></ul><p>Thanks</p>", h)
    h = md("# Title\nbody")
    check("a top heading is not wrapped in a paragraph", h.startswith("<h1>Title</h1><p>body</p>"), h)
    h = md("line\n    indented twice")
    check("a Tab at the start of a line keeps its indent", h.count('class="tab"') == 2, h)
    h = md("**bold** and *it* stay")
    check("bold and italic still work", "<strong>bold</strong>" in h and "<em>it</em>" in h)
    h = md("```\n- not a list\n```")
    check("code blocks are left alone", "<li>" not in h and "- not a list" in h, h)

    t = lambda body: pg.evaluate("b => noteTitle({body: b})", body)
    check("a title drops formatting marks", [t("# Groceries\nx"), t("- milk"), t("**Plan** for Q1"), t("1. First")] == ["Groceries", "milk", "Plan for Q1", "First"],
          str([t("# Groceries\nx"), t("- milk"), t("**Plan** for Q1"), t("1. First")]))

    print("\n▸ In the editor")
    pg.evaluate("openEditor('new')"); pg.wait_for_timeout(700)
    st = pg.evaluate("(()=>{const s=getComputedStyle(document.getElementById('edText')); return [s.fontSize, s.lineHeight, s.fontFamily.split(',').slice(0,2).join()]})()")
    check("the editor writes at the reading metrics: 16px on a 24px line, the phone's font", st == ["16px", "24px", '"QS Chip", system-ui'], str(st))        # QS Chip has one glyph, a drawing's label
    check("the formatting bar is there, nine buttons and the pen", pg.locator("#edFmt .fmt-b[data-fmt]").count() == 9 and pg.locator("#edFmt [data-ed=draw]").count() == 1)
    bars = pg.evaluate("(()=>{const t=document.getElementById('edFmt').getBoundingClientRect(); return [t.bottom, innerHeight, Math.min(...[...document.querySelectorAll('#edFmt .fmt-b')].map(b=>b.getBoundingClientRect().height))]})()")
    check("…at the bottom of the screen, above where the keyboard opens", abs(bars[0] - bars[1]) < 2, str(bars))
    check("…with 44px touch targets", bars[2] >= 44, str(bars))
    ta = pg.locator("#edText")
    ta.click(); pg.keyboard.type("Groceries")
    pg.locator('[data-fmt="heading"]').click()
    pg.keyboard.press("End"); pg.keyboard.press("Enter")
    pg.locator('[data-fmt="bullet"]').click()
    pg.keyboard.type("milk"); pg.keyboard.press("Enter"); pg.keyboard.type("eggs")
    pg.keyboard.press("Tab"); pg.keyboard.press("Enter"); pg.keyboard.press("Enter"); pg.keyboard.press("Enter")
    pg.keyboard.type("Done.")
    v = ta.input_value()
    check("typing with the bar and Enter makes a nested list; empty items step out, then end it",
          v == "# Groceries\n- milk\n  - eggs\nDone.", json.dumps(v))
    check("the editor kept focus through the toolbar taps", pg.evaluate("document.activeElement.id") == "edText")
    pg.keyboard.press("Control+z")
    check("the keyboard's undo still works", ta.input_value() != v, json.dumps(ta.input_value()))
    if shots:
        ta.fill("# Groceries\n- milk\n  - eggs\n- [ ] bread\n\n1. first\n2. second\n\nSome **bold** text."); pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(shots, "editor.png"))
        nid = cl.post("/api/notes", json={"body": ta.input_value()}).get_json()["id"]
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1200)
        pg.evaluate(f"openDetail('{nid}')"); pg.wait_for_timeout(900)
        pg.screenshot(path=os.path.join(shots, "rendered.png"))
    b.close()
print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
