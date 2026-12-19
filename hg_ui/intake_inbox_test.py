#!/usr/bin/env python3
"""Intake, app side: proposals are shown as the agent wrote them (or not at all
when they have gone stale), "append" and "link" do exactly what they say, and
Undo takes back every kind of decision -- including what the agent applied by
itself.

    python intake_inbox_test.py
"""
import os, sys, json, tempfile
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_test import load_app

P = F = 0
def check(c, m, d=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {d}" if d else ""))
def section(t): print(f"\n\033[33m▸ {t}\033[0m")

qs = load_app(os.path.join(tempfile.mkdtemp(), "i.db"))
cl = qs.app.test_client()
import sqlite3
db = sqlite3.connect(os.environ["QS_DB"]); db.row_factory = sqlite3.Row

def note(nid, body, ntype="text", title=""):
    db.execute("INSERT INTO notes (id, body, note_type, user_title) VALUES (?,?,?,?)", (nid, body, ntype, title))
    db.execute("INSERT INTO note_state (note_id, status) VALUES (?, 'approved')", (nid,))

def seed(fp, body, title="", source="medha", proposal=None, meta=None, decision=None, made=None, decided_at=None):
    db.execute("INSERT INTO saved_captures (fp, origin, title, body, posted_at, saved_at, source, meta, proposal, "
               "proposed_at, decision, made, decided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (fp, "WhatsApp", title, body, 1_700_000_000_000, 1_700_000_900_000, source,
                json.dumps(meta or {}), json.dumps(proposal) if proposal is not None else None,
                "2026-11-22T00:00:00" if proposal is not None else None, decision, json.dumps(made or {}), decided_at))
    db.commit()

def inbox():
    return cl.get("/api/saved").get_json()

def item(fp):
    return next((i for i in inbox()["items"] if i["fp"] == fp), None)

def decide(fp, **b):
    r = cl.post(f"/api/saved/{fp}/decide", json=b); return r.status_code, r.get_json()

def body_of(nid):
    r = db.execute("SELECT body FROM notes WHERE id=?", (nid,)).fetchone(); return r and r["body"]

note("groc", "- [ ] Onion\n- [x] Ghee", "checklist", "Groceries")
note("hampi", "Hampi trip, December: book the stay, check trains")
db.commit()

section("Proposals are shown, and checked against the database as it is now")
seed("p1", "Onion\nBanana\nBellam", proposal={"kind": "append", "note_id": "groc", "items": ["Banana", "Bellam"],
                                              "why": "Matches your Groceries list", "by": "rules"})
it = item("p1")
check(it and it["proposal"]["kind"] == "append" and it["proposal"]["note_title"] == "Groceries",
      "an append names the note it would add to, by its title", str(it and it["proposal"]))
check(it["proposal"]["why"] == "Matches your Groceries list", "…and says why")
check(it["source"] == "medha", "every item says where it came from")
seed("p2", "Onion\nBanana", proposal={"kind": "append", "note_id": "gone"})
check(item("p2")["proposal"]["kind"] == "checklist",
      "a proposal whose note has since been deleted falls back to what it would otherwise be",
      str(item("p2")["proposal"]))
seed("p3", "Dentist", proposal={"kind": "reminder", "date": "not-a-date"})
check(item("p3")["proposal"]["kind"] == "note", "a reminder with no valid day is not offered as one")
seed("p4", "x", proposal={"kind": "rm -rf"})
check(item("p4")["proposal"] is None, "a kind the app does not know is dropped, and the card shows the plain choices")
seed("p5", "plain")
check(item("p5")["proposal"] is None, "a save the agent has not looked at yet simply has no proposal")

section("A text the agent is still reading is not shown")
seed("s1", "Hi, are we still on for Sunday?", source="sms")
check(item("s1") is None, "an SMS with no proposal yet stays out of the inbox")
cnt = cl.get("/api/pulse").get_json()["digest"]["saved_waiting"]
seed("s2", "Dinner at 8 on Sat?", source="sms", meta={"personal": 1, "sender": "+91••••3210"},
     proposal={"kind": "reminder", "date": "2026-11-28", "title": "Dinner at 8"})
