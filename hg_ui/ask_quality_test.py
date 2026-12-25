#!/usr/bin/env python3
"""Ask quality on real-world questions: typos, shorthand, "find my notes"
phrasing, decisions that changed, and questions the notes can't answer.

23 Dec: "How to catagory for wp" (meaning: my WordPress category notes) found
one note, ranked an SMS-organizer note "100%", and answered a how-to instead of
showing the notes. This scores Ask on that kind of question, on a corpus that
looks like a real notebook, in keyword mode (no embedder in tests): the floor
the phone falls back to, and where typos hurt most.

Scores printed: hit@3 (an expected note in the top three), and junk (an
unrelated note shown as a match). Run with BASELINE=1 to only print scores.

    python ask_quality_test.py
"""
import json, os, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {detail}" if detail else ""))

from e2e_test import load_app
db_path = os.path.join(tempfile.mkdtemp(), "q.db")
qs = load_app(db_path); cl = qs.app.test_client()
import sqlite3
c = sqlite3.connect(db_path)

CORPUS = {
  "wp_id":      ("fn.php excl cat frm home pg. hover on the cat edit link, url at the bottom shows the cat ID",
                 ["adabala.com"], "2024-03-06"),
  "wp_query":   ("WordPress: list posts of one category sorted by date with WP_Query, 'cat' => 12, 'orderby' => 'date'. "
                 "Use get_categories() to loop all categories.", ["wordpress"], "2025-02-10"),
  "wp_update":  ("Bulk move posts to a new category in WordPress: wp_set_post_categories($id, [5]) inside a loop.",
                 ["adabala.com"], "2025-06-01"),
  "sms_arch":   ("AI-Powered SMS Organizer Architecture. Sandeshika reads SMS, classifies bank, OTP and promo messages, "
                 "and sends them to the on-device model.", ["sandeshika"], "2025-09-01"),
  "about":      ("About Page **About Adabala** ![Adabala Logo] Infrastructure leader, photographer and writer.", ["adabala.com"], "2024-11-02"),
  "nagaram":    ("Nagaram HC: Tasks to be done\n- [ ] Plumber\n- [x] Electrician\n- [ ] Paint the gate", ["home"], "2026-10-12"),
  "simile":     ("Simile: A simile is a direct comparison between two things using like or as.", ["english"], "2023-08-20"),
  "k8s":        ("k8s: roll a deployment with kubectl rollout, check logs with kubectl logs -f.",
                 ["work"], "2025-04-04"),
  "passport":   ("Passport renewal: book slot on Passport Seva, carry old passport, Aadhaar and address proof.",
                 ["personal"], "2026-01-15"),
  "wifi":       ("Home WiFi password is in the router sticker; guest network password changed in June.", ["home"], "2026-06-10"),
  "car_old":    ("Car: decided to keep the Duster for two more years, service due in March.", ["car"], "2025-12-01"),
  "car_new":    ("Car: changed my mind, selling the Duster in January and looking at an EV.", ["car"], "2026-11-20"),
  "fedora":     ("Fedora in proot on the phone: proot-distro login fedora --user adabalap, then run qs-deploy.",
                 ["fedora"], "2026-11-22"),
  "meeting":    ("Mtg w Ravi tmrw 10am re GCC hiring plan.", ["work"], "2026-12-22"),
  "recipe":     ("Pesarattu: soak green gram overnight, grind with ginger and green chilli.", ["food"], "2025-01-05"),
  "telugu":     ("పాదరసం యాప్ కోసం తెలుగు నోట్స్: ఉదయం ధ్యానం, సాయంత్రం నడక.", ["telugu"], "2026-02-02"),
}
ID = {}
for k, (body, tags, day) in CORPUS.items():
    nid = cl.post("/api/notes", json={"body": body}).get_json()["id"]
    c.execute("UPDATE notes SET created_at=? WHERE id=?", (day + "T10:00:00.000Z", nid))
    for t in tags: c.execute("INSERT INTO tags (note_id, tag) VALUES (?,?)", (nid, t))
    c.commit(); ID[k] = nid
KEY = {v: k for k, v in ID.items()}

