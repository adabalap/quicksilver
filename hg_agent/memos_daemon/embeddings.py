"""embeddings.py — optional on-device semantic embeddings for note relationships.

This wraps a small sentence-embedding model so the relationship engine can group
notes by MEANING ("VDI latency meeting" ↔ "Zscaler rollout slowness") rather than
shared keywords. It is intentionally OPTIONAL and FAIL-SAFE:

  • If the model isn't configured, isn't installed, or fails to load, this
    returns an Embedder whose .ok is False. The Corpus then transparently falls
    back to lexical TF-IDF similarity — the agent never breaks.
  • The model is loaded LAZILY on first use, so startup cost is paid only if and
    when relationships are actually computed.

Backends (embed_backend: "auto" | "onnx" | "sentence-transformers"):
  1. onnx — onnxruntime + tokenizers, NO PyTorch. The same MiniLM weights as an
     ONNX file (~90MB) run on one CPU thread: far smaller than torch and free
     of the futex/semaphore problems torch has under proot. First use downloads
     model.onnx + tokenizer.json once into the cache dir (or point embed_onnx_dir
     at a folder that already holds them).
  2. sentence-transformers (if installed) — the original path.
  "auto" tries onnx first and falls back to sentence-transformers.

Memory note: a MiniLM-class model is ~90-130MB resident — modest next to Gemma,
but on a phone with ~3-4GB free, prefer loading it through the shared inference
service when that exists. This module is the drop-in that the service can later
back without changing the Corpus interface.
"""

import os as _os
# On Termux/Android the futex and POSIX-semaphore facilities are limited, so
# the parallel backends used by sentence-transformers/torch (loky, OpenMP) leak
# semaphores and emit "futex facility returned an unexpected error code" at
# shutdown. Pin everything to a single thread BEFORE those libraries import —
# this is both safer on-device and avoids the noisy warnings. Harmless on
# regular Linux too (embedding a handful of short notes is not CPU-bound).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "TOKENIZERS_PARALLELISM"):
    _os.environ.setdefault(_v, "1" if _v != "TOKENIZERS_PARALLELISM" else "false")
_os.environ.setdefault("JOBLIB_MULTIPROCESSING", "0")

import math
from . import embed_models as em
from .logging_setup import log


# ── Model profiles ───────────────────────────────────────────────────────────
# Different embedding models need different handling, and their cosine scores are
# NOT comparable: a model can squeeze every pair into a narrow high band (the
# multilingual MiniLM tried earlier did exactly that), so an absolute threshold
# tuned for one model is meaningless for another. A profile carries what is
# model-specific:
#   query_prefix / passage_prefix  e5-family models are trained with "query: " /
#                                  "passage: " markers and degrade without them.
#   floor_search / floor_ask       absolute cosine floors (None = none).
#   margin                         keep only hits within this cosine of the best
#                                  hit (None = off). The right gate for models
#                                  with compressed score bands.
#   z_min                          keep only hits this many std-devs above the
#                                  corpus-wide mean similarity (None = off).
# The first matching substring wins. Unknown models get the conservative
# "relative" gate, because an absolute floor for an unknown model is a guess.
PROFILES = [
    # multilingual-e5-small with its shared offsets taken away (embed_models.Centres): on MiniLM's
    # scale again, so real floors work. Measured on evalkit/notebook.json.
    (em.E5 + "/", {"query_prefix": "query: ", "passage_prefix": "passage: ",
                   "floor_search": 0.26, "floor_ask": 0.15,
                   "margin": None, "z_min": None, "meaning": [0.28, 0.22],
                   "recall": [0.37, 0.28],       # an older note beside a draft: by meaning alone / with a rare word in common
                   "title_kind": "query",        # a reminder's title is as short as a question
                   "cuts": {"embed_related_threshold": 0.36, "embed_cluster_threshold": 0.42, "embed_confirm_band": 0.06,
                            "embed_tag_assist": 0.10, "reminder_dupe_similarity": 0.58}}),
    # Medha applies EmbeddingGemma's own query/document prompts itself (its
    # input_type field), so no prefixes here; relative gates, as for any model
    # whose score band was not measured on these notes.
    ("medha:", {"query_prefix": "", "passage_prefix": "",
                "floor_search": None, "floor_ask": None,
                "margin": 0.08, "z_min": 1.5}),
    ("all-minilm-l6", {"query_prefix": "", "passage_prefix": "",
                        "floor_search": 0.30, "floor_ask": 0.20,
                        "margin": None, "z_min": None}),
    ("multilingual-e5", {"query_prefix": "query: ", "passage_prefix": "passage: ",
                          "floor_search": None, "floor_ask": None,
                          "margin": 0.07, "z_min": 1.5}),
    ("e5-", {"query_prefix": "query: ", "passage_prefix": "passage: ",
              "floor_search": None, "floor_ask": None,
              "margin": 0.07, "z_min": 1.5}),
    ("bge-", {"query_prefix": "Represent this sentence for searching relevant passages: ",
               "passage_prefix": "", "floor_search": None, "floor_ask": None,
               "margin": 0.10, "z_min": 1.5}),
]
_DEFAULT_PROFILE = {"query_prefix": "", "passage_prefix": "",
                    "floor_search": None, "floor_ask": None,
                    "margin": 0.10, "z_min": 1.5}


