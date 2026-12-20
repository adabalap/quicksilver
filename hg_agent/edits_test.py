#!/usr/bin/env python3
"""Fixing a typo in an approved note doesn't re-run the model; changing what it says does.

Runs the real app (PATCH, as the editor sends it on close) against the real
agent (_process_one), on one temp database.

    python edits_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, time, sqlite3, tempfile, importlib.util, logging, filecmp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))


def section(t): print(f"\n{Y}▸ {t}{X}")


from memos_daemon.edits import is_cosmetic_edit as cosmetic

section("What counts as cosmetic")
CASES = [
    ("Call Ravi tommorow about the lease.", "Call Ravi tomorrow about the lease.", True, "a misspelling fixed"),
    ("Call Ravi tomorrow about the lease", "Call Ravi tomorrow about the lease.", True, "a full stop added"),
    ("call ravi tomorrow", "Call Ravi tomorrow", True, "capitals"),
    ("Buy milk,eggs and bread", "Buy milk, eggs and bread", True, "spacing after a comma"),
    ("Recieve the parcel and sepearte the bills", "Receive the parcel and separate the bills", True, "two misspellings"),
    ("I will attend the meeting", "I will not attend the meeting", False, "a word added (meaning flips)"),
    ("I will not attend the meeting", "I will attend the meeting", False, "a word removed"),
    ("Pay rent on the 5th", "Pay rent on the 6th", False, "a date changed"),
    ("Meeting at 3pm", "Meeting at 4pm", False, "a time changed"),
    ("Transfer 5000 to Anil", "Transfer 50000 to Anil", False, "an amount changed"),
    ("Buy milk", "Buy milk\nBuy eggs", False, "a line added"),
    ("- [ ] call bank\n- [ ] pay rent", "- [x] call bank\n- [ ] pay rent", False, "a box ticked"),
    ("- [x] call bank\n- [ ] pay rent", "- [ ] call bank\n- [x] pay rent", False, "which box is ticked moved (same words)"),
    ("Call Ravi about the lease", "Call Suresh about the lease", False, "a different name"),
    ("Book the cab", "Book the bus", False, "a different word of the same length"),
    ("Meet Ravi at the bank branch near the station to sign the home loan papers and collect the cheque book",
     "Meet Anil at the bank branch near the station to sign the home loan papers and collect the cheque book",
     False, "one name swapped in a long note (the text is still 97% alike)"),
    ("a b c d e f g h", "a1 b c d e f g h", False, "digits introduced"),
    ("Same text", "Same text", False, "no change is not an edit"),
    ("రేపు రవికి ఫోన్ చేయాలి", "రేపు రవికి ఫోన్ చేయాలి.", True, "Telugu: a full stop added"),
    ("రేపు రవికి ఫోన్ చేయాలి", "రేపు రవికి ఫోన్ చేయకూడదు", False, "Telugu: the verb changed"),
    ("fix teh tpyo adn teh nxet oen", "fix the typo and the next one", False, "too many words respelled at once"),
]
for a, b, want, label in CASES:
    check(f"{label}: {'cosmetic' if want else 're-enrich'}", cosmetic(a, b) is want, f"{a!r} → {b!r}")

section("The app and the agent use one definition")
check("hg_ui/server/edits.py and memos_daemon/edits.py are identical",
      filecmp.cmp(os.path.join(HERE, "memos_daemon", "edits.py"),
                  os.path.join(HERE, "..", "hg_ui", "server", "edits.py"), shallow=False))

PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — end-to-end part skipped")
    print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}"); sys.exit(1 if _bad else 0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "e.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
pwa.init_db()
cl = pwa.app.test_client()
from memos_daemon import qs_client as qc
from memos_daemon.daemon import MemosDaemon
from memos_daemon.state import StateStore
from memos_daemon.anchor import content_hash
from memos_daemon.edits import baseline

db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row
client = qc.QuicksilverClient(dbp)


def status(nid): return db.execute("SELECT status FROM note_state WHERE note_id=?", (nid,)).fetchone()[0]


def approved_note(nid, body):
    """A note the model has read and the person has approved."""
    db.execute("INSERT INTO notes (id, body) VALUES (?, ?)", (nid, body))
    db.execute("INSERT INTO note_state (note_id, status) VALUES (?, 'raw')", (nid,)); db.commit()
    client.write_enrichment(nid, {"title": "t", "summary": "s", "tags": [], "action_items": []}, "pending")
    time.sleep(0.01)
    r = cl.patch(f"/api/notes/{nid}", json={"status": "approved"}); assert r.status_code == 200, r.data
    time.sleep(0.01)


def close_editor(nid, body):
    """What the editor sends on close: the text, committed."""
    return cl.patch(f"/api/notes/{nid}", json={"body": body, "commit": True})


class Agent:
    """The real _process_one, with the model, calendar and dashboards replaced by recorders."""
    def __init__(self):
        self.cfg = {"todo_enabled": False, "thermal_enabled": False, "dashboard_enabled": False,
                    "connections_enabled": False, "reenrich_similarity_threshold": 0.90}
        self.state = StateStore(os.path.join(tmp, "state.json"))
        self.memos = client; self._backend = "quicksilver"
        self.model_runs, self.indexed = [], []

    def _still_typing(self, *a): return False
    def _user_prefs(self): return {"enrich_min_words": 0}
    def _release_force(self, *a): pass
    def _create_calendar_from_db(self, *a, **k): pass
    def _index_quietly(self, nid): self.indexed.append(nid)
    def _refresh_dashboards(self): pass
    def _handle(self, action, note): self.model_runs.append((note["name"], action)); return True
    _process_one = MemosDaemon._process_one
    _cosmetic_edit = MemosDaemon._cosmetic_edit
    _relock_if_cosmetic = MemosDaemon._relock_if_cosmetic


def agent_for(nid):
    a = Agent()
    a.state.set(nid, status="approved", hash=content_hash(db.execute("SELECT body FROM notes WHERE id=?", (nid,)).fetchone()[0]))
    return a


section("A typo fixed in an approved note")
approved_note("t1", "Call Ravi tommorow about the lease renewal and the deposit.")
r = close_editor("t1", "Call Ravi tomorrow about the lease renewal and the deposit.")
check("the save lands", r.status_code == 200 and "tomorrow" in db.execute("SELECT body FROM notes WHERE id='t1'").fetchone()[0])
check("the note stays approved instead of queueing a model run", status("t1") == "approved", status("t1"))
a = Agent(); a.state.set("t1", status="approved", hash=content_hash("Call Ravi tommorow about the lease renewal and the deposit."))
a._process_one("t1")
check("the agent re-locks it without running the model", a.model_runs == [], str(a.model_runs))
check("…remembers the new text, so it isn't looked at again",
      a.state.get("t1")["hash"] == content_hash("Call Ravi tomorrow about the lease renewal and the deposit."))
check("…and re-indexes it, so a search for the fixed word finds it", a.indexed == ["t1"])

section("A note with a photo or recording")
approved_note("ph1", "Recipt from the hardware store for the drill.")
close_editor("ph1", "Receipt from the hardware store for the drill.")


class WithMedia:
    """The agent reads the note's photo text alongside the body."""
    def get_memo(self, nid):
        m = client.get_memo(nid); m["media_text"] = "BOSCH GSB 500 RE  Rs 2,899  12/03"; return m
    def _db(self): return client._db()


