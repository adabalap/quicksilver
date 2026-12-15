#!/usr/bin/env python3
"""Related-note links: the agent keeps its set of notes current by reading only what changed.

The cache used to be thrown away every 120 s, and approving a note threw it away
at once, so nearly every enrichment re-read and re-decoded every note. Now an
expired cache syncs (changed notes re-read, deleted ones dropped) and gives
the same links as a full rebuild.

    python corpus_sync_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, time, math, hashlib, re, sqlite3, tempfile, importlib.util, logging
from unittest.mock import patch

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


PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — skipped"); sys.exit(0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "c.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
pwa.init_db()
cl = pwa.app.test_client()
from memos_daemon import qs_client as qc
from memos_daemon.parts.corpus import CorpusMixin
from memos_daemon.embeddings import encode_embedding
from memos_daemon.daemon import MemosDaemon

DIM = 64


class Embedder:
    """Deterministic bag-of-words vectors; counts every model run."""
    tag = "test-embed"
    def __init__(self): self.runs = 0
    def available(self): return True
    def encode(self, text):
        self.runs += 1; return vec(text)


def vec(text):
    v = [0.0] * DIM
    for w in re.findall(r"\w+", text.lower()):
        if len(w) > 2: v[int(hashlib.md5(w.encode()).hexdigest()[:6], 16) % DIM] += 1
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]


TOPICS = ["hampi trip temple boulders", "home loan emi bank papers", "kids school fees term",
          "car service insurance renewal", "grocery list rice dal oil", "photography lens tripod sunrise",
          "telugu poem chandas meter", "office quarterly review slides", "plumber kitchen tap leak",
          "garden roses compost watering"]
db = sqlite3.connect(dbp); db.row_factory = sqlite3.Row
N = 400
for i in range(N):
    body = f"{TOPICS[i % len(TOPICS)]} note number {i} with a few more words"
    db.execute("INSERT INTO notes (id, body, embedding, embed_model) VALUES (?,?,?,?)",
               (f"n{i:03d}", body, encode_embedding(vec(body)), Embedder.tag))
db.commit()


class Agent(CorpusMixin):
    _backend = "quicksilver"
    def __init__(self, **cfg):
        self.cfg = {"correlation_cache_seconds": 120, "correlation_corpus_size": 2000, "page_size": 50, **cfg}
        self.embedder = Embedder()
        self.memos = qc.QuicksilverClient(dbp)
        class St: dashboard_id = connections_id = todo_id = ""
        self.state = St()


CLOCK = [1000.0]
def at(t):
    CLOCK[0] = t
    return patch("time.monotonic", lambda: CLOCK[0])


def links(corpus, nm):
    return [(n, round(s, 6)) for n, _t, s in corpus.related(nm, top_n=5, threshold=0.2)]


section("First build")
a = Agent()
with at(1000):
    t0 = time.perf_counter(); c = a._build_corpus(); full_s = time.perf_counter() - t0
check(f"all {N} notes are in, using their stored vectors (no model runs)", len(c) == N and a.embedder.runs == 0,
      f"{len(c)} notes, {a.embedder.runs} runs")

section("Changes made in the app, then the cache expires")
time.sleep(0.01)
cl.patch("/api/notes/n005", json={"body": "kitchen tap leak plumber called twice, washer replaced"})
cl.delete("/api/notes/n007")
r = cl.post("/api/notes", json={"body": "new note about the hampi trip boulders and the temple at sunrise"})
new_id = r.get_json()["id"]
cl.patch("/api/notes/n009", json={"body": "ok"})          # too short to correlate now
with at(1000 + 300):
    t0 = time.perf_counter(); c2 = a._build_corpus(); sync_s = time.perf_counter() - t0
check("past correlation_cache_seconds it syncs instead of rebuilding", getattr(a, "_corpus_builds", 0) == 1 and getattr(a, "_corpus_syncs", 0) == 1,
      f"builds={getattr(a, '_corpus_builds', 0)} syncs={getattr(a, '_corpus_syncs', 0)}")
check("the deleted note is gone", "n007" not in c2.names())
check("the note that became too short is gone", "n009" not in c2.names())
check("the new note is in", new_id in c2.names())
check("the edited note has its new text", "washer" in c2._docs["n005"]["tf"])
check("only the new note needed the model (it has no stored vector yet)", a.embedder.runs == 1, str(a.embedder.runs))

fresh = Agent()
with at(5000):
    f = fresh._build_corpus()
check("the synced set holds exactly the notes a fresh rebuild finds", sorted(c2.names()) == sorted(f.names()),
      str(set(c2.names()) ^ set(f.names())))
same = all(links(c2, nm) == links(f, nm) for nm in [new_id, "n005", "n000", "n123", "n398"])
check("…and gives the same related links", same)
print(f"     full build of {N} notes {full_s*1000:.0f} ms; sync {sync_s*1000:.0f} ms")
check("a sync is much cheaper than a rebuild", sync_s < full_s / 3, f"{sync_s*1000:.0f} ms vs {full_s*1000:.0f} ms")

section("Nothing changed")
with at(1000 + 600):
    a._build_corpus()
check("a sync with nothing to read costs no model run", a.embedder.runs == 1 and a._corpus_builds == 1, str(a.embedder.runs))

section("Backstops")
with at(1000 + 21600 + 1):
    a._build_corpus()
check("after correlation_cache_max_seconds it rebuilds from scratch", a._corpus_builds == 2, str(a._corpus_builds))
small = Agent(correlation_corpus_size=50)
with at(1000): small._build_corpus()
with at(1300): small._build_corpus()
check("when the size limit left notes out, it rebuilds rather than syncs", small._corpus_builds == 2 and not getattr(small, "_corpus_syncs", 0),
      f"builds={small._corpus_builds}")
mem = Agent(); mem._backend = "memos"
with at(1000): mem._build_corpus()
with at(1300): mem._build_corpus()
check("the old Memos backend keeps the old behaviour (rebuild on expiry)", mem._corpus_builds == 2)

section("Approving a note keeps the cache")


class Approver(Agent):
    _handle = MemosDaemon._handle
    def __init__(self):
        super().__init__()
        from memos_daemon.state import StateStore
        self.state = StateStore(os.path.join(tmp, "s.json"))
    def _create_calendar_from_db(self, *a, **k): pass


ap = Approver()
with at(1000): ap._build_corpus()
db.execute("INSERT INTO notes (id, body) VALUES ('ap1', 'approve this note about the car service and insurance')")
db.execute("INSERT INTO note_state (note_id, status) VALUES ('ap1', 'approved')"); db.commit()
ap._handle("approve_qs", {"name": "ap1", "content": "approve this note about the car service and insurance"})
with at(1010): c3 = ap._build_corpus()
check("the approved note is in the corpus at once", "ap1" in c3.names())
check("…without a rebuild", ap._corpus_builds == 1, str(ap._corpus_builds))

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