# How alike two notes must be, on MiniLM's scale: config.py's defaults. A model on another scale has
# its own in its profile, used unless the person has set the key to something else.
CUTS = {"embed_related_threshold": 0.45, "embed_cluster_threshold": 0.55, "embed_confirm_band": 0.10,
        "embed_tag_assist": 0.20, "reminder_dupe_similarity": 0.68}


def cut(embedder, cfg: dict | None, key: str) -> float:
    chosen = (cfg or {}).get(key)
    own = ((getattr(embedder, "profile", None) or {}).get("cuts") or {}).get(key)
    if chosen is None or chosen == CUTS[key]:
        chosen = CUTS[key] if own is None else own
    return float(chosen)


def profile_for(model_name: str, overrides: dict | None = None) -> dict:
    name = (model_name or "").lower()
    prof = dict(_DEFAULT_PROFILE)
    for key, p in PROFILES:
        if key in name:
            prof = dict(p); break
    for k, v in (overrides or {}).items():
        if k in prof and v is not None:
            prof[k] = v
    return prof



def ready_tokenizer(tok, max_length=256):
    """A tokenizer that truncates to max_length and pads, under either tokenizers API.

    tokenizers 1.0 (Dec 2026) removed enable_truncation()/enable_padding(): truncation and padding are properties,
    and encoding happens on tok.compile(). Pip installs the newest release, so a fresh phone got 1.0 and the onnx
    embedder failed with "'Tokenizer' object has no attribute 'enable_truncation'". Both APIs return encodings with
    .ids and .attention_mask, which is all _onnx_run reads."""
    if hasattr(tok, "enable_truncation"):                    # tokenizers < 1.0
        tok.enable_truncation(max_length=max_length)
        tok.enable_padding()
        return tok
    from tokenizers import Padding, Truncation              # tokenizers >= 1.0
    tok.truncation = Truncation(max_length=max_length)
    tok.padding = Padding()
    return tok.compile()


# A throwaway child runs the same native math the daemon is about to run in-process: one numpy matrix multiply the
# size of the corpus and, for the onnx embedder, one full-length inference. If the child dies on a signal (SIGILL,
# SIGSEGV), doing that in the daemon would kill it too -- and runit would restart it into the same death every few
# seconds. Python exceptions in the child are not crashes and do not count.
CANARY = r"""
import sys
import numpy as np
a = np.random.default_rng(0).random((600, 384), dtype=np.float32)
s = a @ a.T
assert s.shape == (600, 600)
if len(sys.argv) > 1 and sys.argv[1]:
    import onnxruntime as ort
    ort.set_default_logger_severity(3)
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(sys.argv[1], sess_options=so, providers=["CPUExecutionProvider"])
    names = {i.name for i in sess.get_inputs()}
    ids = np.random.default_rng(1).integers(1000, 20000, size=(1, 256), dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
    if "token_type_ids" in names:
        feed["token_type_ids"] = np.zeros_like(ids)
    sess.run(None, feed)
print("ok")
"""