# What the agent writes for these notes in the background (hg_agent about.py):
# its title and summary, other words for the topic, the shorthand each note uses.
AGENT = {
  "wp_id":     ("Exclude a WordPress category from the home page", ["WordPress", "category ID", "home page"],
                {"cat": "category", "pg": "page", "excl": "exclude", "fn": "function"}),
  "wp_update": ("Bulk move WordPress posts to a category", ["blog posts"], {"wp": "WordPress"}),
  "k8s":       ("Rolling a Kubernetes deployment", ["Kubernetes", "container logs"], {"k8s": "Kubernetes"}),
  "meeting":   ("Meeting with Ravi about GCC hiring", ["meeting", "recruitment"], {"mtg": "meeting", "tmrw": "tomorrow"}),
}
def agent_words():
    for k, (title, aka, exp) in AGENT.items():
        text = "\n".join([title, " · ".join(aka)] + [f"{a} {b}" for a, b in exp.items()])
        c.execute("INSERT INTO note_aka (note_id, aka, expansions, text, src_hash) VALUES (?,?,?,?,'a1:x') "
                  "ON CONFLICT(note_id) DO UPDATE SET aka=excluded.aka, expansions=excluded.expansions, text=excluded.text",
                  (ID[k], json.dumps(aka), json.dumps(exp), text))
    c.commit()

print("▸ Before the agent has written search words")
r0 = cl.post("/api/ask", json={"question": "wp functions", "mode": "notes"}).get_json()
check("no shorthand is expanded that the person's notes haven't taught (no built-in list)",
      not r0.get("searched_for") or "wordpress" not in r0["searched_for"], r0.get("searched_for"))
r0 = cl.post("/api/ask", json={"question": "wordpress category", "mode": "notes"}).get_json()
check("a note written in shorthand can't be found by its topic yet",
      ID["wp_id"] not in [e["id"] for e in r0.get("retrieved", [])])
agent_words()

# question, notes that should be in the top 3, notes that must not be shown as matches
CASES = [
  ("How to catagory for wp",                 {"wp_id", "wp_query", "wp_update"}, {"sms_arch", "simile", "nagaram"}),
  ("notes on wordpress categories",          {"wp_id", "wp_query", "wp_update"}, {"sms_arch", "simile"}),
  ("wp functions",                           {"wp_id"},                          {"sms_arch", "simile"}),
  ("k8s rollout",                            {"k8s"},                            {"sms_arch"}),
  ("kubernetes logs",                        {"k8s"},                            {"sms_arch"}),
  ("wordpress category",                     {"wp_id"},                          {"sms_arch", "about"}),
  ("what's pending at nagaram",              {"nagaram"},                        {"sms_arch", "simile"}),
  ("wordpress categries",                    {"wp_id", "wp_query"},              {"sms_arch", "about"}),
  ("pasport renewal documents",              {"passport"},                       {"wifi"}),
  ("wifi pasword",                           {"wifi"},                           {"passport"}),
  ("mtg with ravi",                           {"meeting"},                        {"sms_arch"}),
  ("meeting with ravi tomorrow",             {"meeting"},                        {"sms_arch"}),
  ("fedora proot",                           {"fedora"},                         {"sms_arch"}),
  ("what did I decide about the car",        {"car_new"},                        {"sms_arch"}),
  ("quantum chromodynamics lecture",         set(),                              set(CORPUS)),
]

import math, hashlib, struct, re
from unittest.mock import patch
DIM = 256
def emb(text):
    """A stand-in for a real embedder: word pieces (character trigrams), so a typo
    lands near its word and unrelated notes still score a little, as real ones do."""
    v = [0.0] * DIM
    for w in re.findall(r"[^\W_]+", (text or "").lower()):
        p = f"#{w}#"
        for k in range(len(p) - 2):
            v[int(hashlib.md5(p[k:k+3].encode()).hexdigest()[:8], 16) % DIM] += 1
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]
for k, nid in ID.items():
    c.execute("INSERT INTO note_chunks (id,note_id,idx,text,embedding,model,body_hash) VALUES (?,?,?,?,?,?,?)",
              (f"{nid}:0", nid, 0, CORPUS[k][0], struct.pack(f"<{DIM}f", *emb(CORPUS[k][0])), "tri", "h"))
    if k in AGENT:                         # the agent's whole-note passage, as hg_agent indexes it
        whole = AGENT[k][0] + "\n" + " ".join(AGENT[k][1] + list(AGENT[k][2].values()))
        c.execute("INSERT INTO note_chunks (id,note_id,idx,text,embedding,model,body_hash) VALUES (?,?,?,?,?,?,?)",
                  (f"{nid}:about", nid, -1, whole, struct.pack(f"<{DIM}f", *emb(whole)), "tri", "h"))
