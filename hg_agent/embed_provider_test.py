#!/usr/bin/env python3
"""One embedding model on the phone: the agent uses Medha's when it has one.

MiniLM in the agent is English-only and is a second model in memory beside
Medha's EmbeddingGemma. With embed_provider "auto" the agent now asks Medha's
/v1/embeddings (query or document mode), keeps MiniLM for a phone without
Medha's model, and does not flip between the two (each flip re-embeds every note).

    python embed_provider_test.py
"""
import os, sys, json, math, sqlite3, tempfile, threading, time, logging, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0
def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))
def section(t): print(f"\n{Y}▸ {t}{X}")

from memos_daemon import embeddings as E

MODE = ["ok"]; SEEN = []
class Medha(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"type": body.get("input_type"), "prio": self.headers.get("X-Medha-Priority"),
                     "auth": self.headers.get("Authorization"), "input": body.get("input")})
        if MODE[0] == "501":
            self.send_response(501); self.end_headers(); self.wfile.write(b'{"error":"no embedding model"}'); return
        if MODE[0] == "401":
            self.send_response(401); self.end_headers(); return
        vec = [3.0, 4.0] + [0.0] * 766 if body.get("input_type") == "query" else [0.0, 0.0, 6.0, 8.0] + [0.0] * 764
        out = json.dumps({"object": "list", "model": "embeddinggemma-300m",
                          "data": [{"object": "embedding", "index": i, "embedding": vec} for i, _ in enumerate(body["input"])]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), Medha); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{PORT}"
DOWN = "http://127.0.0.1:9"

tmp = tempfile.mkdtemp()
def db_with_index(model):
    p = os.path.join(tmp, f"{len(os.listdir(tmp))}.db")
    con = sqlite3.connect(p); con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
    if model: con.execute("INSERT INTO settings VALUES ('embed_active', ?, '')", (json.dumps({"model": model, "dim": 768}),))
    con.commit(); con.close(); return p
def cfg(**kw):
    c = {"medha_url": URL, "medha_token": "tok123", "embed_model": "", "db_path": db_with_index("")}
    c.update(kw); return c

section("Medha has an embedding model")
MODE[0] = "ok"; SEEN.clear()
e = E.make_embedder(cfg())
check("auto picks Medha", isinstance(e, E.MedhaEmbedder) and e.available())
check("…tagged with Medha's model, so stored vectors say what made them", e.tag == "medha:embeddinggemma-300m" and e.dim == 768, (e.tag, e.dim))
SEEN.clear(); q = e.encode("ఈ రోజు వర్షం", kind="query")
check("a search asks for a query embedding, ahead of background work", SEEN[-1]["type"] == "query" and SEEN[-1]["prio"] == "interactive")
check("…with the token", SEEN[-1]["auth"] == "Bearer tok123")
check("…and comes back unit length", abs(math.sqrt(sum(x * x for x in q)) - 1) < 1e-9 and abs(q[0] - 0.6) < 1e-9)
SEEN.clear(); d = e.encode("note text")
check("indexing a note asks for a document embedding, as background work", SEEN[-1]["type"] == "document" and SEEN[-1]["prio"] == "batch" and d[2] == 0.6)
check("the Medha profile adds no prefixes of its own (Medha applies EmbeddingGemma's)", e.profile["query_prefix"] == "" and e.profile["passage_prefix"] == "")
check("…and uses relative cut-offs, not a floor measured for another model", e.profile["floor_search"] is None and e.profile["margin"])

section("Medha has no embedding model, or isn't there")
MODE[0] = "501"
e = E.make_embedder(cfg())
check("auto falls back to the agent's own model", isinstance(e, E.Embedder))
e = E.make_embedder(cfg(medha_url=DOWN))
check("…and the same when Medha isn't running", isinstance(e, E.Embedder))
e = E.make_embedder(cfg(embed_provider="medha"))
check("forced to Medha, it says why it can't embed", isinstance(e, E.MedhaEmbedder) and not e.available() and "no embedding model" in e.why, e.why)
said = []; real_info = E.log.info; E.log.info = lambda m, *a: said.append(m)
E._said["why"] = ""
for _ in range(4): E.MedhaEmbedder(URL).available()      # a new object each time, as the 15-minute check makes
check("…and the log says so once, not every 15 minutes", len(said) == 1 and "no embedding model" in said[0], said)
E.MedhaEmbedder(DOWN).available(); E.MedhaEmbedder(DOWN).available()
check("…until the reason changes", len(said) == 2 and "not reachable" in said[1], said)
MODE[0] = "ok"; E.MedhaEmbedder(URL).available(); MODE[0] = "501"; E.MedhaEmbedder(URL).available()
check("…or it went away after working", len(said) == 4 and "no embedding model" in said[3], said)
E.log.info = real_info
MODE[0] = "401"
e = E.make_embedder(cfg(embed_provider="medha"))
check("a rejected token is named as the reason", not e.available() and "token" in e.why, e.why)
MODE[0] = "ok"
e = E.make_embedder(cfg(embed_provider="local"))
check("embed_provider local keeps the agent's own model even when Medha has one", isinstance(e, E.Embedder))
e = E.make_embedder(cfg(embeddings_enabled=False))
check("embeddings off means no model at all, as before", isinstance(e, E.Embedder) and not e.available())

