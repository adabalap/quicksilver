#!/usr/bin/env python3
"""Colours and drawings on the screen (static/js/64-ink.js): in the editor, in an open note, on every theme, offline.

What the text looks like in the database is marks_test. Here: the colour stays on its words while you go on
writing; the coloured layer lies exactly on the text box's own letters; the colours are readable on all note
backgrounds; a drawing goes where the cursor is, never in the middle of a word, and is never lost.

    python ink_test.py      (SHOTS=dir for screenshots)
"""
import io, json, os, sqlite3, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:400]}" if detail != "" else ""))

from e2e_test import load_app
from flask import request
qs = load_app(os.path.join(tempfile.mkdtemp(), "ink.db")); cl = qs.app.test_client()
from server import marks as M
SENT, FAIL = [], {"upload": 0}
@qs.app.before_request
def _watch():
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and "/recall" not in request.path:
        SENT.append((request.method, request.path, (request.get_json(silent=True) or {}) if request.is_json else {}))
    if FAIL["upload"] and request.path.endswith("/attachments"): return {"error": "The phone is full"}, 507
from playwright.sync_api import sync_playwright
PORT = 5489
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
shots = os.environ.get("SHOTS")
R, O, G, B, V = 1, 2, 3, 4, 5
def seen(body):
    t, p = M.parse(body); return {t[s:e]: v for s, e, v in M._runs(p)}
note = lambda body, **k: cl.post("/api/notes", json={"body": body, **k}).get_json()["id"]
get = lambda n: cl.get(f"/api/notes/{n}").get_json()
strokes = lambda aid: cl.get(f"/api/attachments/{aid}/strokes").get_json()["strokes"]["s"]

