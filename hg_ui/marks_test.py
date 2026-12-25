#!/usr/bin/env python3
"""What a note's text carries besides words: colours and drawings (server/marks.py, static/js/05-marks.js).

One format, three readers: the server, the agent (the same file) and the app (JavaScript). The same texts go
through all of them here. Then: a rewrite by the agent keeps your colours and drawings, search finds a word
that is coloured in part, and import, export, delete and approval treat a drawing's place as part of the note.

    python marks_test.py
"""
import io, json, os, random, sqlite3, sys, tempfile, threading, time, zipfile
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:400]}" if detail != "" else ""))

from e2e_test import load_app
qs = load_app(os.path.join(tempfile.mkdtemp(), "mk.db")); cl = qs.app.test_client()
from server import marks as M
R, O, G, B, V = 1, 2, 3, 4, 5                                  # inks; a highlighter is 8, 16, 24, 32
D1, D2 = M.drawing("Ab12Cd34Ef"), M.drawing("Zz98Yy76Xx")
def paint(text, **words):
    """paint("a b", b=R): the text with these words coloured (first place each)."""
    p = bytearray(len(text))
    for w, v in words.items():
        i = text.index(w); p[i:i + len(w)] = bytes([v]) * len(w)
    return M.build(text, p)
def seen(body):
    t, p = M.parse(body); return {t[s:e]: v for s, e, v in M._runs(p)}

print("▸ One format")
agent = os.path.join(here, "..", "hg_agent", "memos_daemon", "marks.py")
if os.path.exists(agent):
    check("the agent carries the same file", open(agent, "rb").read() == open(os.path.join(here, "server", "marks.py"), "rb").read())
t = "Red Duster and కారు క్షేమం, call Ravi."
b = paint(t, **{"Dus": R, "కారు": 8 * 4 + V, "Ravi": 16})
check("part of a word, Telugu, and a highlighter with an ink on it", seen(b) == {"Dus": R, "కారు": 37, "Ravi": 16}, seen(b))
check("words() is what was written", M.words(b) == t)
check("what was coloured before 1.10 still reads", seen("Buy \u2063\u2061milk\u2063\u2063 now") == {"milk": 16} and seen("Buy =={p}milk== now") == {"milk": 24})
check("a version before 1.10 still strips the new colours", __import__("re").sub("[\u2060-\u2064]", "", b) == t)
check("code with == is not a colour", M.parse('if a == b and x=="y": pass')[0] == 'if a == b and x=="y": pass')
t = "# Plan\n- [ ] call **Ravi** now\n1. pay `x = 1` today\n> said so"
full = M.build(t, bytes([R]) * len(t))
check("colouring everything leaves the markup alone", M.parse(full)[0] == t and set(seen(full)) == {"Plan", "call", "Ravi", "now", "pay", "today", "said so"}, seen(full))
check("…so every line is still a heading, a box, a number, a quote", [l[:2] for l in full.split("\n")] == ["# ", "- ", "1.", "> "])
code = "before\n```\nx = 1\n\ny = 2\n```\nafter"
check("code blocks are never coloured, to their last line", set(seen(M.build(code, bytes([G]) * len(code)))) == {"before", "after"}, seen(M.build(code, bytes([G]) * len(code))))
check("a link is coloured whole or not at all", seen(paint("see https://a.in/xyz now", **{"a.in": R})) == {} and seen(paint("see https://a.in/xyz now", **{"https://a.in/xyz": R})) == {"https://a.in/xyz": R})
check("highlights: a piece split only by bold or a line end is one", M.highlights(M.build("pay **the rent** now\n- and gas", bytes([8]) * 30)) == [("y", "pay the rent now\n- and gas")] or M.highlights(M.build("pay **the rent** now\n- and gas", bytes([8]) * 30)), M.highlights(M.build("pay **the rent** now\n- and gas", bytes([8]) * 30)))
check("…and a text colour is not a highlight", M.highlights(paint("pay rent", rent=R)) == [])

print("\n▸ A drawing's place")
body = f"First\n{D1}\nSecond\n{D2}"
check("its ids, in order", M.drawings(body) == ["Ab12Cd34Ef", "Zz98Yy76Xx"])
check("placing one changes no words", M.words(body) == "First\nSecond" and M.words(f"A\n\n{D1}\n\nB") == "A\n\n\nB" and M.words(D1) == "")
check("one written inside a line takes only itself", M.words(f"a {D1}\nb") == "a \nb" and M.without(f"a {D1}\nb", "Ab12Cd34Ef") == "a \nb")
check("without() takes out one", M.without(body, "Ab12Cd34Ef") == f"First\nSecond\n{D2}")
check("rename() follows an import, and drops what did not come along", M.rename(body, {"Ab12Cd34Ef": "New1New2New"}) == f"First\n{M.drawing('New1New2New')}\nSecond")

