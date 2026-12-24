#!/usr/bin/env python3
"""Cards and the note view say what the note says, cleanly.

Found at phone size on 18 Dec: titles cut mid-word ("India hub hirin" with a
stray "g" under it), checklist markers and raw URLs leaking onto cards, the
agent being offline announced twice, emoji mixed with line icons, "Details"
printed twice in one row, and fonts fetched from Google on every fresh load.

    python cards_test.py            (SHOTS=dir to save screenshots)
"""
import os, sys, re, tempfile, threading, time
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  (skipped: playwright not installed)"); sys.exit(0)
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
PORT = 5442
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "c.db"))
cl = qs.app.test_client()
NOTES = {
    "long": "Quarterly review slides: SAIE tower metrics, India hub hiring plan and the budget for next year",
    "list": "- [ ] call the plumber about the kitchen tap\n- [ ] pay electricity bill\n- [x] renew car insurance\n- [ ] book gas cylinder\n- [ ] school fees",
    "links": "Reading list\nhttps://www.thehindu.com/sci-tech/science/isro-gaganyaan-crew-module-test/article123.ece isro gaganyaan\n"
             "https://arstechnica.com/ai/2026/12/on-device-models/ on-device AI\nhttps://example.org/a\nhttps://example.org/b\nhttps://example.org/c",
    "two": "Hampi trip\nBook the Kamalapur stay and check the train times from Secunderabad",
    "telugu": "Telugu poem draft: వెన్నెల రాత్రి చెరువు గట్టున కూర్చుని చూసిన ఆకాశం",
}
ids = {k: cl.post("/api/notes", json={"body": v}).get_json()["id"] for k, v in NOTES.items()}
# A long tag (it ran past the card's edge on the phone, 20 Dec).
import sqlite3 as _sq
_c = _sq.connect(os.environ["QS_DB"]); _c.execute("INSERT INTO tags (note_id, tag) VALUES (?, ?)", (ids["two"], "telanganastatearchives"))
_c.commit(); _c.close()
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start()
time.sleep(1.2)
B = f"http://127.0.0.1:{PORT}"
SHOTS = os.environ.get("SHOTS")

print("\n▸ Fonts come with the app")
html = cl.get("/").get_data(as_text=True)
check("the page asks nothing of Google's font servers", "googleapis" not in html and "gstatic" not in html)
css = cl.get("/css/fonts.css").get_data(as_text=True)
files = re.findall(r"url\((/fonts/[^)]+)\)", css)
check(f"every font the stylesheet names is served ({len(files)} files)",
      len(files) >= 6 and all(cl.get(f).status_code == 200 for f in files))
fams = set(re.findall(r"font-family: '([^']+)'", css))
base = open(os.path.join(here, "static", "css", "base.css")).read()
check("…under the family names the app's styles use", {"Lora", "JetBrains Mono", "Noto Sans Telugu", "Noto Serif Telugu"} <= fams and "Plus Jakarta Sans" not in fams
      and all(f"'{f}'" in base + open(os.path.join(here, "static", "css", "schemes.css")).read() for f in fams), str(fams))
