#!/usr/bin/env python3
"""Changed your mind (evolve.py), the dashboard's thought (daybrief.py), theme offers, whole Telugu
words, moving to Medha's embedding model, and background work that waits for Medha.

    python evolve_test.py
"""
import hashlib, importlib.util, json, logging, os, sqlite3, sys, tempfile
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
P = F = 0
def check(m, c, d=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(d)[:220]}" if d != "" else ""))

from memos_daemon import about, correlation, daybrief, evolve, insights
from memos_daemon.util import words

print("▸ Words are whole in every script")
check("Telugu words are not split at vowel signs", words("పాదరసం యాప్ పెండింగ్") == ["పాదరసం", "యాప్", "పెండింగ్"], words("పాదరసం యాప్ పెండింగ్"))
check("English, digits and Hindi as before", words("Form-35, at RTA! नमस्ते") == ["form", "35", "at", "rta", "नमस्ते"], words("Form-35, at RTA! नमस्ते"))
check("related notes compare whole Telugu words", "ధ్యానం" in correlation.tokenize("ఉదయం ధ్యానం"))
check("two different Telugu notes are not duplicates", not insights.is_duplicate("మనసు తేలికగా ఉంది నడక తరువాత", "మామిడి తోటలో నీళ్ళు కాలువ తేనె తీసుకురా"))
aka, _ = about.parse('{"aka": ["ఉదయం నడక", "meditation"], "expansions": {}}', "ధ్యానం చేశాను")
check("a Telugu search phrase counts as two words, so it is kept", "ఉదయం నడక" in aka, aka)

print("\n▸ Dates are the person's own")
import time
_tz = os.environ.get("TZ"); os.environ["TZ"] = "Asia/Kolkata"; time.tzset()
from memos_daemon.engine import _ask_date
from memos_daemon.util import local_day
LATE = "2026-12-24T19:30:00.000Z"                        # 1 in the morning on the 25th, in India
n1 = lambda i, at: {"id": i, "title": "", "body": "a few words here", "at": at}
check("a note written after midnight is dated that day for the model, everywhere", local_day(LATE) == "2026-12-25" and _ask_date(LATE) == " (25 Dec 2026)"
      and "NEW (2026-12-25)" in evolve.build_prompt(n1("a", "2025-01-01T06:00:00Z"), n1("b", LATE))
      and "(2026-12-25)" in daybrief.build_prompt({"recent": [{"created_at": LATE, "body": "x y z", "t": "", "s": ""}], "older": []}))
check("a plain day, or no date, is left as it is", local_day("2026-12-24") == "2026-12-24" and local_day(None) == "" and _ask_date("") == "" and local_day("soon") == "soon")
os.environ.pop("TZ") if _tz is None else os.environ.__setitem__("TZ", _tz); time.tzset()

print("\n▸ What counts as a change")
OLD = {"id": "o", "title": "Keeping the Duster", "body": "Decided to keep the Duster for two more years. Service due in March.", "at": "2025-12-09T10:00:00.000Z"}
NEW = {"id": "n", "title": "Selling the Duster", "body": "Selling the Duster in January and looking at an EV. Ask Spinny for quotes.", "at": "2026-12-23T10:00:00.000Z"}
R = lambda **k: json.dumps({"changed": True, "topic": "the Duster", "before": "keep the Duster for two more years", "after": "selling the Duster in January", **k})
f = evolve.parse(R(), OLD, NEW)
check("a real reversal is kept, in both notes' words", f and f["before"].startswith("Keep the Duster") and f["after"].startswith("Selling the Duster"), f)
check("chatter around the JSON is fine", evolve.parse("Sure:\n" + R() + "\nDone", OLD, NEW) is not None)
check("'nothing changed' is nothing", evolve.parse('{"changed": false}', OLD, NEW) is None and evolve.parse("no", OLD, NEW) is None)
check("a 'before' the old note never said is refused", evolve.parse(R(before="buy a Creta next summer from the showroom"), OLD, NEW) is None)
check("an 'after' the new note never said is refused", evolve.parse(R(after="keep driving the scooter to the office"), OLD, NEW) is None)
check("a number that isn't in the note is refused", evolve.parse(R(after="selling the Duster in January for 450000"), OLD, NEW) is None)
check("the same thing said twice is not a change", evolve.parse(R(before="the Duster in March", after="Duster"), OLD, NEW) is None)
check("something the old note already said is not a change", evolve.parse(R(after="Duster years"), OLD, {**NEW, "body": NEW["body"] + " years"}) is None)
TO = {"id": "a", "title": "", "body": "కారు ఇంకా రెండేళ్ళు ఉంచాలని నిర్ణయించాను", "at": "2025-01-01T00:00:00.000Z"}
TN = {"id": "b", "title": "", "body": "కారు జనవరిలో అమ్మేస్తున్నాను కొత్తది చూస్తున్నాను", "at": "2026-01-01T00:00:00.000Z"}
check("it works in Telugu", evolve.parse(json.dumps({"changed": True, "topic": "కారు", "before": "కారు రెండేళ్ళు ఉంచాలి", "after": "కారు జనవరిలో అమ్మేస్తున్నాను"}, ensure_ascii=False), TO, TN) is not None)


