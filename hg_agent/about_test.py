#!/usr/bin/env python3
"""Search words for each note (about.py): what the model may teach, what is kept,
where it is stored, and that the background pass behaves (yields, retries, drains).

24 Dec: the agent wrote a title and summary for every note, but search only read
the note's own words, so "fn.php excl cat frm home pg" was never found by
"wordpress category". The agent now also writes other words for the note and
the shorthand it uses; the app searches them.

    python about_test.py
"""
import os, sys, tempfile, importlib.util, sqlite3, logging, hashlib, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
P = F = 0
def check(m, c, d=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {d}" if d else ""))

from memos_daemon import about as ab

print("▸ What the model may teach")
BODY = "fn.php excl cat frm home pg: hover the cat edit link, the URL shows the cat ID. Same in wp admin."
aka, exp = ab.parse('{"aka": ["WordPress", "category ID", "home page", "functions.php", "exclude category"], '
                    '"expansions": {"cat": "category", "wp": "WordPress", "pg": "page", "k8s": "Kubernetes", "excl": "excl"}}',
                    BODY, "Exclude a category")
check("other words are kept", "WordPress" in aka and "home page" in aka, aka)
check("…but not ones the note already says (its title has 'category', its text 'ID')", "category ID" not in aka, aka)
check("shorthand the note uses is kept, with its full form", exp.get("wp") == "WordPress" and exp.get("cat") == "category", exp)
check("shorthand the note never uses is dropped (the model can't invent it)", "k8s" not in exp, exp)
check("an 'expansion' to itself is dropped", "excl" not in exp)
_, e2 = ab.parse('{"aka": [], "expansions": [{"short": "wp", "long": "WordPress"}, ["pg", "page"]]}', BODY)
check("a list of pairs is understood too", e2 == {"wp": "WordPress", "pg": "page"}, e2)
check("a reply that isn't JSON keeps nothing", ab.parse("Sure! Here are some words: WordPress", BODY) == ([], {}))
check("JSON inside chatter is still read", ab.parse('Here: {"aka": ["WordPress"], "expansions": {}} done', BODY)[0] == ["WordPress"])
long = ab.parse(json.dumps({"aka": [f"word{i}" for i in range(20)] + ["a very long phrase of many many words"],
                            "expansions": {}}), BODY)[0]
check("at most six, each one to three words", len(long) == 6 and all(len(a.split()) <= 3 for a in long), long)
check("the hash changes with the title, summary, tags or text",
      len({ab.src_hash("t", "s", ["x"], "b"), ab.src_hash("t2", "s", ["x"], "b"), ab.src_hash("t", "s2", ["x"], "b"),
           ab.src_hash("t", "s", ["y"], "b"), ab.src_hash("t", "s", ["x"], "b2")}) == 5)
txt = ab.compose_text("Exclude a category", "", ["WordPress"], {"wp": "WordPress"})
check("the searchable text has the title, the other words and the full forms", "Exclude a category" in txt
      and "WordPress" in txt and "wp WordPress" in txt, txt)
pr = ab.build_prompt("T", ["web"], "S", "x " * 2000)
check("the prompt is bounded (a long note is cut)", len(pr) < 1700, len(pr))

print("\n▸ Where it is stored")
PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA): print("hg_ui not found — skipped"); sys.exit(0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "n.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA); pwa = importlib.util.module_from_spec(spec)
sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa); pwa.init_db()
from memos_daemon.qs_client import QuicksilverClient
class Emb:
    tag = "fake"; dim = 4
    def __init__(self): self.seen = []
    def available(self): return True
    def encode(self, text, kind="passage"):
        self.seen.append(text); h = hashlib.sha256(text.encode()).digest(); return [b / 255 for b in h[:4]]
qc = QuicksilverClient(dbp); qc.embedder = Emb()
db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row
def mk(nid, body, title=None, summary=None):
    db.execute("INSERT INTO notes (id, body) VALUES (?,?)", (nid, body))
    db.execute("INSERT INTO note_state (note_id,status) VALUES (?, 'approved')", (nid,))
    if title is not None:
        db.execute("INSERT INTO enrichments (id, note_id, title, summary) VALUES (?,?,?,?)", ("e" + nid, nid, title, summary))
    db.commit()
mk("wp", BODY, "Exclude a category", "")
mk("raw", "Not enriched yet")
mk("k8", "k8s: roll a deployment with kubectl rollout", "Rolling a deployment", "")
need = qc.notes_needing_about(10)
check("enriched notes without search words are on the work list; unenriched ones wait", set(need) == {"wp", "k8"}, need)
src = qc.about_source("wp")
h = ab.src_hash(src["title"], src["summary"], src["tags"], src["body"])
qc.write_about("wp", ["WordPress"], {"wp": "WordPress", "cat": "category"},
               ab.compose_text(src["title"], src["summary"], ["WordPress"], {"wp": "WordPress", "cat": "category"}), h, "m")