c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('embed_active',?)",
          (json.dumps({"model": "tri", "dim": DIM, "profile": {"floor_search": 0.1, "floor_ask": 0.1}}),))
c.commit()
fake_qi = lambda t: {"embedding": emb(t), "model": "tri", "dim": DIM}

def ask(q, **kw):
    return cl.post("/api/ask", json={"question": q, "mode": "notes", **kw}).get_json()

def score(label):
    hits = junk = 0
    print(f"\n▸ Scores, {label}")
    for q, want, bad in CASES:
        r = ask(q)
        got = [KEY.get(e["id"], e["id"]) for e in r.get("retrieved", [])]
        shown = [KEY.get(e["id"], e["id"]) for e in (r.get("notes") if "notes" in r else r.get("retrieved") or [])
                 if e.get("level", "related") in ("strong", "related")]
        top3 = got[:3]
        ok = (not want and not shown) or bool(want & set(top3))
        j = sorted(set(shown) & bad)
        hits += ok; junk += bool(j)
        sf = r.get("searched_for")
        print(f"  {'✓' if ok else '✗'} {q:34} top3={top3}" + (f"  junk={j}" if j else "")
              + (f"  also searched: {sf}" if sf else "") + (f"  [{r.get('intent')}]" if r.get("intent") else ""))
    print(f"  hit@3 {hits}/{len(CASES)}   junk shown {junk}/{len(CASES)}")
    return hits, junk
import re
with patch.object(qs.search, "_embed_query_info", return_value=None):
    kh, kj = score("keyword only (no embedder)")
with patch.object(qs.search, "_embed_query_info", side_effect=fake_qi):
    vh, vj = score("hybrid (words + meaning)")
if os.environ.get("BASELINE"):
    sys.exit(0)

print("\n▸ Targets")
for lab, h, j in (("keyword", kh, kj), ("hybrid", vh, vj)):
    check(f"{lab}: every hard question finds an expected note in its top three", h == len(CASES), f"{h}/{len(CASES)}")
    check(f"{lab}: no unrelated note is shown as a match", j == 0, f"{j} question(s) with junk")
_p = patch.object(qs.search, "_embed_query_info", side_effect=fake_qi); _p.start()
r = ask("How to catagory for wp")
check("the repaired question is shown ('Searched for …')", "category" in (r.get("searched_for") or "") and "wordpress" in (r.get("searched_for") or ""),
      repr(r.get("searched_for")))
row = c.execute("SELECT question FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()
check("…and the person's own words are kept", row[0] == "How to catagory for wp", row[0])
check("…and it is still answered (a how-to is a question, not a find)", r.get("intent") == "ask" and r.get("status") == "pending")
check("…with the notes on it shown at once, each with an honest label",
      r.get("notes") and all(n.get("level") in ("strong", "related") for n in r["notes"])
      and KEY.get(r["notes"][0]["id"]) in ("wp_id", "wp_query", "wp_update"), str([(KEY.get(n["id"]), n.get("level")) for n in r.get("notes", [])]))
r2 = ask("How to catagory for wp", exact=True)
check("'Search only what I typed' turns the repair off", not r2.get("searched_for"))
r = ask("wordpress category", intent="ask")
ctx = json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0])
ex = next((e for e in ctx if e["id"] == ID["wp_id"]), {})
check("a note found by the agent's words is quoted in its own words, not the agent's", ex.get("text", "").startswith("fn.php"),
      ex.get("text", "")[:80])