check("Telugu is covered by its own files", "U+0C00" in css or "U+0C" in css)

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for theme in ("light", "dark"):
        pg = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, color_scheme=theme)
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        external = []
        pg.on("request", lambda r: (not r.url.startswith(B)) and external.append(r.url))
        pg.goto(B + "/"); pg.wait_for_timeout(2500)
        pg.evaluate("switchView('vNotes')"); pg.wait_for_timeout(700)
        if SHOTS: pg.screenshot(path=os.path.join(SHOTS, f"cards-{theme}.png"))
        if theme == "dark":
            pg.close(); continue
        print("\n▸ Cards")
        card = lambda k: pg.locator(f'article.card[data-id="{ids[k]}"]')
        for nt in ("colorful", "cartoon", "material"):
            pg.evaluate(f"localStorage.setItem('hg_note_theme','{nt}'); _applyNtAttr()"); pg.wait_for_timeout(200)
            fit = pg.evaluate(f"""(() => {{ const c = document.querySelector('article.card[data-id="{ids["two"]}"]');
                const t = c && c.querySelector('.c-tag'); if (!t) return 'no tag';
                const a = c.getBoundingClientRect(), b = t.getBoundingClientRect();
                return b.right <= a.right - 8 && b.left >= a.left ? 'ok' : `tag ${{b.left|0}}..${{b.right|0}} card ${{a.left|0}}..${{a.right|0}}`; }})()""")
            check(f"{nt}: a long tag stays inside its card", fit == "ok", fit)
        pg.evaluate("localStorage.removeItem('hg_note_theme'); _applyNtAttr()"); pg.wait_for_timeout(200)
        t = card("long").locator(".c-title").inner_text()
        check(f"a long first line is cut at a word, with an ellipsis: {t!r}", t.endswith("…") and t[:-1].split()[-1] in NOTES["long"].split() and len(t) <= 61, t)
        body = card("long").locator(".c-body").count()
        check("…and nothing of that line leaks into the preview below it", body == 0 or not card("long").locator(".c-body").inner_text().strip(),
              card("long").locator(".c-body").inner_text() if body else "")
        rows = card("list").locator(".c-cl")
        txt = card("list").inner_text()
        check("a note written as a checklist shows rows to tick, not '- [ ]' markers", rows.count() == 3 and "[ ]" not in txt and "[x]" not in txt, txt[:120])
        check("…the ticked one struck through, the rest summarised", card("list").locator(".c-cl.done").count() == 1 and "+2 more" in txt, txt[-60:])
        check("…and a tick count in the footer", "1/5" in card("list").locator(".c-foot").inner_text())
        chips = card("links").locator(".c-link")
        ltxt = card("links").inner_text()
        check("links show as site chips, three at most", chips.count() == 3 and "https://" not in ltxt, ltxt[:160])
        check("…naming the site and the words beside the link", "thehindu.com" in chips.nth(0).inner_text() and "isro gaganyaan" in chips.nth(0).inner_text(),
              chips.nth(0).inner_text())
        check("…and counting the rest", "+2 more links" in ltxt, ltxt[-40:])
        two = card("two").locator(".c-body").inner_text()
        check("a title from line one, then line two as the preview", card("two").locator(".c-title").inner_text() == "Hampi trip" and two.startswith("Book the Kamalapur"), two)
        check("Telugu titles keep whole words", card("telugu").locator(".c-title").inner_text().endswith("…") is False
              or card("telugu").locator(".c-title").inner_text()[:-1].split()[-1] in NOTES["telugu"].split())

        print("\n▸ One agent signal")
        hs = pg.locator(".hs-agent")
        msgs = [hs.nth(i).inner_text() for i in range(hs.count())]
        check("with the agent off, no red banner repeats the header's 'Agent off'",
              not any("Agent offline" in m for m in msgs) and pg.locator(".hs-agent.offline").count() == 0, str(msgs))
        check("…just a quiet line that notes are waiting", any("saved, processed when the agent is back" in m for m in msgs), str(msgs))

        print("\n▸ The note view")
        card("two").click(); pg.wait_for_timeout(900)
        acts = pg.locator(".actbar-ic").inner_text()
        check("its actions use line icons, no emoji", pg.locator(".actbar-ic svg.ic").count() == 4
              and not re.search(r"[\U0001F300-\U0001FAFF\u270F\u2728]", acts), acts)
        det = pg.locator("#detExpand").inner_text().lower() if pg.locator("#detExpand").count() else "details"
        check("'Details' is said once in its row", det.count("details") == 1, det)
        nid = pg.locator("#dBody .tags .nid")
        cur_id = pg.evaluate("S.cur && S.cur.id")
        check("the note id is shown beside the tags, near the top (under the dates it went unseen)",
              nid.count() == 1 and cur_id and cur_id in nid.inner_text(), nid.inner_text() if nid.count() else "none")
        pg.context.grant_permissions(["clipboard-read", "clipboard-write"])
        nid.click(); pg.wait_for_timeout(250)
        copied = pg.evaluate("navigator.clipboard.readText().catch(()=>'')")
        check("tapping it copies the id, and the note stays in reading view",
              copied == cur_id and pg.locator("#dBody .tags .nid").count() == 1, f"{copied!r} vs {cur_id!r}")
        if SHOTS: pg.screenshot(path=os.path.join(SHOTS, "detail-light.png"))
        check("nothing was fetched from another site", not external, str(external[:3]))
        pg.close()
    b.close()

print(f"\n{P} passed, {F} failed"); sys.exit(1 if F else 0)
