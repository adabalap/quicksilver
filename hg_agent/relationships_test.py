#!/usr/bin/env python3
"""Related-note links after each enrichment: same links, a fraction of the work.

After every enrichment the agent recomputes which notes relate. It used to call
related() once per note (quadratic Python: 3 s of CPU at 800 notes, 12 s at
1600) and then delete and rewrite the whole relationships table (6,800 rows at
1600 notes) with two existence queries per pair. Now: one matrix pass
(related_all) and a diff write.

    python relationships_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, random, sqlite3, tempfile, importlib.util, logging, time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0
def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))
def section(t): print(f"\n{Y}▸ {t}{X}")

from memos_daemon.correlation import Corpus


class Emb:
    tag = "t"
    def available(self): return True
    def encode(self, t): raise RuntimeError("vectors are supplied")


def corpus(seed, n, dim=16):
    rnd = random.Random(seed); c = Corpus(Emb())
    protos = [[rnd.gauss(0, 1) for _ in range(dim)] for _ in range(5)]
    for i in range(n):
        v = [x + rnd.gauss(0, .3) for x in protos[i % 5]]
        if i % 17 == 0: v = list(protos[0])                  # exact ties
        if i == 3: v = [0.0] * dim                            # a note that embedded to zeros
        if i == 4: v = [float("nan")] + [1.0] * (dim - 1)    # a non-finite value
        c.add(f"n{i:03d}", f"t{i}", f"note {i} " + " ".join(rnd.choice("abcdefgh") for _ in range(6)),
              tags=[rnd.choice(["home", "bank", "trip"])], emb=v)
    return c


def same(one, two, eps=1e-6):
    """Equal up to float noise: related() scores the query in float64 against a
    float32 matrix, so its own A->B and B->A differ in the 9th digit."""
    return (len(one) == len(two) and all(abs(x[2] - y[2]) <= eps for x, y in zip(one, two))
            and ([a for a, *_ in one] == [b for b, *_ in two] or sorted(a for a, *_ in one) == sorted(b for b, *_ in two)))


section("related_all gives what related() gives, for every note")
cases = bad = 0
for seed in range(4):
    for n in (2, 7, 60, 300):
        c = corpus(seed, n)
        for kw in [dict(top_n=4, threshold=0.5), dict(top_n=3, threshold=0.2, confirm_band=0.1),
                   dict(top_n=5, threshold=0.6, tag_assist=0.15), dict(top_n=4, threshold=0.4, confirm_band=0.05, tag_assist=0.1)]:
            allr = c.related_all(**kw, block=37)               # small blocks: crosses block edges
            for nm in c.names():
                cases += 1
                if not same(c.related(nm, **kw), allr[nm]): bad += 1
check(f"{cases} note lists across sizes, tag rules, ties, zero and non-finite vectors: none differ", bad == 0, f"{bad} differ")
c = corpus(9, 40)
r = c.related_all(top_n=4, threshold=0.5)
check("nobody is related to themselves", all(nm not in [a for a, *_ in rel] for nm, rel in r.items()))
check("at most top_n each, best first", all(len(rel) <= 4 and [s for *_, s in rel] == sorted([s for *_, s in rel], reverse=True) for rel in r.values()))
lex = Corpus(None)
for i, t in enumerate(["call the plumber about the kitchen tap", "kitchen tap leaking plumber visit",
                       "electricity bill due on the fifth", "pay the electricity bill and meter"]):
    lex.add(f"l{i}", t, t)
check("without vectors (lexical mode) it falls back to related() per note",
      all(lex.related_all(top_n=2, threshold=0.05)[n] == lex.related(n, top_n=2, threshold=0.05) for n in lex.names()))

section("Speed")
big = corpus(1, 1200, dim=64)
t0 = time.process_time(); big.related_all(top_n=4, threshold=0.5); fast = time.process_time() - t0
t0 = time.process_time()
for nm in big.names()[:120]: big.related(nm, top_n=4, threshold=0.5)
slow = (time.process_time() - t0) * 10                       # 120 of 1200, scaled
print(f"     1200 notes: related_all {fast*1000:.0f} ms; related() per note ~{slow*1000:.0f} ms")
check("one pass over 1200 notes is at least 5x cheaper than a related() call per note", fast * 5 < slow, f"{fast:.2f}s vs {slow:.2f}s")

PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — DB part skipped")
    print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}"); sys.exit(1 if _bad else 0)
tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "r.db"); os.environ["QS_DB"] = dbp
spec = importlib.util.spec_from_file_location("pwa_app", PWA)
pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa); pwa.init_db()
from memos_daemon import qs_client as qc
client = qc.QuicksilverClient(dbp)
db = sqlite3.connect(dbp)
for i in range(6):
    db.execute("INSERT INTO notes (id, body) VALUES (?, ?)", (f"r{i}", f"note {i} body text"))
db.commit()
def rows(): return {(a, b): round(s, 6) for a, b, s in db.execute("SELECT note_id_a, note_id_b, score FROM relationships")}

section("Writing the links as a diff")
pairs = [("r0", "r1", 0.9), ("r2", "r1", 0.8), ("r3", "r4", 0.7), ("r0", "ghost", 0.95), ("r5", "r5", 1.0)]
w, g = client.write_relationships(pairs)
check("each pair is stored both ways", rows() == {("r0", "r1"): 0.9, ("r1", "r0"): 0.9, ("r1", "r2"): 0.8, ("r2", "r1"): 0.8,
                                                 ("r3", "r4"): 0.7, ("r4", "r3"): 0.7}, str(rows()))
check("a pair with a missing note, or a note with itself, is skipped", w == 6 and g == 0, f"{w} written, {g} removed")
w, g = client.write_relationships(pairs)
check("the same pairs again write nothing", (w, g) == (0, 0), f"{w} written, {g} removed")
w, g = client.write_relationships([("r0", "r1", 0.91), ("r1", "r2", 0.8), ("r4", "r5", 0.6)])
check("a changed score, a new pair and a vanished pair: only those rows change", (w, g) == (4, 2), f"{w} written, {g} removed")
check("…leaving the table equal to the new set", rows() == {("r0", "r1"): 0.91, ("r1", "r0"): 0.91, ("r1", "r2"): 0.8, ("r2", "r1"): 0.8,
                                                         ("r4", "r5"): 0.6, ("r5", "r4"): 0.6}, str(rows()))
client.write_relationships([("r1", "r0", 0.5), ("r0", "r1", 0.93)])
check("the same pair given twice keeps the higher score", rows().get(("r0", "r1")) == 0.93, str(rows()))

section("The pass after each enrichment")
from memos_daemon.parts.dashboards import DashboardsMixin


class Agent(DashboardsMixin):
    _backend = "quicksilver"
    def __init__(self, c):
        self.cfg = {"related_top_n": 4}; self.memos = client; self._c = c
    def _build_corpus(self, *a, **k): return self._c
    def _index_behind(self): return False
    def _rel_threshold(self): return 0.5
    def _clu_threshold(self): return 0.6


c = Corpus(Emb()); rnd = random.Random(4)
for i in range(6):
    c.add(f"r{i}", f"t{i}", f"note {i} words here", emb=[1.0, 0.1 * i, rnd.random() * 0.05])
calls = []
orig_related = Corpus.related
with patch.object(Corpus, "related", lambda self, *a, **k: (calls.append(1), orig_related(self, *a, **k))[1]), \
     patch.object(Corpus, "clusters", lambda self, *a, **k: (calls.append("clusters"), [])[1]):
    Agent(c)._update_connections()
check("it uses one pass, not related() per note, and no longer computes clusters for a log line", calls == [], str(calls[:5]))
check("…and the links it wrote are the top neighbours", len(rows()) > 0 and all(s >= 0.5 for s in rows().values()), str(rows()))
class Told(Agent):
    """related_all's answer given, so only the pass's own rule is under test."""
    def __init__(self, near):
        super().__init__(type("C", (), {"__len__": lambda s: 6, "related_all": lambda s, top_n, threshold: {n: [(o, "", sc) for o, sc in r[:top_n]] for n, r in near.items()}})())
Told({"r0": [("r1", 0.9)], "r1": [("r0", 0.9)], "r2": [("r0", 0.7)], "r3": [("r0", 0.8), ("r2", 0.6)], "r4": [], "r5": [("r9", 0.9)]})._update_connections()
check("two notes are linked when each is among the other's closest, so a general note collects no links from everywhere",
      rows() == {("r0", "r1"): 0.9, ("r1", "r0"): 0.9}, str(rows()))
Agent(c)._update_connections()
before = rows()
empty = Corpus(Emb())
for i in range(3): empty.add(f"r{i}", f"t{i}", f"note {i} words here", emb=[float(i == 0), float(i == 1), float(i == 2)])
Agent(empty)._update_connections()
check("a pass that finds no pairs (embedder briefly down) leaves the existing links alone", rows() == before)

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