print("\n▸ Both must be about the same thing")
EX = {"id": "x", "title": "Exide warranty", "body": "Exide battery registered for a paperless warranty, card kept in the car file", "at": "2026-08-23T00:00:00.000Z"}
AM = {"id": "y", "title": "Payment due", "body": "Payment on the Amex card ending 1006 is due", "at": "2026-12-23T00:00:00.000Z"}
bad = json.dumps({"changed": True, "topic": "Payment due", "before": "Exide battery registered for a paperless warranty", "after": "Payment on the Amex card ending 1006 is due"})
check("a warranty and a card bill are not a change of mind, whatever the model says", evolve.parse(bad, EX, AM) is None)
check("…also when the search model links the two notes: both are in English", evolve.parse(bad, EX, AM, True) is None)
same = evolve.same_subject
check("words any two sentences share don't count: days, amounts, 'payment', 'booked'",
      not same("carnatic classes on Saturday", "Saturday brunch with the team") and not same("wake up at 5 for meditation", "meeting with Rajesh at 5")
      and not same("Electricity payment due in January", "Amex payment due in January") and not same("ఇల్లు శుభ్రం చేయాలి", "బిల్లు కట్టాలి"))
check("the thing itself does", same("offsite on 12 March", "offsite moved to 26 March") and same("ఉదయం ఐదుకి నడక", "నడక సాయంత్రానికి మార్చాను"))
check("a Telugu and an English sentence have no word in common: the notes must be linked", not same("కారు ఇంకా రెండేళ్ళు ఉంచాలి", "selling the car in January") and same("కారు ఇంకా రెండేళ్ళు ఉంచాలి", "selling the car in January", True))

print("\n▸ Whose words they are")
for t in ("Your Exide Battery is registered for a Paperless Warranty", "Payment on your Amex Card ending 1006 is due", "Dear Customer, bill of Rs 840 generated. I agree to nothing.",
          "Thank you for shopping with us, the parcel has left the warehouse", "మీ కరెంటు బిల్లు గడువు జనవరి 5"):
    check(f"a message: {t[:44]}", evolve.received(t))
for t in ("Decided to keep the Duster for two more years", "I told Ravi: your plan is fine, go on", "నాకు మీ పుస్తకం నచ్చింది", "Exide battery replaced, 5500, warranty 4 years",
          "Offsite plan. " + "Day one is planning and day two is a long walk by the lake. " * 6 + "Bring your own towels.", "See https://shop.example/your/order for the Duster parts"):
    check(f"the person's own: {t[:44]}", not evolve.received(t))

PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA): print("hg_ui not found — skipped"); sys.exit(1 if F else 0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "n.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA); pwa = importlib.util.module_from_spec(spec)
sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa); pwa.init_db()
from memos_daemon.config import DEFAULT_CONFIG
from memos_daemon.daemon import MemosDaemon
from memos_daemon.embeddings import MedhaEmbedder
cfg = dict(DEFAULT_CONFIG); cfg.update(db_path=dbp, backend="quicksilver", state_file=os.path.join(tmp, "st.json"),
    pending_writes_file=os.path.join(tmp, "pw"), todo_file=os.path.join(tmp, "td.json"), thermal_enabled=False, embed_model="",
    engine="auto", model_path="", calendar_enabled=False, dashboard_enabled=False, connections_enabled=False, todo_enabled=False)
