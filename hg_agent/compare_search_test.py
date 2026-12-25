#!/usr/bin/env python3
"""hg_agent compare-search: the agent's search model beside Medha's. What matters: it measures without
favour, it never calls a small difference a win, it changes nothing, and it says what to do when it can't run."""
import contextlib, io, json, os, re, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
from memos_daemon import embed_models as em, embeddings
from memos_daemon.evalkit import compare as C
from memos_daemon.evalkit.stub import StubEmbedder

N = [0, 0]
def check(ok, what, more=""):
    N[0 if ok else 1] += 1; print(("  ok    " if ok else "  FAIL  ") + what + ("" if ok else f"   -> {more}"))
load = lambda n: json.loads((HERE / "memos_daemon/evalkit" / n).read_text(encoding="utf-8"))
suites, drafts, cal = [load("notebook.json"), load("golden.json")], load("drafts.json")["drafts"], json.loads(C.CALIBRATION.read_text(encoding="utf-8"))
todo = C.tasks(suites, drafts)
quiet = lambda *a: None

class Leaning(StubEmbedder):
    """The same model with a big shared offset on everything, as uncalibrated models have: one for Telugu, one for the rest."""
    def __init__(self, by=1.5): super().__init__(tag="leaning"); self.by = by
    def encode(self, text, kind="passage"):
        v = super().encode(text, kind); te = em.telugu_share(text) > .5
        return [x + self.by / 16 * (1 if i % 2 == te else 0) for i, x in enumerate(v)]
class Knows(StubEmbedder):
    """Told the answers for `share` of the texts it is asked about (in order), and for no draft or question it is told to miss."""
    def __init__(self, share=1.0, not_in=()):
        super().__init__(tag="knows"); self.key = {}
        for n, t in enumerate(t for t in todo if t["right"]):
            if t["group"] in not_in: self.key[t["text"]] = "zzz qqq xxx"
            elif (n * 7) % 10 < share * 10: self.key[t["text"]] = C.as_indexed(suites[t["notes"]]["notes"][min(t["right"])])
    def encode(self, text, kind="passage"): return super().encode(self.key.get(text, text) if kind == "query" else text, kind)

print("What is asked")
q = [t for t in todo if t["what"] == "question"]; d = [t for t in todo if t["what"] == "draft"]
check(len(q) == 85 and len(d) == 78, "every question and draft but the two follow-ups", (len(q), len(d)))
check({g for _, g in C.GROUPS} == {t["group"] for t in todo}, "in both languages, and across them")
check(any(not t["right"] for t in q) and any(not t["right"] for t in d), "some have no right note, and count as such")
check(C.as_indexed({"title": "A", "tags": ["b", "c"], "body": "d"}) == "A\nb c\nd", "notes are read the way the agent indexes them")

print("Without favour")
r = C.compare(StubEmbedder(), StubEmbedder(), suites, drafts, cal, quiet)
v = C.verdict(todo, C.look(C.Side(StubEmbedder(), "a"), suites, todo), C.look(C.Side(StubEmbedder(), "b"), suites, todo))
check(v["better"] == v["worse"] == 0 and v["wins"] == "neither", "a model against itself is a tie", v)
raw = C.look(C.Side(StubEmbedder(), "a"), suites, todo); lean = C.look(C.Side(Leaning(), "b"), suites, todo)
right = lambda seen: sum(x["rank"] == 1 for x in seen if x["rank"])
r = C.compare(StubEmbedder(), Leaning(), suites, drafts, cal, quiet)
tuned = sum(e["medha"]["rank"] == 1 for e in r["each"] if e["medha"]["rank"])
check(r["calibrated"] and tuned > right(lean), "an uncalibrated model is calibrated before it is judged", (right(raw), right(lean), tuned))
check(len(r["offsets"]["query"]["en"]) == 256 and em.Centres(r["offsets"]).version == "p1", "and what was measured is kept, ready to use")

print("A win has to be one")
r = C.compare(StubEmbedder(), Knows(1.0), suites, drafts, cal, quiet)
check(r["verdict"]["wins"] == "medha", "a model that finds nearly everything wins", r["verdict"])
check("Nothing has been switched" in C.words(r["verdict"]) and "cut-offs" in C.words(r["verdict"]), "and even then nothing switches: its cut-offs come first")
r = C.compare(Knows(1.0), StubEmbedder(), suites, drafts, cal, quiet)
check(r["verdict"]["wins"] == "agent" and "Keep it" in C.words(r["verdict"]), "the other way round the agent's wins", r["verdict"])
r = C.compare(StubEmbedder(), Knows(1.0, not_in=("te",)), suites, drafts, cal, quiet)
check(r["verdict"]["wins"] == "neither" and "Telugu" in r["verdict"]["lost"], "better in English but worse in Telugu is no win", r["verdict"])
check("worse at: Telugu" in C.words(r["verdict"]), "and it says so")
T = [{"text": str(i), "right": {0}, "group": "en", "what": "question", "notes": 0} for i in range(40)]
S = lambda ranks: [{"rank": x, "top": .5} for x in ranks]
check(C.verdict(T, S([2] * 5 + [1] * 35), S([1] * 5 + [2] * 1 + [1] * 34))["wins"] == "neither", "five better, one worse is chance")
check(C.verdict(T, S([2] * 14 + [1] * 26), S([1] * 14 + [2] * 2 + [1] * 24))["wins"] == "medha", "fourteen better, two worse is not")
check(C.verdict(T, S([30] * 14 + [1] * 26), S([12] * 14 + [1] * 26))["better"] == 0, "thirtieth or twelfth: both are lost")
rows = [{"what": "draft", "right": {1}}] * 30 + [{"what": "draft", "right": set()}] * 10
seen = [{"rank": 1, "top": .9 - i / 100} for i in range(30)] + [{"rank": None, "top": .8}, {"rank": None, "top": .75}, {"rank": None, "top": .7}] + [{"rank": None, "top": 0}] * 7
check(C.before_mistakes(rows, seen, "draft") == 20, "being sure: counted down to the mistake that is one too many", C.before_mistakes(rows, seen, "draft"))