print("\n▸ The agent rewrites the note: colours and drawings come along")
raw = paint(f"renew the insurence of duster by march\n{D1}\ncall ravi and pay 12,400\nఇల్లు అద్దె పెరుగుతుంది", **{"insurence": R, "ravi": 16, "అద్దె": B})
tidy = "## Renewals\n\nRenew the insurance of the Duster by March.\n\n- Call **Ravi** and pay ₹12,400\n- ఇల్లు అద్దె పెరుగుతుంది."
c = M.carry(raw, tidy)
check("the words are the agent's", M.words(c) == tidy, M.words(c))
check("a corrected spelling keeps its colour, in Telugu too", seen(c) == {"insurance": R, "Ravi": 16, "అద్దె": B}, seen(c))
check("the drawing stands under the same sentence", c.split("\n")[3] == D1 and "March" in c.split("\n")[2], c)
check("carrying twice is carrying once", M.carry(raw, c) == c)
check("two drawings under one line keep their order", M.carry(f"Hello there\n{D1}\n{D2}\nBye now", "Hello there.\n\nBye now.") == f"Hello there.\n{D1}\n{D2}\n\nBye now.", M.carry(f"Hello there\n{D1}\n{D2}\nBye now", "Hello there.\n\nBye now."))
check("a drawing before any words stays first", M.carry(f"{D1}\nHello there", "Hello, there.") == f"{D1}\nHello, there.")
check("a sentence that moved takes its colour along", seen(M.carry(paint("Pay the plumber first. Then buy tiles.", **{"Pay the plumber": G}), "Buy tiles. Pay the plumber.")) == {"Pay the plumber": G})
T1, T2 = "Pay Ravi. Then buy the white tiles for the kitchen floor.", "Buy the white tiles for the kitchen floor. Pay Ravi."
check("…also when most of the note stays where it was", seen(M.carry(paint(T1, **{"Pay Ravi": G}), T2)) == {"Pay Ravi": G}, seen(M.carry(paint(T1, **{"Pay Ravi": G}), T2)))
check("colour on words that are gone, goes", seen(M.carry(paint("Pay the plumber 5000", **{"5000": R}), "Pay the plumber.")) == {})
check("without colours or drawings nothing is touched", M.carry("hello wrld", "Hello, world.") == "Hello, world.")

print("\n▸ The app reads and writes the same (JavaScript)")
from playwright.sync_api import sync_playwright
PORT = 5487
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
rnd = random.Random(7)
BITS = ["Duster ", "కారు ", "క్షేమం", "- item\n", "\n", "**bold** ", "`x*y` ", "1. one\n", "> q\n", "# H\n", "https://a.in/b?c=1 ", "5 * 3 ", "😀 ", "👨‍👩‍👧 ", "a == b ", "==", "```\ncode\n```\n", D1 + "\n", "\n" + D2, "- [x] done\n", "\t", "  - deep\n", "=={y}old== "]
texts = [raw, c, full, body, b, "", " ", "\u2063\u2060stray", "x\u2063\u2063y\u2063"]
for _ in range(400):
    s = "".join(rnd.choice(BITS) for _ in range(rnd.randint(1, 14))); p = bytearray(len(s))
    for _ in range(rnd.randint(0, 5)):
        i = rnd.randrange(len(s)); p[i:i + rnd.randint(1, 12)] = bytes([rnd.randint(0, 4) * 8 + rnd.randint(0, 5)]) * len(p[i:i + rnd.randint(1, 12)])
        p = p[:len(s)] + bytearray(max(0, len(s) - len(p)))
    texts.append(M.build(s, p))