with sync_playwright() as pw:
    br = pw.chromium.launch(args=["--font-render-hinting=none"])
    def page(scheme="light", **ls):
        ctx = br.new_context(viewport={"width": 393, "height": 851}, device_scale_factor=2, color_scheme=scheme, service_workers="block")
        pg = ctx.new_page(); pg.errs = []
        pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.add_init_script("try{localStorage.setItem('hg_tour','1');" + "".join(f"localStorage.setItem('{k}','{v}');" for k, v in ls.items()) + "}catch(e){}")
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1000); return pg
    pg = page()
    J = pg.evaluate
    ta = pg.locator("#edText")
    def write(body=""):
        J("openEditor('new')"); pg.wait_for_timeout(200); J("b => { INKED.set(b); autoGrow($('edText')); }", body); pg.wait_for_timeout(60)
    def sel(w, nth=0, n=None):
        J("([w,k,n]) => { const t = $('edText'); t.focus(); let i = -1; for (; k >= 0; k--) i = t.value.indexOf(w, i + 1); t.setSelectionRange(i, i + (n ?? w.length)); }", [w, nth, n]); pg.wait_for_timeout(110)
    caret = lambda i: (J("i => { const t = $('edText'); t.focus(); t.setSelectionRange(i < 0 ? t.value.length : i, i < 0 ? t.value.length : i); }", i), pg.wait_for_timeout(90))
    ink = lambda c: (pg.locator(f"#edInk [data-ink={c}]").click(), pg.wait_for_timeout(60))
    body = lambda: J("INKED.body()")
    def leave(): J("async () => { clearTimeout(Ed.timer); Ed.open = false; $('edLayer').classList.remove('on'); INKED.set(''); }")
    def draw(lines, box="#skCv"):
        b = pg.locator(box).bounding_box()
        for l in lines:
            pg.mouse.move(b["x"] + l[0][0] * b["width"], b["y"] + l[0][1] * b["height"]); pg.mouse.down()
            for x, y in l[1:]: pg.mouse.move(b["x"] + x * b["width"], b["y"] + y * b["height"], steps=4)
            pg.mouse.up()
    LINE = [[(.2, .3), (.7, .34)]]
    on = lambda s: J("s => $(s).classList.contains('on')", s)

    print("▸ Colours while you write")
    write("Duster and కారు క్షేమం\n- milk\n- eggs")
    check("no colours in sight until something is selected", not pg.locator("#edInk").is_visible())
    sel("Duster", n=3); check("then: five inks, four highlighters, none", pg.locator("#edInk .ink-b").count() == 10 and pg.locator("#edInk").is_visible())
    r = J("(() => { const a = [...document.querySelectorAll('#edInk .ink-b')].map(b => b.getBoundingClientRect()); return [Math.min(...a.map(x => x.left)), Math.max(...a.map(x => x.right)), Math.min(...a.map(x => Math.min(x.width, x.height)))]; })()")
    check("…all on the screen, each a finger wide", r[0] >= 0 and r[1] <= 393 and r[2] >= 34, r)
    ink("r"); check("part of a word", seen(body()) == {"Dus": R}, seen(body()))
    check("the selection and the keyboard stay, for a second colour", J("[$('edText').selectionStart, $('edText').selectionEnd, document.activeElement.id]") == [0, 3, "edText"])
    pg.locator("#edInk [data-paper=y]").click(); check("a highlighter goes with an ink", seen(body()) == {"Dus": 8 + R})
    ink("r"); check("the same ink again takes it off", seen(body()) == {"Dus": 8})
    pg.locator("#edInk [data-noink]").click(); check("the eraser takes everything off", seen(body()) == {})
    sel("క్షే", n=1); ink("b"); check("Telugu: never half a letter", seen(body()) == {"క్షే": B}, seen(body()))
    sel("క్షే"); pg.locator("#edInk [data-noink]").click(); sel("షే", n=2); ink("b"); check("…from its middle either", seen(body()) == {"క్షే": B}, seen(body()))
    J("$('edText').setSelectionRange(0, $('edText').value.length)"); pg.wait_for_timeout(100); ink("g")
    check("a whole note at once: the list stays a list", seen(body()) == {"Duster and కారు క్షేమం": G, "milk": G, "eggs": G} and M.words(body()).endswith("- milk\n- eggs"), body())
    ink("g"); check("…and off again with one tap", seen(body()) == {}, seen(body()))
    caret(0); check("nothing selected: they are gone", not pg.locator("#edInk").is_visible())

    print("\n▸ …stay on their words")
    write("The Duster is due"); sel("Duster"); ink("r")
    caret(10); pg.keyboard.type("s now "); check("finishing a word keeps its colour, the next word has none", seen(body()) == {"Dusters": R}, seen(body()))
    caret(6); pg.keyboard.type("XY"); check("typing inside it too", seen(body()) == {"DuXYsters": R}, seen(body()))
    caret(0); pg.keyboard.type("Hey, "); check("writing before it moves it along", seen(body()) == {"DuXYsters": R} and M.words(body()).startswith("Hey, The Du"))
    J("(() => { const t = $('edText'), i = t.value.indexOf('DuXYsters'); t.setSelectionRange(i, i + 9); document.execCommand('insertText', false, 'Duster'); })()")
    check("autocorrect replaces the word, the colour stays", seen(body()) == {"Duster": R}, seen(body()))
    was = body(); sel("Duster"); pg.keyboard.press("Backspace"); gone = seen(body()); pg.keyboard.press("Control+z"); pg.wait_for_timeout(60)
    check("deleted and undone: it is back, coloured", gone == {} and body() == was, (gone, body()))
    write("one\ntwo\nthree"); sel("two"); ink("v"); sel("three"); ink("o"); J("$('edText').setSelectionRange(0, 13)"); J("edFmt('bullet')"); pg.wait_for_timeout(60)
    check("the toolbar turns three lines into a list around them", seen(body()) == {"two": V, "three": O} and M.words(body()) == "- one\n- two\n- three", body())
    J("edFmt('indent')"); J("edFmt('num')"); check("…indents and numbers it", seen(body()) == {"two": V, "three": O}, body())
    write("call ravi"); sel("ravi"); ink("b"); J("edFmt('bold')"); check("bold around a colour", body() == "call **\u2063\u2060\u2064ravi\u2063\u2063**", repr(body()))
    check("backspace never hits something you can't see", J("(() => { const t = $('edText'); return /[\\u2060-\\u2064]/.test(t.value); })()") is False)

    print("\n▸ The coloured layer lies on the text box's own letters")
    LONG = "Meeting with Ravi at the కారు showroom, అడ్వాన్స్ ఇరవై వేలు కట్టాను, rest by March. Supercalifragilisticexpialidociousandmore\n\n- [ ] ఇన్సూరెన్స్ రెన్యూవల్ before 12/03\n    indented, with  two  spaces\n" + "క్షేత్రం " * 12
    for font in ("system", "anek", "tiro", "serif"):
        J("f => setNoteFont(f)", font); write(LONG); J("async () => { await document.fonts.ready; }"); pg.wait_for_timeout(350); J("document.activeElement.blur()"); pg.wait_for_timeout(60)
        box = pg.locator("#edLayer .ed-sc").bounding_box(); clip = {"x": 0, "y": box["y"], "width": 393, "height": 420}
        plain = pg.screenshot(clip=clip)
        J("(() => { const w = document.querySelector('#edLayer .ed-wrap'); INKED.under.textContent = INKED.text; w.classList.add('lit'); })()"); lit = pg.screenshot(clip=clip)
        from PIL import Image, ImageChops
        d = ImageChops.difference(Image.open(io.BytesIO(plain)).convert("L"), Image.open(io.BytesIO(lit)).convert("L"))
        off = sum(d.point(lambda v: 255 if v > 60 else 0).histogram()[255:]); check(f"pixel for pixel: {font}", off <= 40, f"{off} pixels differ")
    J("setNoteFont('system')")
    write(LONG); sel("ఇరవై"); ink("r"); pg.wait_for_timeout(80); check("with colours it is on", "lit" in J("document.querySelector('#edLayer .ed-wrap').className"))
    J("INKED.under.style.wordSpacing = '9px'; INKED.draw()"); pg.wait_for_timeout(120)
    check("if it ever breaks lines differently it goes away, and the letters are plain", "lit" not in J("document.querySelector('#edLayer .ed-wrap').className"))
    J("INKED.under.style.wordSpacing = ''"); write("plain words"); check("a note without colours is the plain text box", "lit" not in J("document.querySelector('#edLayer .ed-wrap').className")); leave()

    print("\n▸ In an open note")
    n = note("the car and the bus and the **big** bike\n- the last one\nhttps://a.in/x is the link"); J("n => openDetail(n)", n); pg.wait_for_timeout(700)
    def pick(w, nth, a=0, z=None):
        J("""([w,k,a,z]) => { const t = document.createTreeWalker($('noteReadText'), 4); let s = '', at = []; for (let n = t.nextNode(); n; n = t.nextNode()){ for (let i = 0; i < n.length; i++) at.push([n, i]); s += n.data; }
            let i = -1; for (; k >= 0; k--) i = s.indexOf(w, i + 1); const r = document.createRange(), e = at[i + (z ?? w.length) - 1]; r.setStart(...at[i + a]); r.setEnd(e[0], e[1] + 1); const g = getSelection(); g.removeAllRanges(); g.addRange(r); }""", [w, nth, a, z]); pg.wait_for_timeout(220)
    pick("the", 2); check("the strip slides in when text is selected", on("hlbar") and pg.locator("#hlbar .ink-b").count() == 10)
    r = J("(() => { const b = $('hlbar').getBoundingClientRect(); return [b.top, b.bottom, innerHeight]; })()"); check("…whole on the screen", r[0] > 0 and r[1] < r[2], r)
    pg.locator("#hlbar [data-ink=r]").click(); pg.wait_for_timeout(500)
    b_ = get(n)["body"]; t, p = M.parse(b_); at = [s for s, e, v in M._runs(p)]
    check("the third 'the' is coloured, not the first", at == [24] and t[24:27] == "the", (at, t))
    check("only the note's words were sent, nothing for the agent", SENT[-1][0] == "PATCH" and list(SENT[-1][2]) == ["body"] and get(n)["status"] != "force")
    pick("big", 0, 1, 2); pg.locator("#hlbar [data-ink=g]").click(); pg.wait_for_timeout(500); check("one letter inside bold", seen(get(n)["body"]).get("i") == G, seen(get(n)["body"]))
    pick("the last", 0); pg.locator("#hlbar [data-paper=p]").click(); pg.wait_for_timeout(500); check("in a list item", seen(get(n)["body"]).get("the last") == 24, seen(get(n)["body"]))
    h = J("$('noteReadText').innerHTML"); check("it shows: ink, marker, list and link all there", 'class="ik ik-r">the<' in h and "<strong>b<span" in h and '<li><mark class="hl hl-p">the last</mark> one</li>' in h and 'href="https://a.in/x"' in h, h)
    pick("the", 0, 0, 36); pg.locator("#hlbar [data-noink]").click(); pg.wait_for_timeout(500); check("the eraser clears what is selected, only that", seen(get(n)["body"]) == {"the last": 24}, seen(get(n)["body"]))
    J("closeDetail()")
    nc = note("- [ ] buy milk\n- [ ] eggs", note_type="checklist"); cl.patch(f"/api/notes/{nc}", json={"body": M.build("- [ ] buy milk\n- [ ] eggs", bytes([0] * 10 + [R] * 4 + [0] * 11))})
    J("n => openDetail(n)", nc); pg.wait_for_timeout(600); check("a checklist shows its colours too", J("document.querySelector('.cl-txt .ik-r')?.textContent") == "milk")
    J("closeDetail()"); pg.wait_for_timeout(200)

    print("\n▸ Readable on every note, light and dark")
    C = """()=>{ const cv = document.createElement('canvas').getContext('2d', {willReadFrequently:true}); cv.canvas.width = cv.canvas.height = 1;
      const over = (...cs) => { cv.clearRect(0,0,1,1); for (const c of cs){ cv.fillStyle = c; cv.fillRect(0,0,1,1); } return [...cv.getImageData(0,0,1,1).data].slice(0,3); };
      const L = c => { const f = c.map(v => { v /= 255; return v <= .03928 ? v/12.92 : ((v+.055)/1.055)**2.4; }); return .2126*f[0] + .7152*f[1] + .0722*f[2]; }, K = (a,b) => { const x = L(a), y = L(b); return (Math.max(x,y)+.05)/(Math.min(x,y)+.05); };
      const out = []; for (const nt in NOTE_THEMES){ localStorage.setItem('hg_note_theme', nt); _applyNtAttr();
        for (let i = 0; i < 8; i++){ const d = document.createElement('div'); d.className = 'ncard'; d.style.cssText = cardBg({id:'x', color_idx:i}); document.body.append(d); const pageBg = getComputedStyle(document.body).backgroundColor, bg = getComputedStyle(d).backgroundColor;
          for (const h of ['', ...MK.PAPER]) for (const k of ['', ...MK.INK]){ if (!h && !k) continue; const e = document.createElement(h ? 'mark' : 'span'); e.className = ((h ? 'hl hl-'+h : '') + (k ? ' ik ik-'+k : '')).trim(); d.append(e); const s = getComputedStyle(e), b = h ? over(pageBg, bg, s.backgroundColor) : over(pageBg, bg); out.push([K(over(`rgb(${b})`, s.color), b), nt, i, h, k]); }
          d.remove(); } } return out; }"""
    for name, args in (("light", {}), ("dark", {"scheme": "dark"}), ("black", {"scheme": "dark", "hg_black": "1"})):
        q = page(**args); r = q.evaluate(C); low = min(r); check(f"{name}: {len(r)} pairs of colour and note, all at least 4.4 : 1", low[0] >= 4.4, low)
        check(f"…inks alone at least 4.5 : 1", min(x for x in r if not x[3])[0] >= 4.5, min(x for x in r if not x[3])); q.context.close()

    print("\n▸ A drawing where the cursor is")
    SENT.clear(); write(); pg.keyboard.type("Kitchen plan"); pg.keyboard.press("Enter"); pg.keyboard.type("Sink by the window"); caret(16)
    pg.locator("[data-ed=draw]").click(); pg.wait_for_timeout(350)
    check("the pad opens over the editor", on("sketchSheet") and J("document.elementFromPoint(196, 400).id") == "skCv")
    draw(LINE); pg.locator("#skSave").click(); pg.wait_for_timeout(1200)
    made = [x for x in SENT if x[:2] == ("POST", "/api/notes")]; nid = J("Ed.noteId"); g = get(nid)
    check("a new note is made once, and the drawing belongs to it", len(made) == 1 and len(g["attachments"]) == 1, SENT)
    aid = g["attachments"][0]["id"]; check("under the cursor's line, no word cut in two", g["body"] == f"Kitchen plan\nSink by the window\n{M.drawing(aid)}", repr(g["body"]))
    check("a small drawing is a small picture", g["attachments"][0]["width"] == 1600 and 140 <= g["attachments"][0]["height"] < 500, g["attachments"][0])
    pg.keyboard.type("Tiles: matte"); check("the cursor is under it, ready to go on", M.words(body()) == "Kitchen plan\nSink by the window\nTiles: matte", repr(body()))
    if shots: pg.screenshot(path=f"{shots}/editor.png")
    lab = J("(() => { const i = $('edText').value.search(/[\\ue000-\\ue0ff]/); INKED.under.innerHTML = esc(INKED.text.slice(0, i)) + '<b id=q style=\"font-weight:400\">' + INKED.text[i] + '</b>'; const r = $('q').getBoundingClientRect(); INKED._lit = true; INKED.draw(); return [r.left, r.top, r.width, r.height]; })()")
    check("its label is a label, not an empty box", 60 < lab[2] < 100, lab)
    pg.mouse.click(lab[0] + 300, lab[1] + 8); pg.wait_for_timeout(250); check("a tap beside the label puts the cursor there", not on("sketchSheet"))
    pg.mouse.click(lab[0] + 30, lab[1] + 8); pg.wait_for_timeout(400); check("a tap on it opens the drawing, with its strokes", on("sketchSheet") and J("SK.strokes.length") == 1)
    draw([[(.2, .5), (.5, .6)]]); pg.locator("#skSave").click(); pg.wait_for_timeout(700)
    check("saved over the old one, in the same place", len(strokes(aid)) == 2 and len(get(nid)["attachments"]) == 1 and M.drawings(body()) == [aid])
    pg.locator("[data-ed=draw]").click(); pg.wait_for_timeout(300); pg.locator("#skBack").click(); pg.wait_for_timeout(250); check("back without drawing: nothing changed, still writing", not on("sketchSheet") and on("edLayer") and M.drawings(body()) == [aid])
    pg.locator("[data-ed=draw]").click(); pg.wait_for_timeout(300); pg.go_back(); pg.wait_for_timeout(350); check("the phone's Back closes the pad, not the editor", not on("sketchSheet") and on("edLayer"))
    pg.locator("#edDone").click(); pg.wait_for_timeout(900)
    J("n => openDetail(n)", nid); pg.wait_for_timeout(900)
    order = J("[...$('noteReadText').querySelectorAll('p,figure')].map(e => e.tagName === 'FIGURE' ? 'DRAWING' : e.innerText)"); check("in the note it stands between the lines", order == ["Kitchen plan\nSink by the window", "DRAWING", "Tiles: matte"], order)
    check("…and not a second time above the text", pg.locator("#dBody .att-wrap .skp").count() == 0)
    check("the picture has loaded, as wide as the text", J("(() => { const i = document.querySelector('.ink img'); return i.complete && i.naturalWidth === 1600 && Math.abs(i.clientWidth - $('noteReadText').clientWidth) < 2; })()"))
    if shots: pg.screenshot(path=f"{shots}/note.png")
    pg.locator(".ink").click(); pg.wait_for_timeout(500); check("a tap on it opens the pad, not the editor", on("sketchSheet") and not on("edLayer") and J("SK.strokes.length") == 2)
    draw([[(.6, .5), (.8, .6)]]); pg.locator("#skSave").click(); pg.wait_for_timeout(900); check("changed from the note", len(strokes(aid)) == 3 and pg.locator(".ink").count() == 1)
    cl.patch(f"/api/attachments/{aid}", json={"transcript": "A line from left to right"}); J("refreshDetail()"); pg.wait_for_timeout(500)
    pg.locator(".ink-read summary").click(); check("what was read in it is one tap away", "A line from left to right" in pg.locator(".ink-read").inner_text())
    d = J("(() => { const x = noteToDoc(S.cur); return [x.html, x.md, x.inText.size]; })()"); check("printed at its place; shared text has no codes", d[0].index("window") < d[0].index("<img") < d[0].index("Tiles") and "att:" not in d[1] and d[2] == 1, d)
    J("closeDetail()")

    print("\n▸ …and it is never lost")
    J("n => openEditor('edit', S.notes.find(x => x.id === n))", nid); pg.wait_for_timeout(300); SENT.clear(); pg.locator("#edDone").click(); pg.wait_for_timeout(700)
    check("opened and closed: nothing sent", SENT == [], SENT)
    J("n => openEditor('edit', S.notes.find(x => x.id === n))", nid); pg.wait_for_timeout(300)
    J("(() => { const t = $('edText'), i = t.value.search(/[\\ue000-\\ue0ff]/); t.focus(); t.setSelectionRange(i + 1, i + 1); })()"); pg.keyboard.press("Backspace")
    check("one Backspace takes the label", M.drawings(body()) == []); pg.keyboard.press("Control+z"); pg.wait_for_timeout(60); check("undo brings it back", M.drawings(body()) == [aid])
    pg.keyboard.press("Backspace"); pg.wait_for_timeout(50); J("$('toasts').innerHTML = ''"); pg.locator("#edDone").click(); pg.wait_for_timeout(900)
    g = get(nid); check("taken out of the text, it is still in the note, and you are told", M.drawings(g["body"]) == [] and len(g["attachments"]) == 1 and "still in this note" in pg.locator("#toasts").inner_text(), pg.locator("#toasts").inner_text())
    J("n => openDetail(n)", nid); pg.wait_for_timeout(600); check("…above the text, where sketches are", pg.locator("#dBody .att-wrap .skp").count() == 1); J("closeDetail()")
    write("Before"); caret(-1); FAIL["upload"] = 1; pg.locator("[data-ed=draw]").click(); pg.wait_for_timeout(300); draw(LINE); pg.locator("#skSave").click(); pg.wait_for_timeout(900)
    check("the server refuses it: the pad stays with the drawing, and says why", on("sketchSheet") and J("SK.strokes.length") == 1 and "The phone is full" in pg.locator("#toasts").inner_text() and M.drawings(body()) == [], pg.locator("#toasts").inner_text())
    FAIL["upload"] = 0; pg.locator("#skSave").click(); pg.wait_for_timeout(900); check("a second Save works", not on("sketchSheet") and len(M.drawings(body())) == 1 and len(get(J("Ed.noteId"))["attachments"]) == 1)
    other = M.drawings(body())[0]; J("(() => { window.__c = $('edText').value.match(/[\\ue000-\\ue0ff]/)[0]; })()"); leave()
    write("Another note"); pg.wait_for_function("document.activeElement === $('edText')"); J("(() => { const t = $('edText'); t.setSelectionRange(12, 12); document.execCommand('insertText', false, ' x' + window.__c + 'y'); })()"); pg.wait_for_timeout(60)
    check("its label pasted into another note is not that drawing, and not shown either", body() == pg.input_value("#edText") == "Another note xy", repr(pg.input_value("#edText"))); leave()

    print("\n▸ Without a connection")
    pg.route("**/api/**", lambda r: r.abort()); J("setOnline(false)"); write("Offline idea"); caret(-1); pg.locator("[data-ed=draw]").click(); pg.wait_for_timeout(300); draw(LINE); pg.locator("#skSave").click(); pg.wait_for_timeout(700)
    check("the pad closes, the drawing has its place", not on("sketchSheet") and len(M.drawings(body())) == 1, pg.locator("#toasts").inner_text())
    off_id = M.drawings(body())[0]; J("id => { delete INK_FRESH[id]; }", off_id)            # as after a restart: only the waiting upload has the strokes
    J("id => edDraw(id)", off_id); pg.wait_for_timeout(300); draw([[(.3, .5), (.6, .5)]]); pg.locator("#skSave").click(); pg.wait_for_timeout(500)
    check("it can be changed while it waits", J("async id => (await idb.all('outbox')).filter(o => o.kind === 'attach').map(o => [o.aid === id, o.meta.strokes.s.length])", off_id) == [[True, 2]])
    J("closeEditor()"); pg.wait_for_timeout(500); pg.unroute("**/api/**"); J("flushOutbox()"); pg.wait_for_timeout(1500)
    g = next((x for x in cl.get("/api/notes?limit=20").get_json()["notes"] if "Offline idea" in x["body"]), None)
    check("back online: one note, one drawing, at its place", g and [a["id"] for a in g["attachments"]] == [off_id] == M.drawings(g["body"]) and len(strokes(off_id)) == 2, g and (g["body"], g["attachments"]))
    fresh = page(); fresh.route("**/strokes", lambda r: r.abort()); fresh.evaluate("n => openDetail(n)", g["id"]); fresh.wait_for_timeout(700); fresh.locator(".ink").click(); fresh.wait_for_timeout(500)
    check("strokes that can't be fetched never open as an empty page to save over", not fresh.evaluate("$('sketchSheet').classList.contains('on')"))
    fits = []
    for w in (360, 393):
        fresh.set_viewport_size({"width": w, "height": 700}); fresh.wait_for_timeout(120)
        for cls, label in (("ag", "Agent off"), ("off", "Offline"), ("q", "12 queued"), ("q", "1284 queued")):
            fresh.evaluate("([c, l]) => { _syncEl.className = 'syncchip ' + c; _syncEl.innerHTML = `<span class=\"sc-dot\"></span><span class=\"sc-l\">${l}</span>`; }", [cls, label])
            fits.append(fresh.evaluate("(() => { const m = document.querySelector('.hdr .wordmark'), h = document.querySelector('.hdr'), l = _syncEl.querySelector('.sc-l'); return [m.scrollWidth <= m.clientWidth, h.scrollWidth <= h.clientWidth, l.scrollWidth <= l.clientWidth]; })()"))
    check("the app's name is whole beside every state, on a narrow phone too", all(a and b for a, b, _ in fits) and all(c for i, (*_, c) in enumerate(fits) if i % 4 < 3), fits)
    check("no script errors", not fresh.errs, fresh.errs); fresh.context.close()

    print("\n▸ The agent's version, for review")
    nr = note(f"renew insurence of duster\n{M.drawing(off_id)}\ncall ravi"); db = sqlite3.connect(os.environ["QS_DB"], timeout=20)
    pol = M.carry(M.build(f"renew insurence of duster\n{M.drawing('Qq11Ww22Ee')}\ncall ravi", bytes([0] * 6 + [R] * 9) + bytes(48)), "Renew the insurance of the Duster.\n\nCall Ravi.")
    db.execute("INSERT INTO enrichments (id, note_id, title, polished) VALUES ('er',?,?,?)", (nr, "Renewal", pol)); db.execute("UPDATE note_state SET status='pending' WHERE note_id=?", (nr,)); db.commit()
    J("loadNotes()"); pg.wait_for_timeout(500); J("n => openDetail(n)", nr); pg.wait_for_timeout(600); J("openAdoptReview()"); pg.wait_for_timeout(300)
    v = pg.input_value("#adoptText"); check("shown as text, with the drawing's label and no codes", "att:" not in v and any(0xe000 <= ord(x) <= 0xe0ff for x in v) and "\u2063" not in v, repr(v))
    J("(() => { const t = $('adoptText'); t.focus(); t.setSelectionRange(0, 0); document.execCommand('insertText', false, 'Do: '); })()"); pg.locator("#adoptConfirm").click(); pg.wait_for_timeout(700)
    b_ = get(nr)["body"]; check("your change to it, colours and drawing all kept", M.words(b_) == "Do: Renew the insurance of the Duster.\n\nCall Ravi." and seen(b_) == {"insurance": R} and M.drawings(b_) == ["Qq11Ww22Ee"], repr(b_))

    print("\n▸ Dark")
    dk = page("dark"); dk.evaluate("n => openDetail(n)", g["id"]); dk.wait_for_timeout(900)
    r = Image.open(io.BytesIO(dk.locator(".ink").screenshot())).convert("L"); h = r.histogram(); n_ = sum(h)
    paper = max(range(256), key=lambda i: h[i]); check("on a dark note the paper is dark and the ink light", paper < 90 and sum(h[170:]) > n_ * .002, (paper, sum(h[170:]) / n_))
    card = Image.open(io.BytesIO(dk.locator("#noteRead").screenshot())).convert("RGB").getpixel((6, 6)); inkbg = Image.open(io.BytesIO(dk.locator(".ink").screenshot())).convert("RGB").getpixel((6, 6))
    check("…and the paper is the note's own colour", max(abs(a - b) for a, b in zip(card, inkbg)) <= 3, (card, inkbg))
    if shots: dk.screenshot(path=f"{shots}/dark.png")
    J("n => openDetail(n)", g["id"]); pg.wait_for_timeout(700)
    card = Image.open(io.BytesIO(pg.locator("#noteRead").screenshot())).convert("RGB").getpixel((6, 6)); inkbg = Image.open(io.BytesIO(pg.locator(".ink").screenshot())).convert("RGB").getpixel((6, 6)); check("the same on a light one", max(abs(a - b) for a, b in zip(card, inkbg)) <= 3, (card, inkbg))
    check("no script errors anywhere", not pg.errs and not dk.errs, (pg.errs + dk.errs)[:3])
    br.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