print("On the phone")
class Medha(BaseHTTPRequestHandler):
    code, after, served, model = 200, 10 ** 9, 0, StubEmbedder()
    def log_message(self, *a): pass
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); M = type(self); M.served += 1
        code = 500 if M.served > M.after else M.code
        out = json.dumps({"model": "embeddinggemma-2-text-270m@768", "data": [{"embedding": M.model.encode(t)} for t in b["input"]]} if code == 200 else {"error": "x"}).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
srv = ThreadingHTTPServer(("127.0.0.1", 0), Medha); threading.Thread(target=srv.serve_forever, daemon=True).start()
tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "r.json"); db = os.path.join(tmp, "notes.db"); Path(db).write_bytes(b"mine")
cfg = {"medha_url": f"http://127.0.0.1:{srv.server_address[1]}", "db_path": db}
embeddings.local_embedder = lambda *a, **k: StubEmbedder()
def go(**k):
    for a, b in {**dict(code=200, after=10 ** 9, served=0), **k}.items(): setattr(Medha, a, b)
    said = []; rc = C.run({**cfg, **({"medha_url": k["url"]} if "url" in k else {})}, out, said.append); return rc, "\n".join(map(str, said))
rc, said = go()
check(rc == 0 and "Medha's: medha:embeddinggemma-2-text-270m@768" in said and f"Of {sum(bool(t['right']) for t in todo)} texts" in said, "a whole run", said[-300:])
table = [l for l in said.split("\n") if re.search(r"\d+/\d+|\d ms", l)]
check(len(table) == 9 and max(map(len, table)) <= 50, "the table fits a phone held upright", (len(table), max(map(len, table or [""]))))
kept = json.load(open(out))
check({"offsets", "verdict", "each", "cards"} <= set(kept) and len(kept["each"]) == len(todo), "the details are kept")
check(Path(db).read_bytes() == b"mine" and sorted(os.listdir(tmp)) == ["notes.db", "r.json"], "your notes are neither read nor touched", os.listdir(tmp))
os.remove(out)
rc, said = go(code=501); check(rc == 2 and "Meaning search, Download" in said, "no model in Medha: where to get it", said)
rc, said = go(code=403); check(rc == 2 and "tick Knowledge" in said, "not allowed: what to tick", said)
rc, said = go(code=401); check(rc == 2 and "medha_token" in said, "wrong token: which setting", said)
rc, said = go(url="http://127.0.0.1:9"); check(rc == 2 and "Is Medha started?" in said, "Medha is off", said)
rc, said = go(after=150); check(rc == 2 and "stopped answering after" in said and "clearly" not in said and not os.path.exists(out), "Medha stops halfway: no verdict from half a test", said[-200:])
srv.shutdown()

print("Commands")
cli = (HERE / "memos_daemon/cli.py").read_text(); sh = (HERE / "bin/hg_agent").read_text()
names = {n for n in re.findall(r'add_parser\("([a-z_-]+)"', cli)} | {a for l in re.findall(r"aliases=\[([^\]]+)\]", cli) for a in re.findall(r'"([a-z_-]+)"', l)}
wrapped = set(re.search(r"^  (calendar-auth\|[^)]+)\)", sh, re.M).group(1).replace("\\\n  ", "").split("|"))
check({"medha-check", "compare-search", "brief-check", "media-compare", "medha_check", "media_compare"} <= wrapped <= names, "hg_agent passes on the commands the notes tell you to run", wrapped - names)
usage = subprocess.run(["bash", str(HERE / "bin/hg_agent")], capture_output=True, text=True, env={**os.environ, "HOME": tmp}).stdout
check(all(f"  {w} " in usage for w in wrapped if "_" not in w), "and lists each of them", usage)
r = subprocess.run(["bash", str(HERE / "bin/hg_agent"), "compare-search"], capture_output=True, text=True, timeout=60,
                   env={**os.environ, "HOME": tmp, "HG_AGENT_CONFIG": os.path.join(tmp, "c.json"), "PYTHONDONTWRITEBYTECODE": "1", **dict([Path(tmp, "c.json").write_text(json.dumps({"medha_url": "http://127.0.0.1:9", "log_file": os.path.join(tmp, "l.log")})) and ("X", "1")])})
check(r.returncode == 2 and any(l.startswith("Medha is not reachable") for l in r.stdout.split("\n")), "its answer comes plain, without a timestamp", r.stdout[-300:] + r.stderr[-300:])

print(f"\n{N[0]} passed, {N[1]} failed")
sys.exit(1 if N[1] else 0)