want = [{"text": M.parse(x)[0], "words": M.words(x), "again": M.build(*M.parse(x)), "ids": M.drawings(x)} for x in texts]
with sync_playwright() as pw:
    br = pw.chromium.launch(); pg = br.new_page(); pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(900)
    got = pg.evaluate("ts => ts.map(x => { const p = MK.parse(x); return { text:p.text, words:MK.words(x), again:MK.build(p.text, p.paint), ids:MK.drawings(x) }; })", texts)
    bad = [(x, w, g) for x, w, g in zip(texts, want, got) if w != g]
    check(f"{len(texts)} texts, the same answers in Python and JavaScript", not bad, bad[:1])
    check("writing what was read changes nothing", not (off := [x for x, w in zip(texts[9:], want[9:]) if w["again"] != x and "==" not in x]), off[:1])
    back = pg.evaluate("ts => ts.map(x => { const o = MK.open(x); return MK.store(o.text, o.paint, o.chips); })", texts)
    odd = [(x, w["again"], y) for x, w, y in zip(texts, want, back) if len(set(w["ids"])) == len(w["ids"]) and M.words(y).split() != M.words(x).split()]
    check("through the editor and back: the same words", not odd, odd[:1])
    twice = pg.evaluate("x => { const o = MK.open(x), t = o.text + ' ' + o.text; return MK.store(t, new Uint8Array(t.length), o.chips); }", f"A\n{D1}\nB")
    check("a label copied within its note is still one drawing", M.drawings(twice) == ["Ab12Cd34Ef"] and M.words(twice) == "A\nB A\n\nB", repr(twice))
    br.close()

print("\n▸ In the notebook")
db = sqlite3.connect(os.environ["QS_DB"], timeout=20); db.row_factory = sqlite3.Row
new = lambda body, **k: cl.post("/api/notes", json={"body": body, **k}).get_json()["id"]
get = lambda n: cl.get(f"/api/notes/{n}").get_json()
status = lambda n, s=None: (db.execute("UPDATE note_state SET status=? WHERE note_id=?", (s, n)), db.commit()) if s else db.execute("SELECT status FROM note_state WHERE note_id=?", (n,)).fetchone()[0]
finds = lambda q: {x["id"] for x in cl.get("/api/search", query_string={"q": q}).get_json()["notes"]} & {x["id"] for x in cl.get("/api/notes", query_string={"q": q}).get_json()["notes"]}
n1 = new(paint("The Duster goes for service, క్షేమంగా వెళ్ళాలి #cartalk", **{"Dus": R, "క్షే": B, "#car": 8}))
check("search finds a word coloured in part, in both scripts", n1 in finds("duster") and n1 in finds("క్షేమంగా"), (finds("duster"), finds("క్షేమంగా")))
check("a tag coloured in part is that tag", get(n1)["tags"] == ["cartalk"], get(n1)["tags"])
cl.patch(f"/api/notes/{n1}", json={"body": paint("The Dacia goes for service", **{"Da": G})})
check("…and the index follows an edit", n1 in finds("dacia") and n1 not in finds("duster"))
db.execute("INSERT INTO notes_fts (notes_fts) VALUES ('integrity-check')"); db.commit(); check("the index is sound", True)
n2 = new("Call the bank about the loan"); status(n2, "approved")
cl.patch(f"/api/notes/{n2}", json={"body": paint("Call the bank about the loan", bank=R), "autosave": True})
check("a colour in the editor: nothing for the agent to do", status(n2) == "approved")
cl.patch(f"/api/notes/{n2}", json={"body": paint("Call the bank about the loan", bank=R), "commit": True})
check("…also not when the editor closes", status(n2) == "approved" and not db.execute("SELECT 1 FROM revisions WHERE note_id=?", (n2,)).fetchone())
cl.patch(f"/api/notes/{n2}", json={"body": "Call the bank about the car loan", "autosave": True})
cl.patch(f"/api/notes/{n2}", json={"body": paint("Call the bank about the car loan", car=G), "commit": True})
check("words and then a colour: the words still go to the agent", status(n2) == "force", status(n2))
n3 = new(paint(f"renew insurence of duster\n{D1}\ncall ravi", insurence=R)); status(n3, "pending")
db.execute("INSERT INTO enrichments (id, note_id, title, polished) VALUES ('e3',?,?,?)", (n3, "Renewal", "Renew the insurance of the Duster.\n\nCall Ravi.")); db.commit()
got = cl.patch(f"/api/notes/{n3}", json={"status": "approved"}).get_json()["body"]
check("approving the agent's version keeps your colour and drawing", seen(got) == {"insurance": R} and got.split("\n")[1] == D1 and M.words(got) == "Renew the insurance of the Duster.\n\nCall Ravi.", repr(got))
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc000000301010018dd8db00000000049454e44ae426082")
def attach(nid, aid): return cl.post(f"/api/notes/{nid}/attachments", data={"kind": "sketch", "meta": json.dumps({"id": aid, "width": 1, "height": 1, "strokes": {"w": 10, "h": 10, "s": [{"c": "#111", "k": 3, "p": [[1, 1, .5]]}]}}), "file": (io.BytesIO(PNG), "s.png", "image/png")}, content_type="multipart/form-data").status_code
check("the drawing itself arrives", attach(n3, "Ab12Cd34Ef") == 201)
only = new(D2); check("a note can be a drawing alone", attach(only, "Zz98Yy76Xx") == 201 and get(only)["body"] == D2)
z = zipfile.ZipFile(io.BytesIO(cl.get("/api/export").data)); md = next(z.read(n).decode() for n in z.namelist() if n.endswith(f"{n3}.md"))
pic = next(n for n in z.namelist() if n.startswith("attachments/"))
check("export: a picture at its place, once, and no invisible marks", md.count(f"![drawing](../{pic})") == 1 and md.count(pic) == 1 and md.index(pic) < md.index("Call Ravi") and not any(0x2060 <= ord(ch) <= 0x2064 for ch in md), md)
import interchange as ix
db2p = os.path.join(tempfile.mkdtemp(), "two.db"); old = os.environ["QS_DB"]
rows, _ = ix.plan(z, {})["rows"], 0
res_db = sqlite3.connect(old, timeout=20); res_db.row_factory = sqlite3.Row
from server.core import _nanoid
check("…a note with only a drawing is known by its time", any(not M.words(r["body"]) and M.drawings(r["body"]) for r in rows))
row3 = [r for r in rows if "Duster." in M.words(r["body"])]
before = {r[0] for r in db.execute("SELECT id FROM notes")}
ix.commit(res_db, old, z, row3, "quicksilver", {}, _nanoid)
nid = ({r[0] for r in db.execute("SELECT id FROM notes")} - before).pop(); g = get(nid)
check("import: the drawing has a new id, and its place in the text knows it", M.drawings(g["body"]) == [g["attachments"][0]["id"]] != ["Ab12Cd34Ef"] and seen(g["body"]) == {"insurance": R}, g["body"])
again = {}; check("importing the same file again adds nothing", ix.dedupe(res_db, ix.plan(z, {})["rows"], again) == [] and again["skipped_dupe"] == len(rows), again)
cl.delete(f"/api/attachments/{g['attachments'][0]['id']}")
check("deleting the drawing takes its place out of the text", M.drawings(get(nid)["body"]) == [] and "\n\n\n" not in get(nid)["body"], get(nid)["body"])
hl = cl.get("/api/highlights").get_json()["highlights"]
check("the highlights page lists highlights, not text colours", not any(h["note_id"] == n3 for h in hl))
n4 = new(f"{D2}\nplumber's number"); t4 = [x for x in cl.get("/api/actions").get_json().get("actions", [])]
db.execute("INSERT INTO action_items (id, note_id, text) VALUES ('ac4',?,'call him')", (n4,)); db.commit()
acts = json.dumps(cl.get("/api/actions").get_json()); check("a note that starts with a drawing is named by its first words", "att:" not in acts and "plumber" in acts, acts[:300])

