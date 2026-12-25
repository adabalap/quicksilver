#!/usr/bin/env python3
"""Time words in a question become the right dates, in English and Telugu, and Ask uses them.

25 Dec, from the phone's log: "What did write two weeks back", asked twice, answered twice with no
notes. Only a handful of phrases were known, so the words "two weeks back" were searched for.

    python when_test.py
"""
import json, os, sqlite3, sys, tempfile, threading, time
os.environ["TZ"] = "Asia/Kolkata"; time.tzset()
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from datetime import datetime, timedelta, timezone
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:260]}" if detail != "" else ""))

from e2e_test import load_app
dbp = os.path.join(tempfile.mkdtemp(), "w.db")
qs = load_app(dbp); cl = qs.app.test_client()
from server import when
NOW = datetime(2026, 12, 25, 7, 12)                    # a Friday, 7:12 in the morning, in India
def table(name, rows, now=NOW):
    bad = {}
    for q, label, rest in rows:
        w = when.parse(q, now)
        if (w.label, w.rest) != (label, rest): bad[q] = (w.label, w.rest)
    check(f"{name} ({len(rows)})", not bad, bad)

print("▸ The dates")
table("so long ago: the day, week, month or year it fell in", [
    ("What did write two weeks back", "from 7 to 13 Dec", "what did write"),
    ("what did I write 2 weeks ago", "from 7 to 13 Dec", "what did i write"),
    ("a couple of weeks ago", "from 7 to 13 Dec", ""), ("a week ago", "from 14 to 20 Dec", ""), ("a fortnight ago", "from 7 to 13 Dec", ""),
    ("three days ago", "on Tue 22 Dec", ""), ("2 days before", "on Wed 23 Dec", ""), ("few days back", "from 19 to 23 Dec", ""),
    ("fedora notes from two months back", "in October", "fedora notes"), ("2 years ago", "in 2024", "")])
table("last and past", [
    ("bill from last week", "from 14 to 20 Dec", "bill"), ("last month", "in November", ""), ("last year", "in 2025", ""),
    ("past week", "since 18 Dec", ""), ("last two weeks", "since 11 Dec", ""), ("summarise the last 7 days", "since 18 Dec", "summarise"),
    ("last 2 months", "since 25 Oct", ""), ("last 2 hours", "since 5:12 am", ""), ("last weekend", "from 19 to 20 Dec", ""),
    ("last Monday", "on Mon 21 Dec", ""), ("last Friday", "on Fri 18 Dec", ""), ("notes since last Friday", "since 18 Dec", "notes"),
    ("write a summary of last week's notes", "from 14 to 20 Dec", "write a summary notes"), ("yesterday’s notes", "yesterday", "notes"),
    ("yesterday evening", "yesterday", ""), ("day before yesterday", "on Wed 23 Dec", ""), ("visa last year this time", "from 10 Dec 2025 to 9 Jan", "visa")])
table("named days and months, when the question is about writing", [
    ("what did I write on Monday", "on Mon 21 Dec", "what did i write"), ("what did I write in November", "in November", "what did i write"),
    ("notes from November 2025", "in November 2025", "notes"), ("what did I write in 2025", "in 2025", "what did i write"),
    ("what did I write on 10 December", "on Thu 10 Dec", "what did i write"), ("notes on dec 10", "on Thu 10 Dec", "notes"),
    ("notes on 10/12/2026", "on Thu 10 Dec", "notes"), ("notes on 2026-12-10", "on Thu 10 Dec", "notes"),
    ("notes from 5 to 10 december", "from 5 to 10 Dec", "notes"), ("notes between 28 nov and 4 dec", "from 28 Nov to 4 Dec", "notes")])
table("Telugu", [
    ("రెండు వారాల క్రితం ఏమి రాశాను", "from 7 to 13 Dec", "ఏమి రాశాను"), ("వారం క్రితం", "from 14 to 20 Dec", ""),
    ("నిన్న ఏమి రాశాను", "yesterday", "ఏమి రాశాను"), ("నిన్నటి నోట్స్", "yesterday", "నోట్స్"), ("మొన్న రాసిన నోట్స్", "on Wed 23 Dec", "రాసిన నోట్స్"),
    ("గత వారంలో కారు గురించి", "from 14 to 20 Dec", "కారు గురించి"), ("పోయిన నెల", "in November", ""), ("గత మూడు రోజులు", "since 22 Dec", ""),
    ("ఈ రోజు ఏమి రాశాను", "today", "ఏమి రాశాను"), ("గత సోమవారం నుంచి", "since 21 Dec", "")])
table("words that only look like a time are left alone", [(q, "", q) for q in (
    "two days before the trip", "the trip in November", "train on 10 December", "meeting on Monday", "may be buy a car", "march past notes",
    "notes about 2 back tyres", "week 2 back exercises", "get my money back in two weeks", "notes on 31 february", "notes for 10 January 2030", "notes from june 2030", "సోమవారం మీటింగ్", "fedora proot")])
table("across a new year", [("two weeks back", "from 21 to 27 Dec 2026", ""), ("last month", "in December 2026", ""), ("last year", "in 2026", ""),
                            ("notes from december", "in December 2026", "notes"), ("last december", "in December 2026", "")], datetime(2027, 1, 4, 9, 0))
