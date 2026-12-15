#!/usr/bin/env python3
"""Intake: proposals for what arrives, and texts beyond bills.

What these checks hold the module to:

  - a proposal uses what you already have: a list goes onto your list, a text about a trip links to the trip
  - the model can improve a title or a date, never a structure rules can see, never an invalid date
  - texts: OTPs, promotions, bills and payment alerts are never stored here
  - a booking or delivery is applied only when every detail is recognised, and a text from a PERSON never is
  - "delivered" and "cancelled" settle what they refer to
  - one Undo of an automatic action makes that sender and kind ask next time; three rejections mute a sender
  - message text is cleared a day after it is dealt with, and deleted after 14 days unanswered

    python intake_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, json, sqlite3, tempfile, importlib.util, logging, shutil
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))


def section(t): print(f"\n{Y}▸ {t}{X}")


logging.disable(logging.CRITICAL)
from memos_daemon import intake, sms

NOW = datetime(2026, 11, 22, 10, 0)          # a Sunday

# ───────────────────────────── when

section("Reading a day and a time")
cases = [
    ("Dinner tomorrow at 8pm", ("2026-11-23", "20:00")),
    ("see you tonight", ("2026-11-22", "20:00")),
    ("Meeting on Sat 10:30 AM", ("2026-11-28", "10:30")),
    ("call me next sunday", ("2026-11-29", None)),
    ("Your appointment is on 25-11-2026 at 4:15 PM", ("2026-11-25", "16:15")),
    ("Delivery by 26 Nov", ("2026-11-26", None)),
    ("Rs 2,140 for USC 1123", (None, None)),
    ("in 2 weeks", (None, None)),
]
for text, want in cases:
    got = intake.parse_when(text, NOW)
    check(f"“{text}” → {want}", got == want, str(got))

# ───────────────────────────── classify

section("Sorting a text")
C = [
    ("+919876543210", "Your OTP is 123456. Do not share", "otp"),
    ("VM-OFFERS-P", "Flat 50% off today only", "promo"),
    ("AX-HDFCBK", "Rs 500 debited from a/c XX1234 via UPI to Swiggy", "bill"),
    ("AX-BESCOM", "Your electricity bill of Rs 2,140 is due on 26-11-2026", "bill"),
    ("VM-IRCTCI", "PNR:4512345678,TRN:12728,DOJ:18-12-26,SL,SC-HPT,Dep:21:05", "train"),
    ("AD-INDIGO", "Your IndiGo flight 6E 512 HYD-BLR on 28 Nov 2026 departs at 06:15. PNR ABC123", "flight"),
    ("JD-AMAZON", "Your order of Prestige kettle will be delivered by Tue, 24 Nov", "delivery"),
    ("JD-AMAZON", "Your package has been delivered. Thank you", "delivered"),
    ("VM-APOLLO", "Your appointment with Dr. Rao is confirmed for 25-11-2026 at 4:15 PM", "appointment"),
    ("VM-APOLLO", "Your appointment on 25-11-2026 has been cancelled", "cancelled"),
    ("+919876543210", "Bring the charger when you come", "personal"),
    ("AD-JIONET", "Your data pack renews soon", "other"),
]
for snd, body, want in C:
    got = intake.classify(snd, body)
    check(f"{want}: {body[:44]}", got == want, got)
check("a 5-digit short code is a business, not a person", not intake.is_personal("57575"))
check("a bill is judged at the moment given, not at the real clock",
      intake.classify("AX-BESCOM", "Your electricity bill of Rs 2,140 is due on 26-11-2026", NOW) == "bill"
      and intake.classify("AX-BESCOM", "Your electricity bill of Rs 2,140 is due on 26-11-2026",
                          datetime(2026, 11, 22, 10, 0)) == intake.classify(
                              "AX-BESCOM", "Your electricity bill of Rs 2,140 is due on 26-11-2026", NOW))
check("a sender key does not contain the number", "9876543210" not in intake.sender_key("+919876543210")
      and intake.sender_key("+91 98765 43210") == intake.sender_key("+919876543210"))

# ───────────────────────────── on a real database

PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — database tests skipped")
    print(f"\n{_ok} passed, {_bad} failed"); sys.exit(1 if _bad else 0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "i.db")
os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
pwa.init_db()
FRESH = os.path.join(tmp, "fresh.db"); shutil.copy(dbp, FRESH)      # an empty, migrated database for later
db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row


def note(nid, body, ntype="text", title=""):
    db.execute("INSERT INTO notes (id, body, note_type, user_title) VALUES (?,?,?,?)", (nid, body, ntype, title))
    db.execute("INSERT INTO note_state (note_id, status) VALUES (?, 'approved')", (nid,))
    db.commit()


def row(fp):
    return db.execute("SELECT * FROM saved_captures WHERE fp=?", (fp,)).fetchone()


def prop(fp):
    r = row(fp); return json.loads(r["proposal"]) if r and r["proposal"] else None


check("the app's schema has every intake column", intake.columns_ready(db))

section("Proposals use what you already have")
note("groc", "- [ ] Onion\n- [ ] Tomato\n- [x] Ghee", "checklist", "Groceries")
note("hampi", "Hampi trip in December. Book the homestay near Virupapur Gaddi, check trains to Hospet.")
p = intake.propose(db, "కళ్యాణి", "Onion\nTomato\nBanana 1/2 dozen\nBellam", NOW, "WhatsApp")
check("a list that shares items with your list goes onto it", p["kind"] == "append" and p["note_id"] == "groc", str(p))
check("…with only the items it does not already have", p.get("items") == ["Banana 1/2 dozen", "Bellam"], str(p.get("items")))
check("…and says why in words", "Groceries" in p["why"], p["why"])
p = intake.propose(db, "Kalyani", "Amla\nFlowers\nAttukulu", NOW)
check("a short-item list with nothing shared still goes to the list called Groceries", p["kind"] == "append", str(p))
note("todo", "- [ ] Renew passport", "checklist", "Admin")
p = intake.propose(db, "Packing", "Charger, adapters and cables\nThe heavy winter jackets for everyone\nSnacks for the long train ride home", NOW)
check("a list unlike any you have becomes a new checklist", p["kind"] == "checklist", str(p))
p = intake.propose(db, "Ravi", "Shall we do dinner on Sat at 8pm?", NOW)
check("a text with a day becomes a reminder on that day", p["kind"] == "reminder" and p["date"] == "2026-11-28" and p.get("time") == "20:00", str(p))
p = intake.propose(db, "Ravi", "Pay the plumber for the kitchen tap", NOW)
check("a text that starts with something to do becomes a task", p["kind"] == "task", str(p))
p = intake.propose(db, "Ravi", "Found a homestay near Virupapur Gaddi for the Hampi trip", NOW)
check("a text about something you have a note on is linked to it", p["kind"] == "link" and p["note_id"] == "hampi", str(p))
p = intake.propose(db, "", "Interesting article about monsoon patterns", NOW)
check("anything else is a plain note", p["kind"] == "note", str(p))
p = intake.propose(db, "Ravi", "We met on 2 Nov", NOW)
check("a day in the past is not a reminder", p["kind"] != "reminder", str(p))
db.execute("INSERT INTO notes (id, body, note_type) VALUES ('huge', ?, 'text')", ("Monsoon " * 200000,)); db.commit()
corpus = intake._notes(db)
check("a very long note is read only up to the corpus cap", len(next(n for n in corpus if n["id"] == "huge")["body"]) == intake.CORPUS_BODY)
db.execute("DELETE FROM notes WHERE id='huge'"); db.commit()

section("The model polishes, rules keep the structure")
fake = lambda out: (lambda prompt: out)
base = intake.propose(db, "Ravi", "lets catch up soon about the flat paperwork", NOW)
r = intake.refine(base, "Ravi", "lets catch up soon about the flat paperwork", "Ravi", NOW,
                  fake('{"kind": "reminder", "title": "Flat paperwork with Ravi", "date": "2026-11-25"}'))
check("a model's title and a valid future date are used", r["title"] == "Flat paperwork with Ravi" and r["kind"] == "reminder"
      and r["date"] == "2026-11-25" and r["by"] == "model", str(r))
r = intake.refine(base, "", "x", "", NOW, fake('{"kind": "reminder", "title": "Something", "date": "2026-11-01"}'))
check("a date in the past is ignored", r["kind"] != "reminder", str(r))
r = intake.refine(base, "", "x", "", NOW, fake("I think this is a note."))
check("an answer that is not JSON changes nothing", r == base)
app = intake.propose(db, "కళ్యాణి", "Onion\nBanana", NOW)
r = intake.refine(app, "", "Onion\nBanana", "", NOW, fake('{"kind": "note", "title": "Shopping", "date": ""}'))
check("an append found by rules stays an append", r["kind"] == "append" and r["note_id"] == "groc", str(r))
r = intake.refine(base, "", "x", "", NOW, lambda p: (_ for _ in ()).throw(RuntimeError("engine down")))
check("a failing model changes nothing", r == base)

section("Waiting saves get proposals")
db.execute("INSERT INTO saved_captures (fp, origin, title, body, saved_at) VALUES ('m1','WhatsApp','కళ్యాణి','Onion\nBanana',1)")
db.execute("INSERT INTO saved_captures (fp, origin, title, body, saved_at, source) VALUES ('s0','x','','hi',1,'sms')")
db.commit()
n = intake.propose_waiting(db, NOW)
check("a save with none gets one", n == 1 and prop("m1")["kind"] == "append", str(prop("m1")))
check("an SMS row is not proposed for here (the model judges those)", row("s0")["proposal"] is None)
check("running again does nothing", intake.propose_waiting(db, NOW) == 0)
calls = []
db.execute("INSERT INTO saved_captures (fp, title, body, saved_at) VALUES ('m2','','a','2'), ('m3','','b','3'), ('m4','','c','4')")
db.commit()
intake.propose_waiting(db, NOW, draft=lambda pr: calls.append(1) or '{"kind":"note","title":"T"}', model_budget=2)
check("the model is asked about at most its budget", len(calls) == 2, str(len(calls)))
check("…and the rest still get a proposal by rules", all(prop(f) for f in ("m2", "m3", "m4")))
db.execute("DELETE FROM saved_captures WHERE fp='s0'"); db.commit()

# ───────────────────────────── texts

def msg(sender, body, when, name=None):
    m = {"number": sender, "body": body, "received": when.strftime("%Y-%m-%d %H:%M:%S"), "type": "inbox"}
    if name: m["name"] = name
    return m


def sms_rows():
    return db.execute("SELECT * FROM saved_captures WHERE source='sms' ORDER BY created_at, rowid").fetchall()


def rem(rid):
    return db.execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()


section("Texts: what is never kept")
T = NOW - timedelta(hours=1)
st = intake.take_sms(db, [msg("+919876543210", "Your OTP is 445566", T), msg("VM-OFFERS-P", "Flat 50% off", T),
                          msg("AX-BESCOM", "Your electricity bill of Rs 2,140 is due on 26-11-2026", T),
                          msg("AX-HDFCBK", "Rs 500 debited from a/c XX1234 to Swiggy", T)], NOW)
check("OTPs, promotions, bills and payment alerts store nothing here", st["dropped"] == 4 and not sms_rows(), str(st))

section("Texts: done for you, when every detail is there")
st = intake.take_sms(db, [msg("VM-IRCTCI", "PNR:4512345678,TRN:12728,DOJ:18-12-26,SL,SC-HPT,Dep:21:05", T + timedelta(minutes=1))], NOW)
r = sms_rows()[-1]
made = json.loads(r["made"])
check("a train booking with its date and time is applied", st["auto"] == 1 and r["decision"] == "auto", str(st))
check("…as one reminder at departure", made.get("reminders") and rem(made["reminders"][0])["datetime_resolved"] == "2026-12-18T21:05", str(made))
check("…titled with the train and the route", json.loads(r["proposal"])["title"] == "Train 12728 SC–HPT at 21:05", r["proposal"])
check("…on the shared note bills use, not a new note", rem(made["reminders"][0])["note_id"] == sms.host_note(db))
check("…and its long numbers masked in what is kept", "4512345678" not in r["body"] and "5678" in r["body"], r["body"])
check("…and the sender is kept as a key, not as the number", "skey" in json.loads(r["meta"]))
st = intake.take_sms(db, [msg("JD-AMAZON", "Your order of Prestige kettle will be delivered by Tue, 24 Nov", T + timedelta(minutes=2))], NOW)
d = sms_rows()[-1]
check("a delivery with its day is applied", d["decision"] == "auto" and json.loads(d["proposal"])["title"] == "Amazon delivery", d["proposal"])
st = intake.take_sms(db, [msg("VM-APOLLO", "Your appointment with Dr. Rao is confirmed for 25 Nov", T + timedelta(minutes=3))], NOW)
a = sms_rows()[-1]
check("an appointment with a day but no time is proposed, not applied", a["decision"] is None and json.loads(a["proposal"])["kind"] == "reminder",
      f"{a['decision']} {a['proposal']}")
st = intake.take_sms(db, [msg("VM-IRCTCI", "PNR:4512345678,TRN:12728,DOJ:18-12-26,SL,SC-HPT,Dep:21:05", T + timedelta(minutes=1))], NOW)
check("the same text read again is not taken twice", st["auto"] == 0 and len(sms_rows()) == 3, str(st))

section("Texts from people are only ever proposed")
st = intake.take_sms(db, [msg("+919876543210", "PNR:4512345678,TRN:12728,DOJ:20-12-26,Dep:21:05 booked for you", T + timedelta(minutes=4), "Ravi")], NOW)
p1 = sms_rows()[-1]
check("even a booking forwarded by a person is not applied", p1["decision"] is None and json.loads(p1["meta"])["personal"] == 1, p1["decision"])
check("…its proposal waits for you, named by contact", json.loads(p1["proposal"])["kind"] == "reminder" and p1["origin"] == "Ravi", p1["origin"])
intake.take_sms(db, [msg("+919812345678", "haha ok", T + timedelta(minutes=5))], NOW)
chat = sms_rows()[-1]
check("small talk is not proposed by rules — it waits for the model, unseen", chat["proposal"] is None and chat["decision"] is None)
check("…and a number with no name is shown masked", chat["origin"] == "+••••5678", chat["origin"])

section("The model reads what rules could not")
gone = chat["fp"]
intake.take_sms(db, [msg("AD-JIONET", "Your broadband will be down for maintenance on 26 Nov from 2 AM", T + timedelta(minutes=6))], NOW)
keep = sms_rows()[-1]["fp"]
answers = iter(['{"actionable": false}', '{"actionable": true, "kind": "reminder", "title": "Broadband down at 2 AM", "date": "2026-11-26"}'])
intake.judge_waiting(db, NOW, lambda p: next(answers), budget=5)
check("a text with nothing in it is deleted", row(gone) is None)
check("one with something in it gets a proposal from the model", prop(keep) and prop(keep)["title"] == "Broadband down at 2 AM"
      and prop(keep)["by"] == "model", str(prop(keep)))
check("…and is never applied", row(keep)["decision"] is None)
check("with no model, nothing is judged", intake.judge_waiting(db, NOW, None) == 0)

section("Delivered and cancelled settle what they refer to")
drid = json.loads(d["made"])["reminders"][0]
intake.take_sms(db, [msg("JD-AMAZON", "Your package has been delivered. Thank you", T + timedelta(minutes=7))], NOW)
check("'delivered' dismisses the delivery reminder", rem(drid)["dismissed"] == 1)
intake.take_sms(db, [msg("VM-APOLLO", "Your appointment on 25-11-2026 has been cancelled", T + timedelta(minutes=8))], NOW)
check("'cancelled' settles the waiting appointment", row(a["fp"])["decision"] == "settled", row(a["fp"])["decision"])
check("…and stores no row of its own", not any("cancelled" in (x["body"] or "") for x in sms_rows()))

section("Learning")
tr = sms_rows()[0]
meta = json.loads(tr["meta"]); meta["auto_undone"] = 1
db.execute("UPDATE saved_captures SET meta=?, decision=NULL WHERE fp=?", (json.dumps(meta), tr["fp"])); db.commit()
intake.take_sms(db, [msg("VM-IRCTCI", "PNR:9999999999,TRN:17603,DOJ:22-12-26,Dep:06:10", T + timedelta(minutes=9))], NOW)
nxt = sms_rows()[-1]
check("after one Undo, that sender's bookings are proposed instead of applied", nxt["decision"] is None and nxt["proposal"], nxt["decision"])
intake.take_sms(db, [msg("JD-AMAZON", "Your order will be delivered by Thu, 26 Nov", T + timedelta(minutes=10))], NOW)
check("…but other senders are unaffected", sms_rows()[-1]["decision"] == "auto")
for i in range(3):
    intake.take_sms(db, [msg("+919800000001", f"Pay the society maintenance #{i}", T + timedelta(minutes=11 + i))], NOW)
db.execute("UPDATE saved_captures SET decision='discarded' WHERE source='sms' AND origin LIKE '%0001'"); db.commit()
st = intake.take_sms(db, [msg("+919800000001", "Pay the society maintenance again", T + timedelta(minutes=15))], NOW)
check("three rejections from one sender, and nothing kept, mute it", st["muted"] == 1, str(st))
db.execute("UPDATE saved_captures SET decision='task' WHERE fp=(SELECT fp FROM saved_captures WHERE origin LIKE '%0001' LIMIT 1)"); db.commit()
st = intake.take_sms(db, [msg("+919800000001", "Pay the society maintenance once more", T + timedelta(minutes=16))], NOW)
check("…unless you kept one of them", st["muted"] == 0 and st["proposed"] == 1, str(st))

section("The first look, and the watermark")
db2 = sqlite3.connect(FRESH); db2.row_factory = sqlite3.Row
st = intake.take_sms(db2, [msg("+919876543210", "Dinner on Sat?", NOW - timedelta(days=10)),
                           msg("+919876543210", "Bring the cake on Sat", NOW - timedelta(hours=3))], NOW)
check("switching it on reads only the last two days, not last month", st["seen"] == 1, str(st))
st = intake.take_sms(db2, [msg("+919876543210", "Bring the cake on Sat", NOW - timedelta(hours=3))], NOW)
check("a message already read is not read again", st["seen"] == 0, str(st))

section("Retention")
old = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
db.execute("UPDATE saved_captures SET decided_at=? WHERE source='sms' AND decision IS NOT NULL", (old,))
db.execute("INSERT INTO saved_captures (fp, body, source, created_at) VALUES ('stale','old text','sms','2026-01-01T00:00:00.000Z')")
db.execute("INSERT INTO saved_captures (fp, body, created_at, decision, decided_at) VALUES ('med','keep me','2026-01-01T00:00:00.000Z','note',?)", (old,))
db.commit()
k = intake.housekeep(db)
check("a decided text's words are cleared after the Undo window", all(not x["body"] for x in sms_rows() if x["decision"]), str(k))
check("a text waiting 14 days is deleted", row("stale") is None)
check("a save from Medha is never touched", row("med")["body"] == "keep me")
check("waiting texts inside the window keep their words", row(keep)["body"] != "")
ancient = (datetime.now(timezone.utc) - timedelta(days=intake.LEARN_DAYS + 1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
db.execute("INSERT INTO saved_captures (fp, body, source, decision, decided_at, meta) VALUES ('oldlearn','','sms','discarded',?,'{}')", (ancient,))
db.commit()
k = intake.housekeep(db)
check(f"a decided text older than {intake.LEARN_DAYS} days is forgotten, so the table stops growing",
      row("oldlearn") is None and k["forgotten"] >= 1, str(k))
check("…while recent decisions stay, for learning", any(x["decision"] for x in sms_rows()))

section("Forget")
n = intake.forget(db)
check("Forget removes every row read from messages, and its reminders", not sms_rows() and rem(drid) is None and n > 0)
check("…and the watermark, so it starts again from the first look", db.execute("SELECT 1 FROM settings WHERE key='intake_sms_since'").fetchone() is None)
check("…and leaves saves from Medha alone", row("med") is not None)

section("Before the app has added the columns")
bare = sqlite3.connect(":memory:"); bare.row_factory = sqlite3.Row
bare.execute("CREATE TABLE saved_captures (fp TEXT PRIMARY KEY, body TEXT)")
check("nothing is written", intake.take_sms(bare, [msg("+91987", "x on Sat", T)], NOW)["seen"] == 0
      and intake.propose_waiting(bare, NOW) == 0 and intake.housekeep(bare) == {"cleared": 0, "expired": 0, "forgotten": 0})

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