check("written notes leave the list", qc.notes_needing_about(10) == ["k8"])
rid = db.execute("SELECT id FROM note_aka WHERE note_id='wp'").fetchone()[0]
qc.write_about("wp", ["WordPress", "blog"], {"wp": "WordPress"}, "Exclude a category\nWordPress blog", h, "m")
check("writing again updates in place (same row, so the app's index follows)",
      db.execute("SELECT id, aka FROM note_aka WHERE note_id='wp'").fetchone()[0] == rid
      and db.execute("SELECT COUNT(*) FROM note_aka WHERE note_id='wp'").fetchone()[0] == 1)
hit = db.execute("SELECT a.note_id FROM notes_about_fts f JOIN note_aka a ON a.id=f.rowid WHERE notes_about_fts MATCH 'blog'").fetchall()
check("the app's index sees the new words at once (trigger on update)", [r[0] for r in hit] == ["wp"], hit)
gone = db.execute("SELECT COUNT(*) FROM notes_about_fts WHERE notes_about_fts MATCH 'category'").fetchone()[0]
check("…and forgets the old ones", gone == 1)        # still in the title, once
db.execute("UPDATE notes SET body=body || ' plus a new line' WHERE id='wp'"); db.commit()
check("an edited note goes back on the list", "wp" in qc.notes_needing_about(10))

print("\n▸ The passages carry them")
qc.embedder.seen.clear()
qc.index_note_chunks("wp", force=True)
rows = db.execute("SELECT idx, text FROM note_chunks WHERE note_id='wp' ORDER BY idx").fetchall()
check("every passage is embedded with the note's other words", any("WordPress" in s and "fn.php" in s for s in qc.embedder.seen),
      qc.embedder.seen[:1])
check("plus one passage for the whole note, in the agent's words (idx -1)",
      [r["idx"] for r in rows] == [-1, 0] and "WordPress" in rows[0]["text"], [tuple(r) for r in rows])
check("a note with no summary or words yet gets no extra passage", (qc.index_note_chunks("k8", force=True) or 1)
      and [r[0] for r in db.execute("SELECT idx FROM note_chunks WHERE note_id='k8'")] == [0])
before = db.execute("SELECT body_hash FROM note_chunks WHERE note_id='k8'").fetchone()[0]
qc.write_about("k8", ["Kubernetes"], {"k8s": "Kubernetes"}, "Rolling a deployment\nKubernetes", "x", "m")
check("new words make the note's passages stale (re-indexed)", qc.index_note_chunks("k8") > 0
      and db.execute("SELECT body_hash FROM note_chunks WHERE note_id='k8'").fetchone()[0] != before)

print("\n▸ The background pass")
from memos_daemon.daemon import MemosDaemon
from memos_daemon.config import DEFAULT_CONFIG
cfg = dict(DEFAULT_CONFIG); cfg.update(db_path=dbp, backend="quicksilver", state_file=os.path.join(tmp, "st.json"),
    pending_writes_file=os.path.join(tmp, "pw"), todo_file=os.path.join(tmp, "td.json"), thermal_enabled=False, embed_model="",
    engine="auto", model_path="", calendar_enabled=False, dashboard_enabled=False, connections_enabled=False, todo_enabled=False)
logging.disable(logging.CRITICAL); d = MemosDaemon(cfg); logging.disable(logging.NOTSET)
d.embedder = Emb(); d.memos.embedder = d.embedder; d.running = True
class G:
    def __init__(self, reply): self.reply, self.calls = reply, []
    def complete(self, prompt, max_tokens=200, system_prompt=None):
        self.calls.append((prompt, system_prompt)); return self.reply
mk("m1", "Mtg with Ravi tmrw at 10 about the GCC hiring plan", "Meeting with Ravi", "")
d.gemma = G('{"aka": ["meeting", "hiring"], "expansions": {"mtg": "meeting", "tmrw": "tomorrow"}}')
n = d._about_batch()
row = db.execute("SELECT aka, expansions, text FROM note_aka WHERE note_id='m1'").fetchone()
check("it asks the model with the about-prompt and stores checked words", n >= 1 and d.gemma.calls
      and d.gemma.calls[0][1] == ab.ABOUT_PROMPT and json.loads(row["expansions"]).get("mtg") == "meeting", dict(row) if row else None)
check("…and the work list drains", d.memos.notes_needing_about(10) == [])
check("…and the note is re-indexed with them", any("tomorrow" in s for s in d.embedder.seen))
mk("m2", "Pesarattu: soak green gram overnight", "Pesarattu", "")
d.gemma = G("")
d._about_batch(); d._about_batch()
check("the model not answering leaves the note for later (twice)", "m2" in d.memos.notes_needing_about(10))
d._about_batch()
check("…and after three tries the title alone is kept, so the list drains",
      "m2" not in d.memos.notes_needing_about(10)
      and db.execute("SELECT text FROM note_aka WHERE note_id='m2'").fetchone()[0].startswith("Pesarattu"))
mk("m3", "Another enriched note about solar panels", "Solar panels", "")
import queue
d._q = queue.Queue(); d._q.put("job"); d.gemma = G('{"aka": ["energy"], "expansions": {}}')
check("queued work comes first (the pass yields)", d._about_batch() == 0 and not d.gemma.calls)
d._q = queue.Queue(); d.cfg["about_enabled"] = False
check("it can be turned off", d._about_batch() == 0 and not d.gemma.calls)

print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