r = ask("wp functions")
check("shorthand only expands to words the notes use", "wordpress" in (r.get("searched_for") or ""))
r = ask("wifi pasword")
check("a bare-words question is a find", r.get("intent") == "find" and r.get("status") == "done")
r = ask("wifi pasword", intent="ask")
check("'Ask about these' answers the same words", r.get("intent") == "ask" and r.get("status") == "pending")
r = ask("what's pending at nagaram")
n0 = (r.get("notes") or [{}])[0]
check("pending: the matched note's open items come along", r.get("intent") == "pending" and "Plumber" in (n0.get("open") or []), str(n0)[:200])
r = ask("show my notes on wordpress")
check("'show my notes on …' is a find: notes now, no model call", r.get("intent") == "find" and r.get("status") == "done"
      and {KEY.get(n["id"]) for n in r.get("notes", [])} >= {"wp_query"}, json.dumps({k: r.get(k) for k in ("intent", "status")}))
r = ask("what did I decide about the car")
ctx = json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0])
check("notes reach the model with their dates (so the newest decision wins)", all(e.get("date") for e in ctx), str([e.get("date") for e in ctx]))
check("…newest first among equally relevant notes", [KEY.get(e["id"]) for e in ctx][:2] == ["car_new", "car_old"], str([KEY.get(e["id"]) for e in ctx]))
r = ask("quantum chromodynamics lecture")
check("nothing related: an honest 'nothing in your notes', no model call", r.get("status") == "done" and not r.get("notes"), str(r)[:160])

# ── small words in context (25 Dec review) ──────────────────────────────────
# "open", "left", "latest", "final" were read the same wherever they stood: "what is open?" was
# not a question about tasks, and "final exam notes" was a question about a decision.
print("\n▸ What kind of question it is")
import server.askq as aq
_q = sqlite3.connect(db_path); _q.row_factory = sqlite3.Row
KIND = {
  "pending": ["what is still open on fedora", "what is open?", "open tasks", "what's left to do for the passport", "pending items",
              "anything left on the car", "what do I need to do this week", "నగరం పెండింగ్ ఏమిటి"],
  "decide":  ["what did I decide about the car", "what is the latest on the car", "what is my current plan for fedora", "which one did I choose?"],
  "find":    ["open my fedora note", "open fedora proot", "left shoulder exercises", "final exam notes", "current affairs",
              "latest notes on fedora", "show me the latest note on fedora", "show my latest notes", "open source licence"],
  "ask":     ["how to do a dnf upgrade", "how to do the passport form", "is open source software safe to use at work?"],
}
for kind, qlist in KIND.items():
    got = {q_: aq.parse(_q, q_)["intent"] for q_ in qlist}
    check(f"{kind}: {', '.join(qlist[:3])}…", all(v == kind for v in got.values()), str({k_: v for k_, v in got.items() if v != kind}))
check("the words that name the kind are not searched for", aq.parse(_q, "what is still open on fedora")["groups"] == [["fedora"]]
      and [g[0] for g in aq.parse(_q, "what's left to do for the passport")["groups"]] == ["passport"]
      and aq.parse(_q, "latest notes on fedora")["groups"] == [["fedora"]])

print("\n▸ Questions with no topic are answered from the facts")
def task(nid, text, done=0, dismissed=0):
    c.execute("INSERT INTO action_items (id, note_id, text, done, dismissed) VALUES (?,?,?,?,?)", (os.urandom(5).hex(), nid, text, done, dismissed)); c.commit()
c.execute("UPDATE action_items SET dismissed=1"); c.commit()           # start from nothing open
for nid in ID.values():
    c.execute("UPDATE notes SET body=REPLACE(REPLACE(body,'- [ ]','- [x]'),'☐','☑') WHERE id=?", (nid,))