table("on 29 February", [("last year", "in 2027", ""), ("last 12 months", "since 28 Feb 2027", ""), ("a year ago", "in 2027", "")], datetime(2028, 2, 29, 9, 0))
w = when.parse("two weeks back", NOW)
check("days start at midnight here, stored in UTC", (w.lo, w.hi) == ("2026-12-06T18:30:00.000Z", "2026-12-13T18:30:00.000Z"), (w.lo, w.hi))
odd = [q for q in ("0 days ago", "999 years ago", "999 weeks back", "last 999 months", "notes on 99/99/2026", "notes from 2099", "ago", "back", "", None) if not isinstance(when.parse(q, NOW), when.When)]
check("nothing odd breaks it", not odd, odd)

print("\n▸ Asking with them")
c = sqlite3.connect(dbp, timeout=10); c.row_factory = sqlite3.Row
def ago(d): return (datetime.now(timezone.utc) - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
for n, b, d in (("a", "Get my money back from the travel desk within weeks", 40), ("b", "Two weeks of physio and the back is better", 60),
                ("w1", "Fedora proot setup on the phone", 14), ("w2", "Slides 7 to 10 for the college session", 14), ("te", "కారు సర్వీస్ బుక్ చేయాలి", 14), ("t", "Duster service is due", 0)):
    c.execute("INSERT INTO notes (id, body, created_at) VALUES (?,?,?)", (n, b, ago(d)))
c.commit()
ask = lambda q, **k: cl.post("/api/ask", json=dict({"question": q, "mode": "notes"}, **k)).get_json()
ids = lambda r: {n["id"] for n in r["notes"]}
model = lambda r: c.execute("SELECT question FROM ask_requests WHERE id=?", (r["request_id"],)).fetchone()[0]
r = ask("What did write two weeks back")
check("the question from the log gets that week's notes, not notes that say “back”", r["status"] == "pending" and ids(r) == {"w1", "w2", "te"}, r)
check("…with the dates, for the person and the model", r["period"]["label"].startswith("from ") and r["period"]["label"] in model(r), (r["period"], model(r)))
check("the same in Telugu", ids(ask("రెండు వారాల క్రితం ఏమి రాశాను")) == {"w1", "w2", "te"} and ids(ask("రెండు వారాల క్రితం కారు గురించి ఏమి రాశాను")) == {"te"})
r = ask("what did I write about fedora two weeks ago")
check("a topic is looked for within it", ids(r) == {"w1"} and not r["period"]["elsewhere"], r)
r = ask("what did I write about fedora yesterday?")
check("not there: the note from another time is given, and called that", ids(r) == {"w1"} and r["period"] == {"label": "yesterday", "elsewhere": True}
      and "No note on this was written yesterday" in model(r), (r["period"], model(r)))
r = ask("What did I write 3 months back")
check("an empty month is named", r["status"] == "done" and r["answer"].startswith("You didn't write any notes in "), r["answer"])
H = [{"question": "what did I write about fedora", "answer": "Proot on the phone [1]", "cited_note_ids": ["w1"]}]
check("a complete question after another isn't tied to its topic", ids(ask("What did I write today", history=H)) == {"t"})
check("…but “and two weeks back?” is", ids(ask("and two weeks back?", history=H)) == {"w1"})
c.execute("INSERT INTO action_items (id, note_id, text) VALUES ('x1','a','Mail the travel desk')"); c.commit()
check("“what's pending this month” is every open task; “from two weeks back” only those", "1 thing is still open" in ask("what's pending this month")["answer"]
      and ask("what's pending from two weeks back")["answer"].startswith("Nothing is open in your notes from "), ask("what's pending from two weeks back")["answer"])
S = lambda q: [n["id"] for n in cl.get("/api/search", query_string={"q": q}).get_json()["notes"]]
check("the search box understands them too", set(S("two weeks back")) == {"w1", "w2", "te"} and S("fedora two weeks back") == ["w1"] and S("notes from today") == ["t"], (S("two weeks back"), S("fedora two weeks back")))

print("\n▸ On the screen")
from playwright.sync_api import sync_playwright
PORT = 5489
threading.Thread(target=lambda: qs.app.run(port=PORT, threaded=True, use_reloader=False), daemon=True).start(); time.sleep(1.2)
with sync_playwright() as pw:
    b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 393, "height": 851}); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("try{localStorage.setItem('hg_tour','1')}catch(e){}")
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1000)
    pg.evaluate("setAskMode(true); askQuestion('What did write two weeks back')"); pg.wait_for_timeout(700)
    t = pg.locator(".ask-when").inner_text()
    check("the dates it took are shown while it reads", t.startswith("Notes from "), t)
    if os.environ.get("SHOT"): pg.screenshot(path=os.environ["SHOT"])
    pg.evaluate("askQuestion('show my fedora notes from yesterday')"); pg.wait_for_timeout(700)
    t = pg.locator(".ask-when").last.inner_text()
    check("…or that it had to look elsewhere", t == "Nothing on this yesterday, so these are from other times", t)
    check("no script errors", not errs, "; ".join(errs)); b.close()

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