section("No flip-flopping between models")
e = E.make_embedder(cfg(medha_url=DOWN, db_path=db_with_index("medha:embeddinggemma-300m")))
check("an index built with Medha waits for Medha when it's down at start-up", isinstance(e, E.MedhaEmbedder) and not e.available())
check("…embedding nothing meanwhile (search is keyword-only), rather than mixing models", e.encode("x") is None)
e.url = URL; e._next_probe = 0
check("…and picks up again once Medha answers", e.available() and e.encode("x") is not None)
SEEN.clear()
e2 = E.MedhaEmbedder(DOWN); e2.available(); e2.available(); e2.encode("a"); e2.encode("b")
check("while Medha is down it isn't asked again and again (one look per 10 minutes)",
      e2._next_probe - time.monotonic() > 500)
e = E.make_embedder(cfg(medha_url=DOWN, db_path=db_with_index("all-MiniLM-L6-v2")))
check("an index built with the agent's own model stays with it when Medha is down", isinstance(e, E.Embedder))

section("A model whose scores were measured is not left by itself")
SEEN.clear(); MODE[0] = "ok"
e = E.make_embedder(cfg(embed_model="multilingual-e5-small"))
check("auto stays with it though Medha has an embedding model, and doesn't even ask", isinstance(e, E.Embedder) and e.model_name == "multilingual-e5-small" and not SEEN, (type(e).__name__, SEEN[:1]))
e = E.make_embedder(cfg(embed_model="intfloat/multilingual-e5-small"))
check("…also under its long name", isinstance(e, E.Embedder) and not SEEN)
e = E.make_embedder(cfg(embed_model="multilingual-e5-small", embed_provider="medha"))
check("a person who asks for Medha's gets it", isinstance(e, E.MedhaEmbedder) and e.available())
e = E.make_embedder(cfg(embed_model="multilingual-e5-small", medha_url=DOWN, db_path=db_with_index("medha:embeddinggemma-2")))
check("an index already built with Medha's stays with Medha", isinstance(e, E.MedhaEmbedder))
e = E.make_embedder(cfg(embed_model="multilingual-e5-small", embed_provider="local", db_path=db_with_index("medha:embeddinggemma-2")))
check("…until the person says local", isinstance(e, E.Embedder))
e = E.make_embedder(cfg(embed_model="all-MiniLM-L6-v2"))
check("a model nobody measured still gives way to Medha's", isinstance(e, E.MedhaEmbedder))
check("measured() goes by the profile", E.measured("multilingual-e5-small") and not E.measured("all-MiniLM-L6-v2") and not E.measured("") and not E.measured(E.MedhaEmbedder(DOWN)))
from memos_daemon.parts.indexing import IndexingMixin as _IM
class _Up(_IM):
    _backend = "quicksilver"
    def __init__(self, emb): self.cfg, self.embedder, self.moved = cfg(), emb, []
    def _use_embedder(self, new): self.moved.append(new.tag)
def after_a_day(emb):
    u = _Up(emb)
    for h in range(0, 86400, 900): u._maybe_upgrade_embedder(1000.0 + h)
    return u.moved
_e5 = type("M", (), {"profile": E.profile_for("multilingual-e5-small/c1"), "wanted": ""})()
_mini = lambda wanted: type("M", (), {"profile": E.profile_for("all-MiniLM-L6-v2"), "wanted": wanted})()
check("nor does it move after an hour, or a day", after_a_day(_e5) == [])
check("nor while the measured one is still being downloaded", after_a_day(_mini("multilingual-e5-small")) == [])
check("(MiniLM alone does move)", len(after_a_day(_mini(""))) >= 1)

section("Search through the agent's query sidecar")
from memos_daemon.parts.indexing import IndexingMixin
class A(IndexingMixin):
    pass
a = A(); a.cfg = {"embed_sidecar_port": 0}
import socket
s_ = socket.socket(); s_.bind(("127.0.0.1", 0)); sp = s_.getsockname()[1]; s_.close()
a.cfg["embed_sidecar_port"] = sp; a.embedder = E.make_embedder(cfg())
a._start_embed_sidecar(); time.sleep(0.5)
SEEN.clear()
r = json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{sp}/embed",
        data=json.dumps({"text": "hampi trip", "kind": "query"}).encode(), headers={"Content-Type": "application/json"})).read())
check("the app's search gets Medha's query vector, labelled with Medha's model",
      r["model"] == "medha:embeddinggemma-300m" and len(r["embedding"]) == 768 and SEEN[-1]["type"] == "query", str({k: r[k] for k in ("model", "dim")}))

# The start-up log must not say "keyword-only" when auto mode falls back to the
# built-in model (that line misled a reader whose semantic search was working).
import io as _io, logging as _lg, http.server as _hs, threading as _th
class _N(_hs.BaseHTTPRequestHandler):
    def do_POST(s): s.send_response(501); s.end_headers()
    def log_message(s, *a): pass
_srv = _hs.HTTPServer(("127.0.0.1", 0), _N); _th.Thread(target=_srv.serve_forever, daemon=True).start()
_u = f"http://127.0.0.1:{_srv.server_port}"
_lg.disable(_lg.NOTSET); _buf = _io.StringIO(); _h = _lg.StreamHandler(_buf); E.log.addHandler(_h); E.log.setLevel(_lg.INFO)
_e = E.make_embedder({"medha_url": _u, "embed_provider": "auto", "embed_model": "", "db_path": ""})
_auto = _buf.getvalue(); _buf.truncate(0); _buf.seek(0)
E.make_embedder({"medha_url": _u, "embed_provider": "medha"}).available()
_med = _buf.getvalue(); E.log.removeHandler(_h); _srv.shutdown(); _lg.disable(_lg.CRITICAL)
check("auto, Medha without an embedding model: the log says the built-in model takes over, not keyword-only",
      "keyword-only" not in _auto and "built-in model instead" in _auto and isinstance(_e, E.Embedder), _auto)
check("medha-only, same Medha: the log still says search is keyword-only until it is back",
      "keyword-only until it is back" in _med, _med)

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