c.commit()
r = ask("what's pending?")
check("nothing open: it says so", r["status"] == "done" and r["answer"] == "Nothing is open in your notes.", r)
task(ID["passport"], "Book the slot"); task(ID["passport"], "Get photos"); task(ID["passport"], "Pay the fee", done=1)
c.execute("UPDATE notes SET body=body||char(10)||'- [ ] Pay the fee'||char(10)||'- [ ] Print the form'||char(10)||'- [ ] get photos.' WHERE id=?", (ID["passport"],))
task(ID["car_new"], "Ask Spinny for a quote"); c.commit()
r = ask("what's pending?")
by = {KEY[n["id"]]: n for n in r["notes"]}
check("'what's pending?' lists the open tasks at once, without the model", r["status"] == "done" and r["intent"] == "find" and set(by) == {"passport", "car_new"}, str(r)[:300])
check("…counted exactly: a ticked task, or one in both the text and the list, isn't counted again",
      r["answer"] == "4 things are still open, in 2 notes." and by["passport"]["open"] == ["Book the slot", "Get photos", "Print the form"], (r["answer"], by["passport"].get("open")))
check("the same for 'what do I need to do this week', whenever the notes were written", ask("what do I need to do this week")["answer"] == r["answer"])
check("…but 'pending from yesterday' is about yesterday's notes", ask("what's pending from yesterday")["answer"] == "Nothing is open in your notes from yesterday.")
r2 = ask("what's pending?", intent="ask")
row = c.execute("SELECT question, context_json FROM ask_requests WHERE id=?", (r2["request_id"],)).fetchone()
check("'Ask about these' hands those notes, and what is open in them, to the model", r2["status"] == "pending" and "Still open: Ask Spinny for a quote" in row[1], row[1][:200])
first = ask("what's pending?"); H = [{"question": "what's pending?", "answer": first["answer"], "cited_note_ids": []}]
for q_ in ("Tell me more", "Summarise that", "Any dates or deadlines?", "What else is related?", "which one is urgent?"):
    f_ = ask(q_, history=H)
    check(f"…and “{q_}” after it is about those notes", f_["status"] == "pending" and f_["intent"] == "ask"
          and {KEY[n["id"]] for n in f_["notes"]} == {"passport", "car_new"}, str(f_)[:200])
f_ = ask("and at nagaram?", history=H)
check("…while a follow-up with a topic of its own is searched", KEY.get((f_["notes"] or [{}])[0].get("id")) == "nagaram", str(f_)[:200])
r = ask("show my latest notes"); dates = [n["date"] for n in r["notes"]]
check("'show my latest notes' is the newest notes, newest first", r["status"] == "done" and len(dates) == 12 and dates == sorted(dates, reverse=True), (r["answer"], dates[:4]))
c.execute("INSERT INTO notes (id, body, created_at) VALUES ('pr_old', 'Pranayama pranayama pranayama: pranayama steps', '2025-01-01T06:00:00.000Z')")
c.execute("INSERT INTO notes (id, body, created_at) VALUES ('pr_new', 'Skipped the walk today, a long day at work and guests at home, only a little pranayama', '2026-11-01T06:00:00.000Z')"); c.commit()
order = lambda q_: [n["id"] for n in ask(q_)["notes"]]
check("'latest notes on X' lists the newest first; 'notes on X' the closest", order("latest notes on pranayama") == ["pr_new", "pr_old"]
      and order("notes on pranayama") == ["pr_old", "pr_new"], (order("latest notes on pranayama"), order("notes on pranayama")))
