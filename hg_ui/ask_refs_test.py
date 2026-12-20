#!/usr/bin/env python3
"""Ask's source cards say what is true about each source, once.

Seen on the phone: an English answer citing two Telugu notes, each card showing
"100% match" beside "weak support" (a relative rank beside a word check that
cannot read Telugu), and the note's tags twice: as the snippet and as tags.

    python ask_refs_test.py
"""
import os, sys, tempfile, threading, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "ar.db"))
from server.ask import _ask_refs

print("\n▸ Judging whether a source backs the answer")
answer = "Pothana describes the lord as the root cause of creation, present at the beginning, end and middle [1][2]."
tel = {"id": "t1", "title": "పోతన భాగవతం", "text": "#literature #pothana #bagavatham\nఎవ్వనిచే జనించు జగము, ఎవ్వని లోపల నుండు లీనమై", "tags": ["literature", "pothana"]}
eng = {"id": "e1", "title": "Bhagavatam notes", "text": "#literature\nPothana calls the lord the root cause of creation, at the beginning and the end.", "tags": ["literature"]}
refs = {r["id"]: r for r in _ask_refs(answer, [tel, eng], ["t1", "e1"])}
check("a Telugu note cited by an English answer is not called weak: the word check can't judge it", refs["t1"]["level"] is None, refs["t1"]["level"])
check("an English note that says the same thing backs it", refs["e1"]["level"] == "strong", refs["e1"]["level"])
check("the snippet is the note's words, not its hashtags", "#" not in refs["t1"]["snippet"] and refs["t1"]["snippet"].startswith("ఎవ్వనిచే"), refs["t1"]["snippet"])
check("…and for the English note, the sentence that matches", refs["e1"]["snippet"].startswith("Pothana calls"), refs["e1"]["snippet"])
off = _ask_refs("Rent is due on the fifth of every month [1].", [eng], ["e1"])[0]
check("a source that doesn't say what the sentence claims is still caught", off["level"] == "weak", off["level"])
only_tags = {"id": "h1", "title": "x", "text": "#a #b #c", "tags": ["a"]}
check("a note that is only hashtags shows no snippet rather than its tags", "#" not in _ask_refs("Some claim here [1].", [only_tags], ["h1"])[0]["snippet"])

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (browser part skipped)"); print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
threading.Thread(target=lambda: qs.app.run(port=5446, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
with sync_playwright() as pw:
    b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 390, "height": 844})
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto("http://127.0.0.1:5446/"); pg.wait_for_timeout(2000)
    print("\n▸ The card")
    html = pg.evaluate("""(refs) => refs.map(r => askRefCard(r, 0)).join('')""",
                       [dict(refs["t1"], relevance=1.0), dict(refs["e1"], relevance=1.0), dict(off, n=3, relevance=0.98)])
    pg.evaluate("h => { const d = document.createElement('div'); d.id = 'probe'; d.innerHTML = h; document.body.appendChild(d); }", html)
    cards = pg.locator("#probe .ask-ref-card")
    texts = [cards.nth(i).inner_text() for i in range(cards.count())]
    check("no '% match' figure (a relative rank that read 100% for every top source)", not any("% match" in t for t in texts), texts[0][:80])
    check("the Telugu source shows no verdict it can't back up", "Backs" not in texts[0] and "Barely" not in texts[0], texts[0])
    check("the English source says it backs the answer", "Backs this" in texts[1], texts[1])
    check("the off-topic source says it barely mentions it", "Barely mentions this" in texts[2], texts[2])
    check("tags appear once, under the snippet", all(t.count("#literature") <= 1 for t in texts), texts[0])
    check("the Telugu title is Telugu", "పోతన భాగవతం" in texts[0])
    b.close()
print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