def native_math_ok(onnx_model: str | None = None, code: str = CANARY, timeout: float = 120.0):
    """(ok, why). False only when the child died on a signal; timeouts and exceptions count as ok."""
    import signal as _signal
    import subprocess
    import sys as _sys
    try:
        r = subprocess.run([_sys.executable, "-c", code, onnx_model or ""], capture_output=True,
                           timeout=timeout, env=dict(_os.environ))
    except subprocess.TimeoutExpired:
        return True, "timed out (not a crash)"
    except Exception as e:                                   # could not even start a child: do not block on it
        return True, f"not checked: {e}"
    if r.returncode < 0:
        sig = -r.returncode
        try:
            name = _signal.Signals(sig).name
        except ValueError:
            name = "?"
        return False, f"signal {sig} ({name})"
    return True, "ok" if r.returncode == 0 else f"exit {r.returncode} (not a crash)"

def model_folder(name: str, cache_dir: str | None = None) -> str:
    return _os.path.join(cache_dir or _os.path.expanduser("~/.cache/hg_embed"), "onnx", name.replace("/", "__"))


class Embedder:
    def __init__(self, model_name: str = "", cache_dir: str = "",
                 fallback_model: str = "", overrides: dict | None = None,
                 backend: str = "auto", onnx_dir: str = "", onnx_file: str = "model.onnx", calibrate: bool = True):
        self.backend = (backend or "auto").strip().lower()
        self.onnx_dir = (onnx_dir or "").strip()
        self.onnx_file = (onnx_file or "model.onnx").strip()
        self._kind = ""          # "onnx" | "st" once loaded
        self.model_name = em.canonical(model_name)
        self.fallback_model = em.canonical(fallback_model)
        self.calibrate, self._centres = calibrate, None
        self.wanted = ""         # the configured model, while another stands in until it is here (make_embedder)
        self.cache_dir = cache_dir or None
        self._overrides = overrides or {}
        self._model = None
        self._tried = False
        self.ok = False          # True once a model is loaded successfully
        self._dim = 0
        self.tag = self.model_name   # the model ACTUALLY loaded (set in _ensure)
        self.profile = profile_for(self.model_name, self._overrides)

    @property
    def dim(self) -> int:
        self._ensure()
        return self._dim

    # ── lazy load ─────────────────────────────────────────────────────────────
    def _ensure(self):
        if self._tried:
            return
        self._tried = True
        if not self.model_name:
            log.info("  embeddings: no embed_model configured — using lexical "
                     "similarity for relationships.")
            return
        from_tried = []
        for name in [self.model_name] + ([self.fallback_model] if self.fallback_model
                                         and self.fallback_model != self.model_name else []):
            if self._load(name):
                if name != self.model_name:
                    log.warning(f"  embeddings: '{self.model_name}' unavailable — "
                                f"using fallback '{name}'.")
                return
            from_tried.append(name)

    # ── ONNX backend (no PyTorch) ─────────────────────────────────────────────
    def _onnx_files(self, name: str):
        """Folder holding model + tokenizer.json, downloading them once if needed."""
        import urllib.request
        base = self.onnx_dir or model_folder(name, self.cache_dir)
        if name in em.MODELS and not self.onnx_dir:
            if not em.ready(name, base):
                log.info(f"  embeddings: downloading '{name}' (one time, about {em.MODELS[name]['mb']} MB)…")
                em.fetch(name, base)
            return _os.path.join(base, "model.onnx"), _os.path.join(base, "tokenizer.json")
        repo = name if "/" in name else f"sentence-transformers/{name}"
        want = [(self.onnx_file, f"onnx/{self.onnx_file}"), ("tokenizer.json", "tokenizer.json")]
        _os.makedirs(base, exist_ok=True)
        for local, remote in want:
            dst = _os.path.join(base, local)
            if _os.path.exists(dst) and _os.path.getsize(dst) > 0:
                continue
            url = f"https://huggingface.co/{repo}/resolve/main/{remote}"
            log.info(f"  embeddings: downloading {remote} (one time)…")
            tmp = dst + ".part"
            with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            _os.replace(tmp, dst)
        return _os.path.join(base, self.onnx_file), _os.path.join(base, "tokenizer.json")

    def _load_onnx(self, name: str) -> bool:
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError:
            log.info("  embeddings: onnxruntime/tokenizers not installed "
                     "(pip install onnxruntime tokenizers).")
            return False
        try:
            mpath, tpath = self._onnx_files(name)
            tok = ready_tokenizer(Tokenizer.from_file(tpath), 256)
            # Errors only: onnxruntime probes /sys/class/drm for GPUs, which a proot cannot read, and logs a
            # scary-looking "GPU device discovery failed" warning. We run on the CPU provider anyway.
            try:
                ort.set_default_logger_severity(3)
            except Exception:
                pass
            so = ort.SessionOptions()
            so.intra_op_num_threads = 1
            so.inter_op_num_threads = 1
            sess = ort.InferenceSession(mpath, sess_options=so, providers=["CPUExecutionProvider"])
            self.onnx_model_path = mpath
            # A trimmed tokenizer numbers its pieces anew; pieces.json has the model's own numbers.
            pj, pieces = _os.path.join(_os.path.dirname(tpath), "pieces.json"), None
            if _os.path.exists(pj):
                import json as _j
                with open(pj, encoding="utf-8") as f:
                    pieces = np.array(_j.load(f), dtype=np.int64)
            self._onnx = {"np": np, "tok": tok, "sess": sess, "pieces": pieces,
                          "inputs": {i.name for i in sess.get_inputs()}}
            self._model, self._kind, self.ok = True, "onnx", True
            self._dim = int(self._onnx_run("dimension probe").shape[-1])
            self._loaded_as(name)
            log.info(f"  embeddings: ready ({self._dim}-dim, '{name}', onnx — no PyTorch). "
                     "Relationships and search will use semantic similarity.")
            return True
        except Exception as e:
            self._model, self._kind, self.ok = None, "", False
            log.warning(f"  embeddings: onnx load of '{name}' failed: {e}.")
            return False

    def _onnx_run(self, text: str):
        o = self._onnx
        np = o["np"]
        enc = o["tok"].encode(text)
        ids = np.array([enc.ids], dtype=np.int64)
        if o.get("pieces") is not None:
            ids = o["pieces"][ids]
        mask = np.array([enc.attention_mask], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in o["inputs"]:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = o["sess"].run(None, feed)[0]                  # [1, L, dim]
        m = mask[..., None].astype(hidden.dtype)
        vec = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
        vec = vec[0]
        n = float(np.linalg.norm(vec))
        return vec / n if n > 0 else vec

    def _loaded_as(self, name: str):
        """Name the vectors after what made them: the model, and the offsets taken away if any."""
        self._centres = em.Centres.of(name) if self.calibrate else None
        self.tag = f"{name}/{self._centres.version}" if self._centres else name
        self.profile = profile_for(self.tag, self._overrides)

    def _load(self, name: str) -> bool:
        if self.backend in ("auto", "onnx") and self._load_onnx(name):
            return True
        if self.backend == "onnx":
            return False
        try:
            from sentence_transformers import SentenceTransformer
            log.info(f"  embeddings: loading '{name}' (first use)…")
            model = SentenceTransformer(em.MODELS.get(name, {}).get("torch", name), cache_folder=self.cache_dir)
            # Method was renamed get_sentence_embedding_dimension →
            # get_embedding_dimension in newer sentence-transformers. Prefer the
            # new name, fall back to the old for older installs.
            if hasattr(model, "get_embedding_dimension"):
                dim = int(model.get_embedding_dimension())
            else:
                dim = int(model.get_sentence_embedding_dimension())
            self._model, self._dim, self.ok, self._kind = model, dim, True, "st"
            self._loaded_as(name)
            log.info(f"  embeddings: ready ({dim}-dim, '{name}'). Relationships "
                     "and search will use semantic similarity.")
            return True
        except ImportError:
            # sentence-transformers is the last resort, not the advice: it pulls in PyTorch (~2 GB). The onnx path
            # above does the same job with onnxruntime + tokenizers (requirements.txt), so point there.
            log.warning("  embeddings: no local model loaded; using keyword similarity. For semantic search, "
                        "`pip install -r requirements.txt` (onnxruntime + tokenizers, no PyTorch); see the line "
                        "above if onnx failed.")
        except Exception as e:
            log.warning(f"  embeddings: failed to load '{name}': {e}.")
        return False

    def available(self) -> bool:
        if getattr(self, "_disabled", ""):
            return False
        self._ensure()
        return self.ok

    def disable(self, why: str):
        """Turn semantic mode off for this run: keyword similarity from here on."""
        self._disabled = why or "disabled"
        self.ok = False

    # ── encoding ──────────────────────────────────────────────────────────────
    def encode(self, text: str, kind: str = "passage") -> list[float] | None:
        """Return a unit-normalized embedding vector, or None if unavailable.

        kind: "passage" (a note / chunk being indexed — the default, so existing
        callers are unchanged) or "query" (a search/Ask question). Models trained
        with asymmetric prefixes need the right one on each side."""
        self._ensure()
        if not self.ok:
            return None
        try:
            pre = self.profile.get("query_prefix" if kind == "query" else "passage_prefix", "")
            vec = self._onnx_run(pre + text) if self._kind == "onnx" else \
                self._model.encode(pre + text, normalize_embeddings=True)
            if self._centres is not None:
                vec = self._centres.apply(vec, text, kind)
            return [float(x) for x in vec]
        except Exception as e:
            log.debug(f"embeddings: encode failed: {e}")
            return None


# ── Medha as the one embedding model on the phone ────────────────────────────
# Medha 0.35.0 serves EmbeddingGemma 2 at /v1/embeddings. Using it here would mean
# one search model on the phone for every app instead of one in each, at the
# price of search needing Medha to run. Whether it also finds more is what
# `hg_agent compare-search` measures. Same interface as Embedder (available,
# encode, tag, dim, profile), so the indexer, corpus and search sidecar use it
# unchanged.
_said = {"why": ""}          # the last reason logged: each try is a new object, and the same line every 15 minutes says nothing


class MedhaEmbedder:
    REPROBE_S = 600          # Medha down or without an embedding model: look again after this long

    def __init__(self, url: str, token: str = "", timeout: float = 20.0, overrides: dict | None = None):
        self.url = (url or "http://127.0.0.1:8080").rstrip("/")
        self.token = (token or "").strip()
        self.timeout = timeout
        self._overrides = overrides or {}
        self.ok = False
        self.tag = ""            # "medha:<model id>" once Medha has answered
        self._dim = 0
        self._next_probe = 0.0
        self.why = ""            # why it is not available, in words, for the log and the app
        self.on_miss = "search is keyword-only until it is back"
        self.profile = profile_for("medha:", self._overrides)

    @property
    def dim(self) -> int:
        self._ensure()
        return self._dim

    def _post(self, texts, kind):
        import json as _j, urllib.request as _u
        body = _j.dumps({"input": texts, "input_type": "query" if kind == "query" else "document"}).encode()
        h = {"Content-Type": "application/json", "X-Medha-Priority": "interactive" if kind == "query" else "batch"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        req = _u.Request(self.url + "/v1/embeddings", data=body, headers=h, method="POST")
        with _u.urlopen(req, timeout=self.timeout) as r:
            return _j.loads(r.read())

    def _ensure(self):
        import time as _t
        if self.ok or _t.monotonic() < self._next_probe:
            return
        self._next_probe = _t.monotonic() + self.REPROBE_S
        try:
            d = self._post(["probe"], "document")
            vec = d["data"][0]["embedding"]
            self.tag = "medha:" + str(d.get("model") or "embedding")
            self._dim = len(vec)
            self.ok = True
            self.why = _said["why"] = ""
            log.info(f"  embeddings: using Medha ({self.tag}, {self._dim} dims)")
        except Exception as e:
            code = getattr(e, "code", None)
            self.why = ("Medha has no embedding model loaded" if code == 501 else
                        "Medha doesn't know this token (set medha_token)" if code == 401 else
                        "Medha doesn't let the agent use its search model (in Medha: Apps, this agent, tick Knowledge)" if code == 403 else
                        f"Medha is not reachable ({e})")
            # In "auto" mode make_embedder falls back to the built-in model, so it
            # blanks this note and says what happens instead.
            line = self.why + (f"; {self.on_miss}" if self.on_miss else "")
            if line != _said["why"]:
                _said["why"] = line
                log.info(f"  embeddings: {line}")

    def available(self) -> bool:
        if getattr(self, "_disabled", ""):
            return False
        self._ensure()
        return self.ok

    def disable(self, why: str):
        """Turn semantic mode off for this run: keyword similarity from here on."""
        self._disabled = why or "disabled"
        self.ok = False

    def encode(self, text: str, kind: str = "passage") -> list[float] | None:
        self._ensure()
        if not self.ok:
            return None
        try:
            v = [float(x) for x in self._post([text], kind)["data"][0]["embedding"]]
        except Exception as e:
            log.debug(f"embeddings: Medha encode failed: {e}")
            return None
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


def _index_model(db_path: str) -> str:
    """The model the stored vectors were made with, as the index records it."""
    import json as _j, sqlite3 as _sq
    try:
        con = _sq.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT value FROM settings WHERE key='embed_active'").fetchone()
        finally:
            con.close()
        return (_j.loads(row[0]) or {}).get("model", "") if row else ""
    except Exception:
        return ""


def _on_disk(name: str, cache_dir: str | None) -> bool:
    d = model_folder(name, cache_dir)
    return all(_os.path.exists(_os.path.join(d, f)) for f in ("model.onnx", "tokenizer.json"))


def local_embedder(cfg: dict, overrides: dict | None = None, name: str | None = None) -> Embedder:
    """embed_model (or `name`, alone) in this process."""
    return Embedder(name or cfg.get("embed_model", ""), cfg.get("embed_cache_dir", ""),
                    fallback_model="" if name else cfg.get("embed_model_fallback", ""),
                    backend=cfg.get("embed_backend", "auto"), onnx_dir=cfg.get("embed_onnx_dir", ""), overrides=overrides)


def measured(name_or_embedder) -> bool:
    """Were this model's scores measured on notes like these (a profile with "meaning")? Ask, links,
    reminders and the older note shown while writing all go by such scores."""
    prof = getattr(name_or_embedder, "profile", None)
    return bool((prof if prof is not None else profile_for(em.canonical(name_or_embedder or "") + "/")).get("meaning"))


def make_embedder(cfg: dict, overrides: dict | None = None):
    """The embedder this run uses. embed_provider:
      "local"  embed_model in this process.
      "medha"  Medha's /v1/embeddings only.
      "auto"   embed_model, when its scores were measured (the default is): it never leaves such a
               model for Medha's by itself, because that re-indexes every note onto scores nobody
               has checked. With another embed_model: Medha's when it answers with one, else local.
               Sticky: once the index was built with Medha, a Medha that is briefly down at
               start-up is waited for (keyword search meanwhile) rather than swapped for the
               local model, which would re-embed every note twice over.
    To compare the two on this phone: hg_agent compare-search
    embeddings_enabled=false: no model at all (keyword-only), as before."""
    on = str(cfg.get("embeddings_enabled", True)).lower() not in ("false", "0", "no", "off")
    provider = str(cfg.get("embed_provider", "auto")).strip().lower()

    def local():
        e = local_embedder(cfg, overrides) if on else Embedder("")
        want, spare = e.model_name, e.fallback_model
        if want in em.MODELS and e.backend != "sentence-transformers" and not e.onnx_dir and spare \
                and not em.ready(want, model_folder(want, e.cache_dir)) and _on_disk(spare, e.cache_dir):
            # Not downloaded yet: go on with the one that is, so search doesn't wait for 135 MB.
            # The daemon fetches the other in the background and moves over (_maybe_wanted_embedder).
            e = local_embedder(cfg, overrides, spare)
            e.wanted = want
        return e
    if not on or provider == "local":
        return local()
    on_medha = _index_model(cfg.get("db_path", "")).startswith("medha:")
    if provider != "medha" and measured(cfg.get("embed_model", "")) and not on_medha:
        return local()
    m = MedhaEmbedder(cfg.get("medha_url", ""), cfg.get("medha_token", ""),
                      timeout=float(cfg.get("embed_medha_timeout_s", 20)), overrides=overrides)
    if provider != "medha":
        m.on_miss = ""
    if provider == "medha" or m.available():
        return m
    if on_medha:
        log.info("  embeddings: the index was built with Medha; waiting for it rather than switching models"
                 " (keyword search until it is back)")
        return m
    if m.why:
        log.info("  embeddings: using the built-in model instead (Medha's chat model stays as it is)")
    return local()


# ── Embedding storage codec ──────────────────────────────────────────────────
# Embeddings persist to notes.embedding. Historically that was a JSON array of
# floats (~7.9 KB per 384-dim vector) which is both bloated (790 MB at 100k
# notes) and slow to parse (json.loads is ~200x slower than reading raw bytes).
# We now store a compact little-endian float32 BLOB (~1.5 KB), 5x smaller and
# far faster to read. decode_embedding accepts BOTH formats so old JSON rows
# keep working until re-embedded — the read path never breaks on legacy data.
import struct as _struct


def encode_embedding(vec) -> bytes:
    """Pack a float vector into a little-endian float32 blob for storage."""
    return _struct.pack(f"<{len(vec)}f", *[float(x) for x in vec])


def decode_embedding(raw):
    """Decode a stored embedding to a list[float]. Accepts the new float32 blob
    (bytes) OR a legacy JSON string. Returns None if it can't be read, so the
    caller falls back cleanly (recompute / skip).
    """
    if raw is None:
        return None
    # New format: raw bytes = float32 blob.
    if isinstance(raw, (bytes, bytearray, memoryview)):
        b = bytes(raw)
        if len(b) % 4 != 0:
            return None
        try:
            return list(_struct.unpack(f"<{len(b)//4}f", b))
        except Exception:
            return None
    # Legacy format: JSON string.
    if isinstance(raw, str):
        try:
            import json as _j
            v = _j.loads(raw)
            return [float(x) for x in v] if isinstance(v, list) else None
        except Exception:
            return None
    # Already a list (in-memory).
    if isinstance(raw, list):
        return raw
    return None


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two vectors (assumed roughly unit-norm, but we
    normalize defensively)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


# ── Vectorised similarity ────────────────────────────────────────────────────
# The scalar cosine() above is three pure-Python loops over 384 floats, run once
# per PAIR. That is the single biggest scaling ceiling in the correlation engine:
# comparing one note against N others costs N Python loops. numpy does the same
# arithmetic as one BLAS call, ~13x faster at 2k notes and the gap widens with N.
#
# numpy is optional: it arrives with sentence-transformers, but a lexical-only
# install may not have it. Same fail-safe posture as the model itself — if it is
# missing we fall back to the scalar path and nothing breaks.
try:
    import numpy as _np
    HAVE_NUMPY = True
except Exception:                                    # pragma: no cover
    _np = None
    HAVE_NUMPY = False


def as_matrix(vectors: list[list[float]]):
    """Stack unit-norm embeddings into one (N, dim) float32 matrix.

    Returns None when numpy is unavailable or the input is empty/ragged, so
    callers can fall back to the scalar path.
    """
    if not HAVE_NUMPY or not vectors:
        return None
    try:
        dim = len(vectors[0])
        if any(v is None or len(v) != dim for v in vectors):
            return None                              # ragged → not stackable
        return _np.asarray(vectors, dtype=_np.float32)
    except Exception:
        return None


def cosine_batch(query: list[float], matrix) -> list[float] | None:
    """Cosine of `query` against EVERY row of `matrix`, in one operation.

    Embeddings from Embedder.encode() are already unit-normalised
    (normalize_embeddings=True), so cosine reduces to a dot product. We still
    normalise defensively — a vector loaded from an older store, or a lexical
    vector, may not be unit-norm, and silently returning wrong scores would be
    far worse than the negligible cost of checking.
    """
    if matrix is None or not HAVE_NUMPY or not query:
        return None
    try:
        # float64 + scrub: the same hardening as the cluster matmul. Real MiniLM
        # vectors can carry a zero-norm row or float32 values that overflow when
        # squared, which produce divide-by-zero / overflow warnings and NaN
        # scores. Compute in float64, remove non-finite values, floor the norms
        # with an epsilon (not exact ==0), and clip the result to a valid cosine
        # range so a bad row can never poison the ranking.
        q = _np.asarray(query, dtype=_np.float64)
        m = _np.asarray(matrix, dtype=_np.float64)
        if q.shape[0] != m.shape[1]:
            return None
        q = _np.nan_to_num(q, nan=0.0, posinf=0.0, neginf=0.0)
        m = _np.nan_to_num(m, nan=0.0, posinf=0.0, neginf=0.0)
        qn = _np.linalg.norm(q)
        qn = qn if qn >= 1e-12 else 1.0
        rn = _np.linalg.norm(m, axis=1)
        rn = _np.where(rn < 1e-12, 1.0, rn)
        sims = _np.nan_to_num((m @ q) / (rn * qn), nan=0.0)
        return _np.clip(sims, -1.0, 1.0).tolist()
    except Exception:
        return None