r = ask("what did I decide about the car")
mq = c.execute("SELECT question FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0]
check("a decision question tells the model to go by the dates, and doesn't claim an order the notes may not be in", "latest date" in mq and "listed newest first" not in mq, mq)

print("\n▸ 'Last year' is last year")
from server.search import _parse_temporal
from datetime import datetime as _dt
y = _dt.now().astimezone().year
utc = lambda yy: _dt(yy, 1, 1).astimezone().astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M")
lo, hi, rest = _parse_temporal("what did I write about yoga last year")
check("the whole calendar year, not a month either side of today", lo.startswith(utc(y - 1)) and hi.startswith(utc(y)) and "yoga" in rest, (lo, hi, rest))
check("'this year' starts on 1 January here", _parse_temporal("yoga this year")[0].startswith(utc(y)))

print("\n▸ Meaning alone, with a model whose scores mean something")
M_ = (0.28, 0.22)
lv = lambda sim, kw=None, stand=None, m=M_, hit=0: aq.level(hit, 2, "vec", 1.0, sim, kw, kw is not None, stand, m)
check("a clear score counts by itself, also beside a note that shares a word", lv(0.30) == "related" and lv(0.39, kw=0.41) == "related")
check("…but not when it is far below that note", lv(0.30, kw=0.60) == "weak")
check("a faint one only when it stands out from the notebook", lv(0.24, stand=0.23) == "related" and lv(0.24, stand=0.27) == "weak" and lv(0.20, stand=0.10) == "weak")
check("words still come first", lv(0.05, kw=0.05, hit=2) == "strong" and lv(0.9) == "related")
check("the English model is judged as before", lv(0.39, kw=0.41, m=None) == "weak" and lv(0.30, stand=0.27, m=None) == "related")
import server.search as _s
def floor_used(pref, prof):
    seen = {}
    g_, a_, e_, p_ = _s._rv.gate, _s._embed_active, _s._embed_query_info, _s._get_prefs
    nid = next(iter(ID.values()))
    c.execute("INSERT OR REPLACE INTO note_chunks (id, note_id, idx, text, embedding, model, body_hash) VALUES ('t:0', ?, 0, 'x', ?, 'tm', 'h')", (nid, __import__("struct").pack("<2f", 1.0, 0.0))); c.commit()
    _s._rv.gate = lambda best, floor=None, **k: (seen.update(floor=floor), ([], 0.0, 0.0))[1]
    _s._embed_active = lambda db: {"model": "tm", "dim": 2, "profile": prof}
    _s._embed_query_info = lambda t: {"embedding": [1.0, 0.0], "model": "tm", "dim": 2}
    _s._get_prefs = lambda *a: dict(_s.DEFAULT_PREFS, **pref)
    try:
        with qs.app.app_context():
            r_ = _s._retrieve(__import__("server.core", fromlist=["get_db"]).get_db(), "zz", "zz", "ask", "", [])
    finally:
        _s._rv.gate, _s._embed_active, _s._embed_query_info, _s._get_prefs = g_, a_, e_, p_
        c.execute("DELETE FROM note_chunks WHERE id='t:0'"); c.commit()
    return seen.get("floor"), r_.get("meaning")
prof_ = {"floor_ask": 0.15, "floor_search": 0.26, "meaning": [0.28, 0.22]}
check("the model's own floor is used until the slider is moved", floor_used({}, prof_) == (0.15, [0.28, 0.22]) and floor_used({"ask_min_similarity": 0.33}, prof_)[0] == 0.33, (floor_used({}, prof_), floor_used({"ask_min_similarity": 0.33}, prof_)))

# ── the screen ──────────────────────────────────────────────────────────────
# Unit check of the meaning-only rule a hash embedder can't exercise end to end.
import server.askq as aq
check("meaning only, no asked word anywhere, standing out: related (a question in other words)",
      aq.level(0, 2, "vec", 1.0, 0.8, None, False, standout=0.6) == "related")
check("meaning only, but not standing out from the notebook: not shown", aq.level(0, 2, "vec", 1.0, 0.5, None, False, standout=0.6) == "weak")
check("meaning only, while other notes have the words and are closer: not shown",
      aq.level(0, 2, "vec", 1.0, 0.5, 0.7, True) == "weak")
check("most of the asked things in the note: strong; some: related",
      aq.level(2, 3, "kw", None, None, None, True) == "strong" and aq.level(1, 3, "kw", None, None, None, True) == "related")
check("'categories' when the notes say 'category'", aq._correct(["category"], {"category": 3}, "categories") == "category")
check("a typo is fixed to the person's most used close word",
      aq._correct(["catalog", "category"], {"category": 9, "catalog": 1}, "catagory") == "category")
_d = sqlite3.connect(db_path); _d.row_factory = sqlite3.Row
check("no repair for words the notes contain, or words it can't place", aq.parse(_d, "category zzqxv")["changes"] == [])

import threading, time
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
if sync_playwright:
    PORT = 5471
    threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
    with sync_playwright() as pw:
        b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 393, "height": 851})
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1500)
        print("\n▸ On screen")
        pg.evaluate("setAskMode(true)"); pg.wait_for_timeout(200)
        pg.evaluate("askQuestion('How to catagory for wp')"); pg.wait_for_timeout(900)
        card = pg.locator("#askTurn0").inner_text()
        check("the repair is shown under the question", "Also searched for" in card and "category" in card, card[:200])
        check("the notes on it are shown while the answer is written", "Notes on this" in card and pg.locator("#askTurn0 .ask-note").count() >= 2, card[:300])
        check("…with labels, never a percentage", "%" not in card and ("Strong match" in card or "Related" in card))
        # The agent answers, citing its own numbers 3 then 1: the screen numbers them 1, 2.
        rid = pg.evaluate("S.askActive.id")
        ctx = json.loads(c.execute("SELECT context_json FROM ask_requests WHERE id=?", (rid,)).fetchone()[0])
        cl.post("/api/ask/answer", json={"request_id": rid, "status": "done",
                "answer": "Hover the category's edit link to see its ID [3]. Loop them with get_categories() [1].",
                "cited_note_ids": [ctx[0]["id"], ctx[2]["id"]]})
        pg.evaluate("pollAsk(S.askActive)"); pg.wait_for_timeout(700)
        sups = pg.locator("#askTurn0 .ask-ref").all_inner_texts()
        nums = pg.locator("#askTurn0 .rc-n").all_inner_texts()
        check("citations are numbered 1, 2 in the order the answer uses them", sups == ["1", "2"] and nums == ["1", "2"], f"{sups} {nums}")
        first = pg.locator("#askTurn0 .ask-ref-card").first.inner_text()
        check("…and source 1 is the note the first sentence cites", ctx[2]["title"][:12] in first, first[:80])
        check("the notes it read but didn't cite are listed by label, not hidden behind a %", "Also on this" in pg.locator("#askTurn0").inner_text())
        check("'Ask beyond my notes' is offered", pg.locator("#askTurn0 [data-ask-beyond]").count() == 1)
        pg.locator("#askTurn0 [data-ask-beyond]").click(); pg.wait_for_timeout(700)
        last = c.execute("SELECT mode, question FROM ask_requests ORDER BY rowid DESC LIMIT 1").fetchone()
        check("…and asks the same question in Chat, as a follow-up turn", tuple(last) == ("chat", "How to catagory for wp")
              and pg.locator(".ask-turn").count() == 2, str(tuple(last)))
        check("a follow-up no longer throws (it read the mode before setting it)", not errs, "; ".join(errs)[:200])
        pg.evaluate("exitAskMode(); setAskMode(true)"); pg.wait_for_timeout(200)
        pg.evaluate("askQuestion('show my notes on wordpress')"); pg.wait_for_timeout(900)
        card = pg.locator("#askTurn0").inner_text()
        check("a find shows the notes with the passage that matched, at once", "notes on this" in card
              and pg.locator("#askTurn0 .an-sn mark").count() >= 1 and pg.locator("#askTurn0 .ask-think").count() == 0, card[:200])
        check("…and offers to answer from them", pg.locator("#askTurn0 [data-ask-these]").count() == 1)
        pg.locator("#askTurn0 .ask-note").first.click(); pg.wait_for_timeout(700)
        check("a note in the list opens", pg.evaluate("S.cur && S.cur.id") in ID.values())
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1200)
        pg.evaluate("setAskMode(true)"); pg.evaluate("askQuestion('wifi pasword')"); pg.wait_for_timeout(800)
        pg.locator("#askTurn0 [data-ask-exact]").click(); pg.wait_for_timeout(800)
        card = pg.locator("#askTurn0").inner_text()
        check("'Search only what I typed' searches the words as typed", "Also searched for" not in card
              and pg.evaluate("S.askActive.exact"), card[:160])
        if os.environ.get("SHOTS"):
            pg.evaluate("setAskMode(true)"); pg.evaluate("askQuestion('How to catagory for wp')"); pg.wait_for_timeout(900)
            pg.screenshot(path=os.environ["SHOTS"] + "/ask_strip.png")
            pg.evaluate("exitAskMode(); setAskMode(true)"); pg.evaluate("askQuestion('show my notes on wordpress')"); pg.wait_for_timeout(900)
            pg.screenshot(path=os.environ["SHOTS"] + "/ask_find.png")
        check("no script errors", not errs, "; ".join(errs)[:200])
        b.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