a = Agent(); a.memos = WithMedia()
a.state.set("ph1", status="approved", hash="hash-of-body-plus-photo-text")
a._process_one("ph1")
check("a typo fixed in the text of a note with a photo is still a typo fix (photo text isn't counted as an edit)",
      a.model_runs == [], str(a.model_runs))

section("A change of meaning in an approved note")
approved_note("m1", "Pay the electricity bill on the 5th of the month.")
close_editor("m1", "Pay the electricity bill on the 15th of the month.")
check("a changed date queues the model", status("m1") == "force", status("m1"))
approved_note("m2", "I will attend the society meeting on Sunday.")
close_editor("m2", "I will not attend the society meeting on Sunday.")
check("an added 'not' queues the model", status("m2") == "force", status("m2"))
approved_note("m3", "Buy milk and eggs for the week.")
close_editor("m3", "Buy milk and eggs for the week.\nAlso book the gas cylinder.")
check("a new line queues the model", status("m3") == "force", status("m3"))
a = agent_for("m1"); a.state.set("m1", hash="old"); a._process_one("m1")
check("…and the agent runs it", a.model_runs == [("m1", "reenrich")], str(a.model_runs))

section("Things that must always reach the model")
approved_note("r1", "Renew the car insurence before it lapses.")
close_editor("r1", "Renew the car insurance before it lapses.")
cl.patch("/api/notes/r1", json={"status": "force"})        # Run AI now
check("Run AI now after a typo fix still runs", status("r1") == "force", status("r1"))
a = agent_for("r1"); a.state.set("r1", hash="old"); a._process_one("r1")
check("…the agent runs it", a.model_runs == [("r1", "reenrich")], str(a.model_runs))

db.execute("INSERT INTO notes (id, body) VALUES ('n1', 'Never enriched note about the plumber visit')")
db.execute("INSERT INTO note_state (note_id, status) VALUES ('n1', 'approved')"); db.commit()
close_editor("n1", "Never enriched note about the plumber visit.")
check("a note the model never read has no baseline, so it is enriched", status("n1") == "force" and baseline(db, "n1") is None, status("n1"))

approved_note("s1", "Ask the landlord about the leaking tap in the kitchen.")
close_editor("s1", "Ask the landlord about the leaking tap in the kitchen and the window.")
client.write_enrichment("s1", {"title": "t2", "summary": "s", "tags": [], "action_items": []}, "pending")
time.sleep(0.01)
db.execute("UPDATE note_state SET status='dirty' WHERE note_id='s1'"); db.commit()
close_editor("s1", "Ask the landlord about the leaking tap in the kitchen and the windw.")
check("once the model has read a newer version, the old baseline is not used", status("s1") == "force", status("s1"))

section("Background")
approved_note("p1", "Collect the dry cleaning on Satruday morning.")
check("a plain autosave still just marks the note as being edited",
      cl.patch("/api/notes/p1", json={"body": "Collect the dry cleaning on Saturday morning."}).status_code == 200
      and status("p1") == "dirty", status("p1"))
close_editor("p1", "Collect the dry cleaning on Saturday morning.")
check("…and the close that follows is still recognised as a typo fix", status("p1") == "approved", status("p1"))

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