logging.disable(logging.CRITICAL); d = MemosDaemon(cfg); logging.disable(logging.NOTSET); d.running = True
db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row
now = datetime.now(timezone.utc); iso = lambda days: (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
def mk(nid, body, days, title="", tags=(), enriched=True, **kw):
    db.execute("INSERT INTO notes (id, body, created_at, updated_at) VALUES (?,?,?,?)", (nid, body, iso(days), iso(days)))
    for k, v in kw.items(): db.execute(f"UPDATE notes SET {k}=? WHERE id=?", (v, nid))
    if enriched: db.execute("INSERT INTO enrichments (id, note_id, title, summary) VALUES (?,?,?,'')", ("e" + nid, nid, title))
    for t in tags: db.execute("INSERT INTO tags (note_id, tag) VALUES (?,?)", (nid, t))
    db.commit()
class G:
    def __init__(self, *replies): self.r, self.calls = list(replies), []
    def complete(self, prompt, max_tokens=200, system_prompt=None):
        self.calls.append((prompt, system_prompt)); return self.r[min(len(self.calls), len(self.r)) - 1] if self.r else ""

print("\n▸ Which notes are compared")
mk("old", OLD["body"], 380, OLD["title"], ["car"]); mk("new", NEW["body"], 1, NEW["title"], ["car"])
mk("far", "Pesarattu: soak green gram overnight and grind with ginger", 200, "Pesarattu", ["car"])
mk("same", "Duster service estimate from the workshop, January slot", 1, "Duster service", ["car"])
mk("prot", "Decided to keep the Duster, private reasons", 300, "Duster private", ["car"], protected=1)
c = evolve.candidates(db, now, 10); pairs = {(o["id"], n["id"]) for o, n, _ in c}
check("a new note is compared with the older note on the same subject", ("old", "new") in pairs, pairs)
check("not with an unrelated note, one from the same day, or a protected one", not any(o in ("far", "same", "prot") for o, _ in pairs), pairs)
d.gemma = G(R(), '{"changed": false}')
n = d._changes_batch(limit=4)
rows = {(r["old_id"], r["new_id"]): r for r in db.execute("SELECT * FROM note_changes")}
check("the change is stored with what each note said", rows[("old", "new")]["status"] == "pending" and "January" in rows[("old", "new")]["after_text"], dict(rows[("old", "new")]))
check("the model was asked the narrow question, with both dates", d.gemma.calls[0][1] == evolve.PROMPT and "OLD (20" in d.gemma.calls[0][0] and "NEW (20" in d.gemma.calls[0][0])
k = len(d.gemma.calls); d._changes_batch(limit=4)
check("a pair is compared once, change or not", len(d.gemma.calls) == k and any(r["status"] == "none" for r in rows.values()), [r["status"] for r in rows.values()])
db.execute("UPDATE notes SET body=body||' Or maybe in February.' WHERE id='new'"); db.commit()
check("editing the note compares it again", ("old", "new") in {(o["id"], x["id"]) for o, x, _ in evolve.candidates(db, now, 10)})
db.execute("UPDATE note_changes SET status='dismissed' WHERE new_id='new'"); db.commit()
check("…unless the person has already answered", ("old", "new") not in {(o["id"], x["id"]) for o, x, _ in evolve.candidates(db, now, 10)})

print("\n▸ Kept messages are not compared")
def forget(*ids):
    for i in ids:
        db.execute("DELETE FROM notes WHERE id=?", (i,))
        for t in ("enrichments", "tags"): db.execute(f"DELETE FROM {t} WHERE note_id=?", (i,))
        db.execute("DELETE FROM note_changes WHERE old_id=? OR new_id=?", (i, i)); db.execute("DELETE FROM relationships WHERE note_id_a=? OR note_id_b=?", (i, i))
    db.commit()
c0 = lambda **k: {(o["id"], x["id"]) for o, x, _ in evolve.candidates(db, now, 50, **k)}
mk("m_old", "Your Duster insurance is due on 5 August, renew the Duster policy", 120, "Duster insurance due", ["car"]); mk("m_new", "Your Duster insurance is renewed for the Duster policy year", 1, "Duster insurance renewed", ["car"])
check("neither as the older nor as the newer note", not any("m_old" in p or "m_new" in p for p in c0()), c0())
mk("s_new", "Selling price for the Duster on Spinny is 4 lakhs", 2, "Duster price", ["car"])
check("(a note like this is compared)", any(n == "s_new" for _, n in c0()), c0())
db.execute("CREATE TABLE IF NOT EXISTS saved_captures (fp TEXT PRIMARY KEY, note_id TEXT, decision TEXT)")
cols = {r[1] for r in db.execute("PRAGMA table_info(saved_captures)")}
extra = {k: v for k, v in (("origin", ""), ("title", ""), ("body", "")) if k in cols}
def saved(fp, nid, how): db.execute(f"INSERT OR REPLACE INTO saved_captures (fp, note_id, decision{''.join(', '+k for k in extra)}) VALUES (?,?,?{',?'*len(extra)})", (fp, nid, how, *extra.values())); db.commit()
saved("f1", "s_new", "append"); check("a note a message was only added to is still the person's", any(n == "s_new" for _, n in c0()))
saved("f1", "s_new", "note"); check("one made from a save, a text or a share is not", not any(n == "s_new" for _, n in c0()), c0())
db.execute("DELETE FROM saved_captures"); forget("m_old", "m_new", "s_new")

print("\n▸ Across the two languages, and on the search model's own scale")
mk("te_old", "ఇల్లు రెండేళ్ళు అద్దెకు ఇవ్వాలని నిర్ణయించాను", 200, "ఇల్లు అద్దెకు"); mk("en_new", "Selling the house, spoke to the broker today", 1, "House sale")
rel_ = lambda s: (db.execute("INSERT OR REPLACE INTO relationships (note_id_a, note_id_b, score) VALUES ('en_new','te_old',?)", (s,)), db.commit())
rel_(0.40)
check("a Telugu note linked to an English one is compared when the model reads both", ("te_old", "en_new") in c0(min_rel=0.36, across=True))
check("…not with a model that doesn't, and not below its cut-off", ("te_old", "en_new") not in c0(min_rel=0.36) and ("te_old", "en_new") not in c0(min_rel=0.45, across=True))
from memos_daemon import embed_models as em, embeddings as E
class Emb:
    tag, dim, profile = em.E5 + "/c1", 384, E.profile_for(em.E5 + "/c1")
    def available(self): return False
d.embedder = Emb(); d.gemma = G(json.dumps({"changed": True, "topic": "house", "before": "ఇల్లు రెండేళ్ళు అద్దెకు ఇవ్వాలని", "after": "Selling the house"}, ensure_ascii=False))
while d._changes_batch(limit=9): pass
got = db.execute("SELECT status FROM note_changes WHERE old_id='te_old' AND new_id='en_new'").fetchone()
check("the agent uses its model's cut-off (0.36, not 0.45) and keeps the change", got and got[0] == "pending", got and tuple(got))

print("\n▸ Questions asked before the checks were this strict")
mk("ex", "Your Exide Battery is registered for a Paperless Warranty", 124, "Exide warranty", ["home"]); mk("am", "Payment on your Amex Card ending 1006 is due", 2, "Payment due", ["home"])
mk("g1", "Joining the gym at Kukatpally from June", 150, "Gym"); mk("g2", "Cancelled the gym, walking in the park", 2, "No gym"); mk("w1", "Carnatic classes every week from Saturday", 90, "Carnatic")
put = lambda o, n, b, a, st="pending": (db.execute("INSERT OR REPLACE INTO note_changes (old_id, new_id, topic, before_text, after_text, status) VALUES (?,?,?,?,?,?)", (o, n, "t", b, a, st)), db.commit())
put("ex", "am", "Your Exide Battery is registered for a Paperless Warranty", "Payment on your Amex Card ending 1006 is due")
put("g1", "g2", "Joining the gym at Kukatpally", "Cancelled the gym"); put("w1", "g2", "Carnatic classes every week", "Walking in the park")
put("w1", "am", "Carnatic classes every week", "Payment on your Amex Card", "ok")
st_ = lambda o, n: db.execute("SELECT status FROM note_changes WHERE old_id=? AND new_id=?", (o, n)).fetchone()[0]
class Off(G):
    def background_ok(self): return False
d._changes_rechecked = False; d.gemma = Off("x"); d._changes_batch()
check("the warranty and the card bill are withdrawn, and so are two different things", st_("ex", "am") == "none" and st_("w1", "g2") == "none")
check("a real one keeps waiting, in one language or across two", st_("g1", "g2") == "pending" and st_("te_old", "en_new") == "pending")
check("one the person answered is never touched", st_("w1", "am") == "ok")
check("it needs no model, so it doesn't wait for Medha", not d.gemma.calls)
put("w1", "g2", "Carnatic classes every week", "Walking in the park"); d._changes_batch()
check("once a run is enough: new ones pass the same checks before they are asked", st_("w1", "g2") == "pending")
forget("ex", "am", "g1", "g2", "w1", "te_old", "en_new")
d.embedder = None

print("\n▸ It doesn't keep looking when there is nothing new")
d.gemma = G('{"changed": false}')
while d._changes_batch(limit=4): pass
seen = []; real = evolve.candidates
evolve.candidates = lambda *a, **k: (seen.append(1), real(*a, **k))[1]
for _ in range(3): d._changes_batch()
check("every pair done: the notes aren't read again each minute", not seen, len(seen))
mk("idle", "Sold the Duster to Spinny today", 0, "Duster sold", ["car"]); d._changes_batch(limit=1)
check("…until a new note arrives", len(seen) == 1, len(seen))
while d._changes_batch(limit=4): pass
seen.clear(); db.execute("UPDATE notes SET body=body||' for a good price' WHERE id='idle'"); db.commit(); d._changes_batch(limit=1)
check("…or one is edited", len(seen) == 1, len(seen))
evolve.candidates = real
db.execute("DELETE FROM notes WHERE id='idle'"); db.commit()

print("\n▸ Background work waits for Medha")
class Down(G):
    def background_ok(self): return False
mk("new2", "Moving the Duster sale to March, after the service", 0, "Duster sale moved", ["car"])
d.gemma = Down(R())
check("with Medha down nothing is compared (it would load the 3 GB model for hours)", d._changes_batch() == 0 and d._about_batch() == 0 and not d.gemma.calls)
d.gemma = G(""); [d._changes_batch(limit=1) for _ in range(3)]
check("a model that doesn't answer is tried three times, then let go", len(d.gemma.calls) == 3 and db.execute("SELECT COUNT(*) FROM note_changes WHERE new_id='new2'").fetchone()[0] == 1, len(d.gemma.calls))
from memos_daemon.auto_engine import AutoEngine
a = AutoEngine.__new__(AutoEngine); a._medha_usable = lambda force=False: False
b_ = AutoEngine.__new__(AutoEngine); b_._medha_usable = lambda force=False: True
check("the engine says so itself", a.background_ok() is False and b_.background_ok() is True)

print("\n▸ The thought")
g = daybrief.gather(db, now); m = daybrief.build_prompt(g)
check("it reads recent notes and close older ones, with dates", "Selling the Duster" in m and local_day(iso(1)) in m)
db.execute("INSERT INTO relationships (note_id_a, note_id_b, score) VALUES ('new','old',0.8)"); db.commit()
check("…including the older note a recent one relates to", "Keeping the Duster" in daybrief.build_prompt(daybrief.gather(db, now)))
m = daybrief.build_prompt(daybrief.gather(db, now))
ok = daybrief.parse("THOUGHT: You planned to keep the Duster for two more years, and now you are selling it in January.\nASK: Why did I decide to keep the Duster?", m)
check("a thought made of their notes is kept, with its question", ok["thought"].startswith("You planned") and ok["ask"].endswith("?"), ok)
for bad, why in (("THOUGHT: Here is your brief for today, focusing on the Duster and payments.", "a greeting"),
                 ("THOUGHT: You will sell the Duster in January for 450000 rupees to Spinny.", "a number the notes don't have"),
                 ("THOUGHT: Remember that every journey begins with small steps toward balance.", "nothing of theirs"),
                 ("Just some text about the Duster", "no THOUGHT line")):
    check(f"refused: {why}", daybrief.parse(bad, m)["thought"] == "", daybrief.parse(bad, m))
check("a question about something they never wrote is refused", daybrief.parse("ASK: What is quantum gravity?", m)["ask"] == "")
S = lambda k: json.loads((db.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone() or ["null"])[0])
db.execute("INSERT INTO settings (key,value) VALUES ('brief_refresh_requested','1') ON CONFLICT(key) DO UPDATE SET value='1'"); db.commit()
d.gemma = G("THOUGHT: You planned to keep the Duster for two more years, and now you are selling it in January.\nASK: What did I decide about the Duster?")
d._maybe_daily_brief(); b = S("daily_brief")
check("asked for, it is written and stored with the notes it read", b["v"] == 2 and b["thought"] and "new" in b["notes"] and S("brief_refresh_requested") == 0, b)
stamp = lambda: db.execute("SELECT updated_at FROM settings WHERE key='daily_brief'").fetchone()[0]
db.execute("UPDATE settings SET updated_at='2026-01-01T00:00:00.000Z' WHERE key='daily_brief'"); db.commit()
d._store_brief(d.memos._db(), None)
check("when a new thought is refused the old one stays, with its own age (it was shown as written just now)", S("daily_brief")["thought"] == b["thought"]
      and S("daily_brief")["ts"] >= b["ts"] and stamp() == "2026-01-01T00:00:00.000Z", stamp())
db.execute("UPDATE settings SET value='1' WHERE key='brief_refresh_requested'"); db.commit()
d.gemma = G("THOUGHT: Here is your brief."); d._maybe_daily_brief()
check("asked for and refused: it says it wasn't sure instead of showing filler", S("daily_brief")["thought"] == "" and S("daily_brief")["why"] == "unsure", S("daily_brief"))

print("\n▸ Themes")
for i in range(5): mk(f"r{i}", f"RTA visit number {i}: fitness slot and papers", i, f"RTA {i}", ["rta"])
for i in range(4): mk(f"g{i}", f"GCP cost review number {i}", i, f"GCP {i}", ["gcp"])
for i in range(6): mk(f"y{i}", f"An old thought {i} on yoga", 7.6, f"Yoga {i}", ["yoga"])
d._maybe_consolidation()
check("a tag with four or more notes this week is offered", S("consolidation_offer")["tag"] == "rta" and S("consolidation_offer")["note_count"] == 5, S("consolidation_offer"))
db.execute("DELETE FROM settings WHERE key='consolidation_offer'")
db.execute("INSERT INTO settings (key,value) VALUES ('consolidation_answered',?)", (json.dumps({"rta": iso(0)}),)); db.commit()
d._maybe_consolidation()
check("an answered theme is not offered again a minute later; the next one is", (S("consolidation_offer") or {}).get("tag") == "gcp", S("consolidation_offer"))
db.execute("DELETE FROM settings WHERE key='consolidation_offer'")
db.execute("UPDATE settings SET value=? WHERE key='consolidation_answered'", (json.dumps({"rta": iso(0), "gcp": iso(0), "car": iso(0)}),)); db.commit()
d._maybe_consolidation()
check("notes from over a week ago don't count as this week", S("consolidation_offer") is None, S("consolidation_offer"))

print("\n▸ Moving to Medha's embedding model")
class Local:
    tag, dim, ok, profile = "all-MiniLM-L6-v2", 4, True, {}
    def available(self): return True
    def encode(self, t, kind="passage"): h = hashlib.sha256(t.encode()).digest(); return [x / 255 for x in h[:4]]
class M(MedhaEmbedder):
    up = True
    def available(self): self._ensure(); return self.up
    def _ensure(self): self.ok, self.tag, self._dim = True, "medha:embeddinggemma", 8
    def encode(self, t, kind="passage"): return [0.5] * 8
d.embedder = Local(); d.memos.embedder = d.embedder; d._emb_next = 0; d._start_embed_sidecar = lambda: None
d._medha_embedder = lambda: M("http://x")
H = d.UPGRADE_AFTER_S
check("not on the first answer", d._maybe_upgrade_embedder(1000) is False and isinstance(d.embedder, Local))
check("not checked again for a quarter of an hour", d._maybe_upgrade_embedder(1010) is False)
M.up = False; d._maybe_upgrade_embedder(1000 + 1000); M.up = True
d._maybe_upgrade_embedder(1000 + 2000)
check("a drop in between starts the hour again", d._maybe_upgrade_embedder(1000 + H + 10) is False)
check("after a steady hour, search moves to Medha and says so to the app", d._maybe_upgrade_embedder(1000 + 2000 + H + 1000) is True
      and isinstance(d.embedder, M) and S("embed_active")["model"].startswith("medha:"), S("embed_active"))
check("and it stays there", d._maybe_upgrade_embedder(10 ** 7) is False)
M.up = False
class Off(MedhaEmbedder):
    def _ensure(self): self.ok = False
d.embedder = Off("http://x"); check("Medha not up yet is 'waiting', so the index keeps its record and nothing is re-embedded", d._waiting_for_medha() is True)
d.embedder.disable("crashed"); check("…but a model switched off is not waited for", d._waiting_for_medha() is False)
M.up = True
d.embedder = Local(); d._emb_next = 0; d.cfg["embed_provider"] = "local"
check("a person who chose the built-in model keeps it", d._maybe_upgrade_embedder(10 ** 8) is False)

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