check(item("s2") and item("s2")["meta"]["personal"] == 1, "a personal text with a proposal is shown, marked personal")
check(cl.get("/api/pulse").get_json()["digest"]["saved_waiting"] == cnt + 1,
      "the dashboard counts what the inbox shows, not the texts still being read")

section("append: to a checklist")
code, j = decide("p1", **{"as": "append", "note_id": "groc"})
check(code == 200 and j["note_id"] == "groc" and j["note_title"] == "Groceries", "adding to a list answers with its name", str(j))
check(body_of("groc") == "- [ ] Onion\n- [x] Ghee\n- [ ] Banana\n- [ ] Bellam",
      "only the items it did not already hold are added, as open items", repr(body_of("groc")))
check(db.execute("SELECT status FROM note_state WHERE note_id='groc'").fetchone()[0] == "approved",
      "a list gaining items is not sent back through the agent")
check(not any(i["fp"] == "p1" for i in inbox()["items"]), "and it leaves the inbox")

section("append: to a text note")
seed("t1", "Train 12728 dep 21:05 on 18 Dec", title="IRCTC")
code, j = decide("t1", **{"as": "append", "note_id": "hampi"})
check(body_of("hampi") == "Hampi trip, December: book the stay, check trains\nTrain 12728 dep 21:05 on 18 Dec",
      "the text is added under what was there, verbatim", repr(body_of("hampi")))
check(db.execute("SELECT status FROM note_state WHERE note_id='hampi'").fetchone()[0] == "dirty",
      "a text note that changed is marked for the agent, as an edit would be")

section("append is refused without a note to add to")
seed("t2", "x")
code, j = decide("t2", **{"as": "append", "note_id": "nope"})
check(code == 404 and j["error"] == "no_target", "an unknown note is refused, with a reason", str(j))
code, j = decide("t2", **{"as": "append"})
check(code == 404, "and so is no note at all")
check(item("t2") is not None, "the item stays in the inbox to be decided another way")

section("link")
seed("l1", "Found a homestay near Virupapur Gaddi", title="Ravi")
code, j = decide("l1", **{"as": "link", "note_id": "hampi"})
nid = j["note_id"]
check(code == 200 and body_of(nid) == "Found a homestay near Virupapur Gaddi", "a new note is made, verbatim", str(j))
check(db.execute("SELECT 1 FROM backlinks WHERE src_id=? AND dst_id='hampi'", (nid,)).fetchone() is not None,
      "and it is linked to the note it belongs with")
n = cl.get(f"/api/notes/{nid}").get_json()
check(any(b["id"] == "hampi" for b in n.get("backlinks", [])), "the note view shows the link")

section("Undo")
r = cl.post("/api/saved/p1/undo").get_json()
check(r["ok"] and body_of("groc") == "- [ ] Onion\n- [x] Ghee", "undoing an append puts the list back exactly", repr(body_of("groc")))
check(item("p1") is not None, "and the save is back in the inbox")
db.execute("UPDATE notes SET body=body || '\nMy own line' WHERE id='hampi'"); db.commit()
r = cl.post("/api/saved/t1/undo")
check(r.status_code == 409 and r.get_json()["error"] == "edited",
      "an append to a note edited since is not undone — the person's own words come first")
check("My own line" in body_of("hampi"), "…and nothing of theirs is lost")
r = cl.post("/api/saved/l1/undo").get_json()
check(r["ok"] and body_of(nid) is None, "undoing a link removes the note it made")
check(db.execute("SELECT 1 FROM backlinks WHERE src_id=?", (nid,)).fetchone() is None, "…and its link")

section("What the agent applied by itself")
note("host", "Bills and bookings from your messages")
db.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved, source) VALUES ('ra','host','Train to Hampi','2026-12-18T21:05','user')")
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
seed("a1", "PNR 4512345678 TRN 12728 DOJ 18-12-26 Dep 21:05", title="IRCTC", source="sms",
     meta={"sender": "VM-IRCTCI", "class": "booking"},
     proposal={"kind": "reminder", "date": "2026-12-18", "title": "Train 12728 at 21:05", "why": "Train booking"},
     decision="auto", made={"reminders": ["ra"]}, decided_at=now)