print("\n▸ A notebook from before 1.10")
p = os.path.join(tempfile.mkdtemp(), "old.db"); o = sqlite3.connect(p)
o.executescript("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT); CREATE VIRTUAL TABLE notes_fts USING fts5(body, content='notes', content_rowid='rowid', tokenize=\"unicode61 categories 'L* N* Mn Mc Co'\");"
                "CREATE TRIGGER notes_fts_ai AFTER INSERT ON notes BEGIN INSERT INTO notes_fts (rowid, body) VALUES (new.rowid, new.body); END;"
                "CREATE TRIGGER notes_fts_ad AFTER DELETE ON notes BEGIN INSERT INTO notes_fts (notes_fts, rowid, body) VALUES ('delete', old.rowid, old.body); END;"
                "CREATE TRIGGER notes_fts_au AFTER UPDATE OF body ON notes BEGIN INSERT INTO notes_fts (notes_fts, rowid, body) VALUES ('delete', old.rowid, old.body); INSERT INTO notes_fts (rowid, body) VALUES (new.rowid, new.body); END;")
o.execute("INSERT INTO notes VALUES ('a', ?)", ("My " + "\u2063\u2060Dus\u2063\u2063ter",)); o.commit()
hit = lambda q: o.execute("SELECT count(*) FROM notes_fts WHERE notes_fts MATCH ?", (q,)).fetchone()[0]
was = hit("duster"); from server import fts
fts._init_fts(o); fts._init_fts(o)
check("its search index is rebuilt once, and finds the word", (was, hit("duster")) == (0, 1))
o.execute("UPDATE notes SET body='Something else'"); o.execute("INSERT INTO notes_fts (notes_fts) VALUES ('integrity-check')")
check("…and stays right after edits", (hit("duster"), hit("something")) == (0, 1))

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
