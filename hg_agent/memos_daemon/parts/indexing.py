"""Embeddings and the search index: reindex, backfill, embed sidecar."""
import time, threading

from ..logging_setup import log
from ..marks import words as note_words


class IndexingMixin:
    """Embeddings and the search index: reindex, backfill, embed sidecar."""

    # ── Legacy polling mode (unchanged behaviour) ────────────────────────────
    def _index_quietly(self, note_id: str):
        """Best-effort passage index for one note; never raises."""
        try:
            if self._backend == "quicksilver" and self.embedder and self.embedder.available():
                self.memos.index_note_chunks(note_id)
        except Exception as e:
            log.debug(f"chunk index skipped for {note_id}: {e}")

    def _publish_embed_active(self):
        """Tell the app (separate process) which model the index uses and how to
        gate its scores, so both sides always rank in the same vector space."""
        e = self.embedder
        if not (e and e.available()):
            return
        try:
            self.memos.set_embed_active({
                "model": e.tag, "dim": e.dim,
                "profile": {k: e.profile.get(k) for k in
                            ("floor_search", "floor_ask", "margin", "z_min", "meaning", "recall")},
            })
        except Exception as ex:
            log.warning(f"could not publish embed_active: {ex}")

    def _reindex_one(self, nid: str):
        """Bring one note fully onto the active model: note-level vector (for
        relationships) and passage chunks (for search / Ask)."""
        db = self.memos._db()
        r = db.execute("SELECT body, embedding, embed_model FROM notes WHERE id=?", (nid,)).fetchone()
        if r is None:
            return
        have = r["embed_model"] or ("all-MiniLM-L6-v2" if r["embedding"] else None)
        if r["embedding"] and have == self.embedder.tag:
            # Note-level vector is already from this model: don't rewrite it
            # (just make sure it is tagged), only (re)build the passages.
            if r["embed_model"] != self.embedder.tag:
                db.execute("UPDATE notes SET embed_model=? WHERE id=?", (self.embedder.tag, nid))
                db.commit()
            self.memos.index_note_chunks(nid, force=True)
            return
        tags = [x["tag"] for x in db.execute(
            "SELECT tag FROM tags WHERE note_id=? ORDER BY tag", (nid,))]
        e = db.execute("SELECT title, summary FROM enrichments WHERE note_id=? "
                       "ORDER BY enriched_at DESC, rowid DESC LIMIT 1", (nid,)).fetchone()
        text = self.memos._embed_text((e["title"] if e else "") or "", tags,
                                      (e["summary"] if e else "") or "", note_words(r["body"]))
        if text.strip():
            vec = self.embedder.encode(text, kind="passage")
            if vec is not None:
                self.memos.store_embedding(
                    nid, vec.tolist() if hasattr(vec, "tolist") else list(vec))
        self.memos.index_note_chunks(nid, force=True)

    def _reindex_check(self, nid: str, failed: bool = False):
        """A note that still has no chunks after an attempt is not stuck for ever: after three tries in this
        run it is marked as skipped, so the work list drains and the progress bar can finish. An edit retries it."""
        db = self.memos._db()
        tag = getattr(self.embedder, "tag", "")
        ok = db.execute("SELECT 1 FROM note_chunks WHERE note_id=? AND model=? LIMIT 1", (nid, tag)).fetchone() or \
            db.execute("SELECT 1 FROM index_skips WHERE note_id=? AND model=? LIMIT 1", (nid, tag)).fetchone()
        fails = getattr(self, "_reindex_fails", None)
        if fails is None:
            fails = self._reindex_fails = {}
        if ok and not failed:
            fails.pop(nid, None)
            return
        fails[nid] = fails.get(nid, 0) + 1
        if fails[nid] >= 3:
            self.memos.mark_index_skip(nid, "failed")
            fails.pop(nid, None)
            log.warning(f"  🔎 note {nid} could not be indexed after 3 tries; counting it as done (an edit retries)")

    def _reindex_batch(self, max_seconds: float = 20.0, limit: int = 25) -> int:
        """Index notes that lack chunks from the active model, in small
        time-boxed slices so a model switch or first install never monopolises
        the phone. Yields to the thermal guard and to real work in the queue."""
        if not (self._backend == "quicksilver" and self.embedder and self.embedder.available()):
            return 0
        behind = self._index_behind()
        if behind:                                 # a new model: search by meaning is waiting for this
            max_seconds, limit = max(max_seconds, 45.0), max(limit, 5000)
        done, t0 = 0, time.time()
        for nid in self.memos.notes_needing_index(limit):
            if not self.running or time.time() - t0 > max_seconds:
                break
            try:
                if self.cfg.get("thermal_enabled") and self.thermal.read_celsius() is not None \
                        and self.thermal.read_celsius() >= self.cfg.get("thermal_hot_celsius", 47):
                    break
                if hasattr(self, "_q") and self._q.qsize() > 0:
                    break                      # enrichment / Ask come first
                self._reindex_one(nid); done += 1
                self._reindex_check(nid)
            except Exception as e:
                log.warning(f"reindex failed for {nid}: {e}")
                if "locked" in str(e).lower():
                    break                          # the app is writing; try again next minute, not a bad note
                try:
                    self._reindex_check(nid, failed=True)   # three real failures and it is counted, not retried for ever
                except Exception:
                    pass
                continue
        if done:
            p = self.memos.index_progress()
            log.info(f"  🔎 indexed {done} note(s) — {p['done']}/{p['total']} on '{p['model']}'")
        if behind and not self.memos.notes_needing_index(1):
            self._index_catching_up = False
            self._corpus_cache, self._corpus_dirty = None, True
            self._update_connections()             # once, with every note on the new model
        return done

    def _index_behind(self) -> bool:
        """Most notes still have the last model's vectors (a new model, a first import). Related notes
        wait for the index then: working them out now would run the model on every note, twice."""
        if getattr(self, "_index_catching_up", None) is None:
            self._index_catching_up = False
            if getattr(self, "_backend", "") == "quicksilver" and getattr(self, "embedder", None) and self.embedder.available():
                p = self.memos.index_progress()
                self._index_catching_up = p["total"] > 20 and p["done"] < 0.8 * p["total"]
        return self._index_catching_up

    def _use_embedder(self, new) -> None:
        """Move search to another model. Each note is found by its words until its turn comes."""
        self.embedder = self.memos.embedder = new
        self._corpus_cache, self._corpus_dirty, self._index_catching_up = None, True, None
        self._publish_embed_active()
        self._start_embed_sidecar()                # no-op when it is already running

    def _maybe_wanted_embedder(self) -> bool:
        """embed_model wasn't on the phone at start-up, so another stands in (make_embedder). Fetch it
        in the background, try it in a throwaway process, then move over."""
        from .. import embed_models as em
        from ..embeddings import local_embedder, model_folder, native_math_ok
        want = getattr(self.embedder, "wanted", "") if self.embedder is not None else ""
        if self._backend != "quicksilver" or not want:
            return False
        folder, st = model_folder(want, self.embedder.cache_dir), self.__dict__.setdefault("_fetching", {"at": 0.0, "said": ""})
        if not em.ready(want, folder):
            if (st.get("thread") and st["thread"].is_alive()) or time.monotonic() < st["at"]:
                return False
            st["at"] = time.monotonic() + self.UPGRADE_EVERY_S

            def get():
                try:
                    em.fetch(want, folder, stop=lambda: not self.running)
                    log.info(f"  🔎 '{want}' is downloaded; search moves to it in a minute")
                    st["at"] = 0.0
                except Exception as e:
                    if str(e) != st["said"]:       # the same reason every 15 minutes says nothing new
                        st["said"] = str(e)
                        log.warning(f"  🔎 '{want}' could not be downloaded ({e}); trying again every 15 minutes, "
                                    f"'{self.embedder.tag}' until then")
            if not st["said"]:
                log.info(f"  🔎 downloading '{want}' in the background, once (about {em.MODELS[want]['mb']} MB)")
            st["thread"] = threading.Thread(target=get, name="embed-fetch", daemon=True)
            st["thread"].start()
            return False
        new = local_embedder(self.cfg, self.embedder._overrides, want)
        ok, why = (False, "it did not load") if not new.available() else native_math_ok(getattr(new, "onnx_model_path", None))
        if not ok:
            self.embedder.wanted = ""              # not again in this run
            log.warning(f"  🔎 '{want}' does not run here ({why}); staying with '{self.embedder.tag}'")
            return False
        log.info(f"  🔎 search moves to '{new.tag}', which reads Telugu and English; notes are re-indexed in the background")
        self._use_embedder(new)
        return True

    def _background_ok(self) -> bool:
        """Is this a good moment for work nobody is waiting for? Not while something is queued, not on
        a hot phone, and not when it would mean loading the built-in model (AutoEngine.background_ok)."""
        if hasattr(self, "_q") and self._q.qsize() > 0:
            return False
        try:
            t = self.thermal.read_celsius() if self.cfg.get("thermal_enabled") else None
            if t is not None and t >= self.cfg.get("thermal_hot_celsius", 47):
                return False
        except Exception:
            pass
        ok = getattr(self.gemma, "background_ok", None)
        return bool(ok()) if callable(ok) else True

    def _changes_batch(self, max_seconds: float = 25.0, limit: int = 2) -> int:
        """Compare a few new notes with the older ones closest to them (evolve.py): did the person
        change something they wrote before? One short model call per pair, each pair once."""
        if self._backend != "quicksilver" or not self.cfg.get("changes_enabled", True):
            return 0
        from .. import evolve
        from ..embeddings import cut
        from datetime import datetime
        db = self.memos._db()
        evolve.ensure(db)
        # The cut-off for a link is the search model's own; only a model that reads both languages
        # can say that a Telugu and an English note are about the same thing.
        rel = cut(self.embedder, self.cfg, "embed_related_threshold")
        across = bool((getattr(self.embedder, "profile", None) or {}).get("meaning"))
        if not getattr(self, "_changes_rechecked", False):   # once a run, and it needs no model
            self._changes_rechecked = True
            gone, n = evolve.recheck(db, rel, across)
            if gone:
                log.info(f"  🔀 {gone} of {n} waiting 'Changed your mind?' question(s) withdrawn: not your own words, or not about the same thing")
        if not self._background_ok():
            return 0
        fails = getattr(self, "_changes_fails", None)
        if fails is None:
            fails = self._changes_fails = {}
        # Finding the pairs reads and compares hundreds of notes. Once every pair is done, don't look
        # again until something a pair is made from has changed (or the day has).
        state = evolve.state(db, datetime.now().astimezone())
        if state == getattr(self, "_changes_idle", None):
            return 0
        n, t0 = 0, time.time()
        pairs = evolve.candidates(db, datetime.now().astimezone(), limit, rel, across)
        if not pairs:
            self._changes_idle = state
        for old, new, h in pairs:
            if not self.running or time.time() - t0 > max_seconds or not self._background_ok():
                break
            raw = (self.gemma.complete(evolve.build_prompt(old, new), max_tokens=120, system_prompt=evolve.PROMPT) or "").strip()
            if not raw:                            # no answer: try later, three times, then let it go
                k = (old["id"], new["id"])
                fails[k] = fails.get(k, 0) + 1
                if fails[k] < 3:
                    break
                fails.pop(k, None)
            found = evolve.parse(raw, old, new, across and evolve.linked(db, old["id"], new["id"], rel))
            evolve.store(db, old, new, h, found)
            n += 1
            if found:
                log.info(f"  🔀 {new['id']} changes {old['id']}: {found['topic'] or found['after']}")
        return n

    # For an embed_model whose scores nobody measured (MiniLM, which reads no Telugu): a Medha with an
    # embedding model is the better choice, also when it came up after the agent. A measured model,
    # or one that is still being fetched, is never left like this (embeddings.make_embedder).
    UPGRADE_EVERY_S, UPGRADE_AFTER_S = 900, 3600

    def _maybe_upgrade_embedder(self, now: float | None = None) -> bool:
        """Move search to Medha's embedding model once Medha has been answering steadily for an hour.
        The index is then rebuilt in the background, a few notes at a time, like any model change."""
        from ..embeddings import MedhaEmbedder, measured
        now = time.monotonic() if now is None else now
        if (self._backend != "quicksilver" or self.embedder is None or isinstance(self.embedder, MedhaEmbedder)
                or str(self.cfg.get("embed_provider", "auto")).strip().lower() != "auto"
                or str(self.cfg.get("embeddings_enabled", True)).lower() in ("false", "0", "no", "off")
                or measured(self.embedder) or getattr(self.embedder, "wanted", "")
                or now < getattr(self, "_emb_next", 0.0)):
            return False
        self._emb_next = now + self.UPGRADE_EVERY_S
        m = self._medha_embedder()
        if not m.available():
            self._emb_since = None
            return False
        since = getattr(self, "_emb_since", None)
        if since is None:
            self._emb_since = now
            return False
        if now - since < self.UPGRADE_AFTER_S:
            return False
        log.info(f"  🔎 Medha has been up for an hour: search moves to its model ({m.tag}), which reads Telugu too")
        self._use_embedder(m)
        return True

    def _waiting_for_medha(self) -> bool:
        """The index was built with Medha's model and Medha isn't up yet: keywords until it is."""
        from ..embeddings import MedhaEmbedder
        e = self.embedder
        w = isinstance(e, MedhaEmbedder) and not getattr(e, "_disabled", "") and not e.available()
        if w:
            log.info("  🔎 meaning search is waiting for Medha; keywords until then")
        return w

    def _medha_embedder(self):
        from ..embeddings import MedhaEmbedder
        m = MedhaEmbedder(self.cfg.get("medha_url", ""), self.cfg.get("medha_token", ""),
                          timeout=float(self.cfg.get("embed_medha_timeout_s", 20)),
                          overrides={k: self.cfg.get("embed_" + k) for k in ("floor_search", "floor_ask", "margin", "z_min")})
        m.on_miss = ""
        return m

    def _about_batch(self, max_seconds: float = 25.0, limit: int = 4) -> int:
        """Write what a few notes are about, in search words (about.py), in a time-boxed
        slice: yields to queued work (enrichment, Ask) and to the thermal guard, like
        the index catch-up. Each note is then re-indexed with those words."""
        if self._backend != "quicksilver" or not self.cfg.get("about_enabled", True) or not self._background_ok():
            return 0
        from .. import about
        done, t0 = 0, time.time()
        fails = getattr(self, "_about_fails", None)
        if fails is None:
            fails = self._about_fails = {}
        for nid in self.memos.notes_needing_about(limit):
            if not self.running or time.time() - t0 > max_seconds:
                break
            if hasattr(self, "_q") and self._q.qsize() > 0:
                break                          # the person's own work comes first
            try:
                if self.cfg.get("thermal_enabled") and self.thermal.read_celsius() is not None \
                        and self.thermal.read_celsius() >= self.cfg.get("thermal_hot_celsius", 47):
                    break
                src = self.memos.about_source(nid)
                if not src:
                    continue
                h = about.src_hash(src["title"], src["summary"], src["tags"], src["body"])
                raw = self.gemma.complete(about.build_prompt(src["title"], src["tags"], src["summary"], src["body"]),
                                          max_tokens=160, system_prompt=about.ABOUT_PROMPT)
                if not (raw or "").strip():
                    # The model didn't answer (busy, away). Try again later; after three
                    # tries keep the title and summary alone, so the list drains.
                    fails[nid] = fails.get(nid, 0) + 1
                    if fails[nid] < 3:
                        break
                    fails.pop(nid, None)
                aka, exp = about.parse(raw, src["body"], src["title"])
                self.memos.write_about(nid, aka, exp, about.compose_text(src["title"], src["summary"], aka, exp), h,
                                       getattr(self.gemma, "name", type(self.gemma).__name__))
                done += 1
                self._index_quietly(nid)       # the passages carry the new words
            except Exception as e:
                log.warning(f"about-words failed for {nid}: {e}")
                if "locked" in str(e).lower():
                    break
        if done:
            log.info(f"  🏷  search words for {done} note(s)")
        return done

    def _backfill_embeddings(self):
        """Startup: publish the active model, then index. The first slice runs
        inline (so a small corpus is searchable immediately); the rest continues
        in the background loop."""
        self._publish_embed_active()
        self._reindex_batch(max_seconds=float(self.cfg.get("reindex_boot_seconds", 30)),
                                limit=int(self.cfg.get("reindex_boot_limit", 50)))
        p = self.memos.index_progress()
        log.info(f"  🔎 retrieval index: {p['done']}/{p['total']} notes on '{p['model']}'"
                 + ("" if p["done"] >= p["total"] else " (continuing in background)"))

    def _start_embed_sidecar(self):
        """Tiny HTTP endpoint (default :5232) that embeds a query string, so the
        PWA can run semantic search without loading its own model. Localhost
        only, single purpose, no state. Runs in a daemon thread."""
        if getattr(self, "_sidecar_on", False):
            return
        self._sidecar_on = True
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import json as _j
        agent = self                       # not the embedder itself: it can change (_maybe_upgrade_embedder)
        port = int(self.cfg.get("embed_sidecar_port", 5232))

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    req = _j.loads(self.rfile.read(n))
                    text = req.get("text", "")
                    kind = "passage" if req.get("kind") == "passage" else "query"
                    embedder = agent.embedder
                    vec = embedder.encode(text, kind=kind) if text else None
                    body = _j.dumps({"embedding": [float(x) for x in vec] if vec is not None else None,
                                     "model": embedder.tag, "dim": embedder.dim})
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body.encode())
                except Exception as e:
                    self.send_response(500); self.end_headers()
                    self.wfile.write(_j.dumps({"error": str(e)}).encode())

        def _serve():
            try:
                HTTPServer(("127.0.0.1", port), H).serve_forever()
            except Exception as e:
                log.warning(f"embed sidecar failed to start on :{port}: {e}")

        threading.Thread(target=_serve, name="embed-sidecar", daemon=True).start()
        log.info(f"  🔎 embed sidecar on 127.0.0.1:{port} (semantic search ready)")