seed("a2", "old one", source="sms", proposal={"kind": "reminder", "date": "2026-11-01"},
     decision="auto", made={}, decided_at="2026-10-01T00:00:00.000Z")
d = inbox()["done"]
check([x["fp"] for x in d] == ["a1"], "the last day's automatic actions are listed, older ones are not", str(d))
check(d and d[0]["title"] == "Train 12728 at 21:05" and d[0]["why"] == "Train booking", "each says what was done and why")
check(item("a1") is None, "and they are not waiting for a decision")
check(cl.get("/api/pulse").get_json()["digest"]["arrived_done"] == 1, "the dashboard counts them, so they can be found")
r = cl.post("/api/saved/a1/undo").get_json()
check(r["ok"] and db.execute("SELECT 1 FROM reminders WHERE id='ra'").fetchone() is None,
      "undoing an automatic action removes the reminder it made")
check(db.execute("SELECT 1 FROM notes WHERE id='host'").fetchone() is not None, "…but not the shared note it sat on")
meta = json.loads(db.execute("SELECT meta FROM saved_captures WHERE fp='a1'").fetchone()[0])
check(meta.get("auto_undone") == 1, "the row remembers it was undone, so the agent asks next time")
check(item("a1") is not None, "and it comes back as a proposal to decide on")
seed("a3", "", source="sms", proposal={"kind": "reminder", "date": "2026-12-01"}, decision="auto", made={}, decided_at=now)
cl.post("/api/saved/a3/undo")
check(db.execute("SELECT 1 FROM saved_captures WHERE fp='a3'").fetchone() is None,
      "an SMS whose text is already cleared is removed on undo, not returned empty")

section("Forget clears what was read from messages")
seed("f1", "Your order will be delivered Tue", source="sms", proposal={"kind": "reminder", "date": "2026-12-01"})
db.execute("INSERT INTO reminders (id, note_id, title, datetime_resolved, source) VALUES ('rf','host','Delivery','2026-12-01T09:00','user')")
seed("f2", "x", source="sms", proposal={"kind": "reminder", "date": "2026-12-01"}, decision="auto", made={"reminders": ["rf"]}, decided_at=now)
r = cl.post("/api/sms/forget")
check(r.status_code == 200, "Forget succeeds", str(r.status_code))
check(db.execute("SELECT COUNT(*) FROM saved_captures WHERE source='sms'").fetchone()[0] == 0,
      "every row read from messages is gone")
check(db.execute("SELECT 1 FROM reminders WHERE id='rf'").fetchone() is None, "…with the reminders made for them")
check(db.execute("SELECT COUNT(*) FROM saved_captures WHERE source='medha'").fetchone()[0] > 0, "…and saves from Medha stay")

section("Before the restart that adds the columns")
qs2 = load_app(os.path.join(tempfile.mkdtemp(), "old.db"))
c2 = qs2.app.test_client()
d2 = sqlite3.connect(os.environ["QS_DB"])
d2.execute("DROP TABLE saved_captures")
d2.execute("CREATE TABLE saved_captures (fp TEXT PRIMARY KEY, origin TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', "
           "body TEXT NOT NULL DEFAULT '', posted_at INTEGER, saved_at INTEGER, truncated INTEGER NOT NULL DEFAULT 0, "
           "decision TEXT, note_id TEXT, decided_at TEXT, created_at TEXT NOT NULL DEFAULT '')")
d2.execute("INSERT INTO saved_captures (fp, body) VALUES ('o1', 'Onion')"); d2.commit()
j = c2.get("/api/saved").get_json()
check(j["count"] == 1 and "proposal" not in j["items"][0], "an old table still lists its saves, with no proposals", str(j))
check(c2.post("/api/saved/o1/decide", json={"as": "note"}).status_code == 200, "and the old choices still work")
check(c2.post("/api/saved/o1/undo").get_json()["ok"], "and so does undo")
check(c2.post("/api/sms/forget").status_code == 200, "and Forget does not trip on the missing columns")

print(f"\n  {'\033[32m' if not F else '\033[31m'}{P}/{P+F} passed{'  all green ✨' if not F else '  FAILED'}\033[0m")
sys.exit(1 if F else 0)
