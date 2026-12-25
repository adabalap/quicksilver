#!/usr/bin/env python3
"""The multilingual search model: getting it, trusting it, what its scores mean, and moving over to it.

The numbers it was chosen on need the real model: if it is in HG_EMBED_CACHE (or ~/.cache/hg_embed) the
last part runs it over evalkit/notebook.json, otherwise it says it was skipped.

    python embed_model_test.py
"""
import hashlib, io, json, logging, os, shutil, sqlite3, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
from memos_daemon import embed_models as em, embeddings as E
P = F = 0
def check(m, c, detail=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {str(detail)[:260]}" if detail != "" else ""))
said = []
E.log.info = em.log.info = lambda m, *a: said.append(str(m))
E.log.warning = lambda m, *a: said.append("WARN " + str(m))
TMP = tempfile.mkdtemp()

print("▸ The tokenizer, without the scripts notes don't use")
from tokenizers import Tokenizer
pieces = [["<s>", 0.0], ["<pad>", 0.0], ["</s>", 0.0], ["<unk>", 0.0], ["日本", -2.0], ["▁note", -3.0], ["слово", -2.0], ["▁", -4.0], ["కారు", -3.0],
          ["లో", -3.5], ["▁కారు", -2.5], ["s", -4.0], ["é", -5.0], ["नमस्ते", -3.0], ["🎬", -5.0], ["ö", -5.0], ["ł", -5.0]]
full = {"version": "1.0", "truncation": None, "padding": None, "normalizer": None, "decoder": None,
        "added_tokens": [{"id": i, "content": pieces[i][0], "single_word": False, "lstrip": False, "rstrip": False, "normalized": False, "special": True} for i in range(4)]
                        + [{"id": 17, "content": "<mask>", "single_word": False, "lstrip": False, "rstrip": False, "normalized": False, "special": True}],
        "pre_tokenizer": {"type": "Metaspace", "replacement": "▁", "prepend_scheme": "always", "split": True},
        "post_processor": {"type": "TemplateProcessing", "single": [{"SpecialToken": {"id": "<s>", "type_id": 0}}, {"Sequence": {"id": "A", "type_id": 0}}, {"SpecialToken": {"id": "</s>", "type_id": 0}}],
                           "pair": [{"Sequence": {"id": "A", "type_id": 0}}, {"Sequence": {"id": "B", "type_id": 1}}],
                           "special_tokens": {"<s>": {"id": "<s>", "ids": [0], "tokens": ["<s>"]}, "</s>": {"id": "</s>", "ids": [2], "tokens": ["</s>"]}}},
        "model": {"type": "Unigram", "unk_id": 3, "vocab": pieces, "byte_fallback": False}}
d = os.path.join(TMP, "tok"); os.makedirs(d)
json.dump(full, open(os.path.join(d, "tokenizer.full.json"), "w"))
whole = Tokenizer.from_str(json.dumps(full))
em.trim_tokenizer(d)
small, ids = Tokenizer.from_file(os.path.join(d, "tokenizer.json")), json.load(open(os.path.join(d, "pieces.json")))
kept = [pieces[i][0] for i in ids]
check("Japanese, Cyrillic and rarer Latin go; Telugu, Hindi, English and emoji stay", not {"日本", "слово", "ł"} & set(kept) and {"కారు", "नमस्ते", "🎬", "é", "▁note"} <= set(kept), kept)
texts = ["notes కారులో", "కారు note", "नमस्ते 🎬 notes", "é notes"]
check("text in those scripts gets exactly the same numbers as before", all([ids[i] for i in small.encode(t).ids] == whole.encode(t).ids for t in texts),
      [([ids[i] for i in small.encode(t).ids], whole.encode(t).ids) for t in texts])
check("the big file is not kept", not os.path.exists(os.path.join(d, "tokenizer.full.json")))

print("\n▸ The download")
MODEL, TOK = b"weights " * 5000, json.dumps(full).encode()
sha = lambda b: hashlib.sha256(b).hexdigest()
real = em.MODELS[em.E5]
em.MODELS[em.E5] = dict(real, files=((real["files"][0][0], "model.onnx", sha(MODEL)), (real["files"][1][0], "tokenizer.full.json", sha(TOK))))
class Net:
    def __init__(self, cut=0, bad=False, down=False, slow=0): self.cut, self.bad, self.down, self.slow, self.asked = cut, bad, down, slow, []
    def __call__(self, req, timeout=0):
        self.asked.append((req.full_url, req.headers.get("Range")))
        if self.down: raise OSError("no network")
        if self.slow: time.sleep(self.slow)
        body = MODEL if req.full_url.endswith(".onnx") else TOK
        at = int((req.headers.get("Range") or "bytes=0-")[6:-1])
        r = io.BytesIO(b"x" * len(body) if self.bad else body[at:]); r.status = 206 if at else 200
        if self.cut:
            n, self.cut = self.cut, 0
            r = io.BytesIO(body[:n]); r.status = 200; rd = r.read
            def read(k=-1):
                b = rd(k)
                if not b: raise ConnectionResetError("broken off")
                return b
            r.read = read
        return r
io_ = type("R", (io.BytesIO,), {}); _B = io.BytesIO
class B(_B): pass
io.BytesIO = B                                            # so .status and .read can be set
f = os.path.join(TMP, "dl")
net = Net(cut=9000)
try: em.fetch(em.E5, f, opener=net); broke = False
except ConnectionResetError: broke = True
check("a broken-off download is not taken for the model", broke and not em.ready(em.E5, f) and os.path.getsize(os.path.join(f, "model.onnx.part")) == 9000)
em.fetch(em.E5, f, opener=net)
check("…and goes on from where it stopped", net.asked[1][1] == "bytes=9000-" and open(os.path.join(f, "model.onnx"), "rb").read() == MODEL and em.ready(em.E5, f), net.asked)
check("it asks for one exact revision, never “latest”", all(real["rev"] in u and "/main/" not in u for u, _ in net.asked), net.asked[0])
net2 = Net(); em.fetch(em.E5, f, opener=net2)
check("once it is here nothing is asked again", not net2.asked)
os.rename(os.path.join(f, "model.onnx"), os.path.join(f, "model.onnx.part")); em.fetch(em.E5, f, opener=net2)
check("…not even when it stopped between the last byte and the name", not net2.asked and em.ready(em.E5, f), net2.asked)
g = os.path.join(TMP, "bad")
try: em.fetch(em.E5, g, opener=Net(bad=True)); ok = False
except RuntimeError as e: ok = "not the expected file" in str(e)
check("a file that isn't the one measured is thrown away", ok and not os.listdir(g), os.listdir(g))
check("the name in the old docs is the same model", em.canonical("intfloat/multilingual-e5-small") == em.E5 == em.canonical(em.E5) and em.canonical("all-MiniLM-L6-v2") == "all-MiniLM-L6-v2")

print("\n▸ What is taken away from its scores")
C = em.Centres.of(em.E5); c_ = C._c
rng = np.random.default_rng(7); unit = lambda v: v / np.linalg.norm(v)
topic, other = unit(rng.normal(size=384)), unit(rng.normal(size=384))
raw = lambda t, lang, kind: unit(c_[kind][lang] + 0.25 * t)       # what the model gives: mostly offset, a little subject
sim = lambda a, b: float(np.dot(a, b))
en, te, q = "Car service in March", "కారు సర్వీస్ మార్చిలో", "కారు ఎప్పుడు"
a, b, x = C.apply(raw(topic, "en", "passage"), en, "passage"), C.apply(raw(topic, "te", "passage"), te, "passage"), C.apply(raw(other, "en", "passage"), en, "passage")
check("as it comes, any two notes look alike", sim(raw(topic, "en", "passage"), raw(other, "en", "passage")) > 0.8)
check("afterwards only the same subject does, also across the languages", sim(a, b) > 0.9 and abs(sim(a, x)) < 0.2, (sim(a, b), sim(a, x)))
check("a Telugu question meets an English note", sim(C.apply(raw(topic, "te", "query"), q, "query"), a) > 0.9)
check("unit length again", abs(np.linalg.norm(a) - 1) < 1e-5)
check("a note in both languages gets a share of each", 0.2 < em.telugu_share("కారు service మార్చి month") < 0.8 and em.telugu_share("") == 0 and em.telugu_share("12:30") == 0)
check("the vectors are named after the model and these numbers, so new numbers re-index", E.profile_for(f"{em.E5}/{C.version}")["floor_ask"] == 0.15 and C.version == "c1")

print("\n▸ Cut-offs")
new, old = type("X", (), {"profile": E.profile_for(em.E5 + "/c1")})(), type("X", (), {"profile": E.profile_for("all-MiniLM-L6-v2")})()
k = "embed_related_threshold"
check("each model has its own", E.cut(new, {k: 0.45}, k) == 0.36 and E.cut(old, {k: 0.45}, k) == 0.45 and E.cut(new, {}, k) == 0.36)
check("…unless the person chose one", E.cut(new, {k: 0.5}, k) == 0.5 and E.cut(old, {k: 0.3}, k) == 0.3)
from memos_daemon.config import DEFAULT_CONFIG as DC
check("config.py's defaults are the ones this counts as “not chosen”", all(DC[n] == v for n, v in E.CUTS.items()), {n: DC[n] for n in E.CUTS})
check("the new model is the default, the old one its stand-in", DC["embed_model"] == em.E5 and DC["embed_model_fallback"] == "all-MiniLM-L6-v2")

print("\n▸ Moving over without losing search")
cache = os.path.join(TMP, "cache")
for n in ("model.onnx", "tokenizer.json"):
    p = os.path.join(E.model_folder("all-MiniLM-L6-v2", cache), n); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("x")
loads = []
def fake_load(self, name):
    loads.append(name)
    if name == em.E5 and not em.ready(em.E5, E.model_folder(name, self.cache_dir)): return False
    self.ok, self._kind, self._dim, self.onnx_model_path = True, "fake", 384, "m"; self._loaded_as(name); return True
E.Embedder._load = fake_load
E.Embedder.encode = lambda self, text, kind="passage": [1.0] + [0.0] * 383 if self.available() else None
cfg = {"embed_provider": "local", "embed_model": em.E5, "embed_model_fallback": "all-MiniLM-L6-v2", "embed_cache_dir": cache}
e = E.make_embedder(cfg)
check("not downloaded yet: the old model goes on working, nothing waits", e.available() and e.tag == "all-MiniLM-L6-v2" and e.wanted == em.E5 and loads == ["all-MiniLM-L6-v2"], (e.tag, e.wanted, loads))

sys.path.insert(0, os.path.join(HERE, "..", "hg_ui"))
import importlib.util
os.environ["QS_DB"] = dbp = os.path.join(TMP, "n.db")
from e2e_test import load_app
load_app(dbp)
from memos_daemon.qs_client import QuicksilverClient
from memos_daemon.parts.indexing import IndexingMixin
from memos_daemon.parts.corpus import CorpusMixin
import memos_daemon.parts.indexing as ix
class Agent(IndexingMixin, CorpusMixin):
    _backend, running = "quicksilver", True
    def __init__(self):
        self.cfg, self.memos, self.gemma, self.rel = dict(cfg), QuicksilverClient(db_path=dbp, webhook_url=""), None, 0
        self.embedder = self.memos.embedder = E.make_embedder(cfg)
    def _update_connections(self):
        if not self._index_behind(): self.rel += 1
    def _start_embed_sidecar(self): pass
A = Agent(); db = A.memos._db()
for i in range(60): db.execute("INSERT INTO notes (id, body) VALUES (?,?)", (f"n{i}", f"Note number {i} about something or other"))
db.commit()
while A.memos.notes_needing_index(1): A._reindex_batch()
A._index_catching_up = None
model = lambda: {r[0] for r in db.execute("SELECT DISTINCT model FROM note_chunks")}
check("(60 notes on the old model)", model() == {"all-MiniLM-L6-v2"} and not A._index_behind(), model())
fetch, down = em.fetch, Net(down=True)
em.fetch = lambda name, folder, stop=None: fetch(name, folder, opener=down)
said.clear(); t0 = time.time(); r = A._maybe_wanted_embedder(); A._fetching["thread"].join(5)
check("it is fetched in the background", r is False and time.time() - t0 < 2 and any("downloading" in s for s in said), said)
check("no network: said once, in words, and search stays", any("could not be downloaded (no network)" in s for s in said) and A.embedder.tag == "all-MiniLM-L6-v2", said)
n = len(down.asked); A._maybe_wanted_embedder(); A._fetching["thread"].join(5); check("…not tried again at once", len(down.asked) == n)
for _ in range(2): A._fetching["at"] = 0.0; A._maybe_wanted_embedder(); A._fetching["thread"].join(5)
check("…but every 15 minutes, without saying it again", len(down.asked) == n + 2 and sum("could not be downloaded" in s for s in said) == 1, said)
em.fetch = lambda name, folder, stop=None: fetch(name, folder, opener=Net())
A._fetching["at"] = 0.0; A._maybe_wanted_embedder(); A._fetching["thread"].join(5)
crash = {"ok": False}
E.native_math_ok = lambda *a, **k: (crash["ok"], "signal 4 (SIGILL)")
check("downloaded, but it crashes a test process: the old one stays, for good", A._maybe_wanted_embedder() is False and A.embedder.tag == "all-MiniLM-L6-v2" and A._maybe_wanted_embedder() is False and A.embedder.wanted == "")
A.embedder.wanted = em.E5; crash["ok"] = True; A.rel = 0
moved = A._maybe_wanted_embedder(); act = json.loads(db.execute("SELECT value FROM settings WHERE key='embed_active'").fetchone()[0])
check("it runs: search moves to it and the app is told, cut-offs included", moved and A.embedder.tag == em.E5 + "/c1" == act["model"] and act["profile"]["meaning"] == [0.28, 0.22], act)
check("…and from which score an older note may be shown while writing", act["profile"].get("recall") == [0.37, 0.28] and E.profile_for("all-MiniLM-L6-v2").get("recall") is None, act)
from memos_daemon import evolve
rc = sys.modules["server.recall"]
check("the app and the agent agree on what a text is about", rc.STOP == evolve._STOP and rc.GENERIC == evolve._GENERIC and
      all(rc.subject_words(t) == evolve.subject_words(t) for t in ("Selling the Duster on Saturday for 4 lakhs", "కారు జనవరిలో అమ్మేస్తున్నాను, FD 2027")))
A._update_connections()
check("related notes wait for the index (it would run the model on every note)", A._index_behind() and A.rel == 0)
A._reindex_batch()
check("60 notes are re-indexed in one go, not 25 a minute, and related notes worked out once at the end", model() == {em.E5 + "/c1"} and A.rel == 1 and not A._index_behind(), (model(), A.rel))
check("nothing more to do", A._maybe_wanted_embedder() is False)
e = E.make_embedder(cfg)
check("the next start uses it straight away", e.available() and e.tag == em.E5 + "/c1" and not e.wanted)
em.MODELS[em.E5] = real

print("\n▸ Two Telugu reminders on one day")
class Te:                                                  # MiniLM: every Telugu word is the same unknown word
    tag, dim, profile = "all-MiniLM-L6-v2", 2, E.profile_for("all-MiniLM-L6-v2")
    kinds = []
    def available(self): return True
    def encode(self, t, kind="passage"): self.kinds.append(kind); return [1.0, 0.0]
class New(Te):
    profile = E.profile_for(em.E5 + "/c1")
    def encode(self, t, kind="passage"): self.kinds.append(kind); return [1.0, 0.0] if "కరెంటు" in t else [0.45, 0.893]
def reminders(emb):
    A.memos.embedder = emb
    db.execute("DELETE FROM reminders"); db.commit()
    A.memos.write_enrichment("n1", {"title": "బిల్లులు", "summary": "", "tags": [], "reminders": [{"title": t, "datetime_hint": "2027-06-10"} for t in ("కరెంటు బిల్లు కట్టాలి", "స్కూల్ ఫీజు కట్టాలి")]}) 
    return [r[0] for r in db.execute("SELECT title FROM reminders WHERE note_id='n1'")]
check("the old model merged the electricity bill and the school fees into one", len(reminders(Te())) == 1)
Te.kinds.clear()
got = reminders(New())
check("with the new one both are kept, and titles are read as short texts", len(got) == 2 and "query" in Te.kinds, (got, Te.kinds))

print("\n▸ On the real model")
cache = os.environ.get("HG_EMBED_CACHE", os.path.expanduser("~/.cache/hg_embed"))
if em.ready(em.E5, E.model_folder(em.E5, cache)):
    import subprocess
    out = os.path.join(TMP, "card.json"); json.dump({"embed_cache_dir": cache}, open(os.path.join(TMP, "c.json"), "w"))
    for suite, first5, noans in (("golden", 95, 60), ("notebook", 88, 60)):
        subprocess.run([sys.executable, "-m", "memos_daemon.evalkit", "--config", os.path.join(TMP, "c.json"), "--model", em.E5, "--out", out,
                        "--suite", os.path.join(HERE, "memos_daemon", "evalkit", suite + ".json")], cwd=HERE, capture_output=True, timeout=300)
        s = json.load(open(out))["summary"]
        check(f"{suite}: right note in the first five for {s['recall@5']}% of questions, by language {s['by_lang_recall@5']}",
              s["recall@5"] >= first5 and s["abstain_at_retrieval"] >= noans and s["hidden_leaks"] == 0, s)
    for part, need in (("notebook", 30),):
        r = subprocess.run([sys.executable, "-m", "memos_daemon.evalkit.recall", "--config", os.path.join(TMP, "c.json"),
                            "--suite", os.path.join(HERE, "memos_daemon", "evalkit", part + ".json")], cwd=HERE, capture_output=True, text=True, timeout=300).stdout
        import re
        w = re.search(r"whole drafts: right note (\d+) of (\d+), wrong note (\d+), shown though there is nothing (\d+)", r)
        check(f"an older note while writing: right for {w and w[1]} of {w and w[2]} drafts, never a wrong one", w and int(w[1]) >= need and w[3] == w[4] == "0", r[-400:])
else:
    print("  – skipped: the model is not in", cache)
print(f"\n{P}/{P+F} passed" + ("  all green ✨" if not F else ""))
sys.exit(1 if F else 0)
