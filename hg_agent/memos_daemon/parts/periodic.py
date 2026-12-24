"""Scheduled work: daily brief, weekly digest, duplicate scan, consolidation, telemetry."""
from ..logging_setup import log
from ..engine import _cfg_bool
from ..anchor import _now_iso
from ..version import AGENT_VERSION


class PeriodicMixin:
    """Scheduled work: daily brief, weekly digest, duplicate scan, consolidation, telemetry."""

    def _maybe_daily_brief(self, min_interval_h: float = 20.0):
        """Once a day (or when asked), one thought about what the person has been writing,
        and a question their notes could answer (daybrief.py). What is due and when is
        not in it: the app lists that itself, from the data. settings['daily_brief']."""
        if self._backend != "quicksilver":
            return
        import json as _j, time as _t
        db = self.memos._db()
        forced = db.execute(
            "SELECT value FROM settings WHERE key='brief_refresh_requested'").fetchone()
        force = bool(forced and forced["value"] == "1")
        # Respect the brief_mode preference: in 'ondemand' mode the brief is only
        # composed when the user explicitly taps Refresh (force). No idle work.
        if not force:
            try:
                if self._user_prefs().get("brief_mode", "ondemand") == "ondemand":
                    return
            except Exception:
                pass
        row = db.execute("SELECT value FROM settings WHERE key='daily_brief'").fetchone()
        if row and not force:
            try:
                prev = _j.loads(row["value"])
                if prev.get("ts") and (_t.time() - prev["ts"]) < min_interval_h * 3600:
                    return
            except Exception:
                pass
        if force:
            db.execute("UPDATE settings SET value='0' WHERE key='brief_refresh_requested'")
            db.commit()
        from datetime import datetime as _dt
        from .. import daybrief
        g = daybrief.gather(db, _dt.now().astimezone())
        if not g["recent"]:
            # Nothing written lately, so nothing to think about; the app says so when it was asked for.
            if force:
                self._store_brief(db, {"ts": _t.time(), "v": 2, "thought": "", "ask": "", "notes": [], "why": "quiet"})
            return
        material = daybrief.build_prompt(g)
        try:
            raw = (self.gemma.complete(material, max_tokens=140, system_prompt=daybrief.PROMPT) or "").strip()
        except Exception as e:
            log.debug(f"brief generation failed: {e}")
            return
        if not raw:
            return                                 # the model didn't answer: keep what is there
        out = daybrief.parse(raw, material)
        if not out["thought"] and not force:
            log.info("  📰 the brief's thought didn't hold up against the notes; keeping the last one")
            self._store_brief(db, None)
            return
        self._store_brief(db, {"ts": _t.time(), "v": 2, "thought": out["thought"], "ask": out["ask"],
                               "notes": g["ids"][:12], "note_count": len(g["recent"]),
                               "why": "" if out["thought"] else "unsure",
                               "text": out["thought"]})
        log.info(f"  📰 daily brief: a thought from {len(g['recent'])} recent and {len(g['older'])} older note(s)")

    def _store_brief(self, db, obj):
        """Save the brief; None only moves its clock, so a rejected thought isn't retried every minute.
        updated_at stays: the app shows it as the thought's age, and an old thought isn't new again."""
        import json as _j, time as _t
        if obj is None:
            row = db.execute("SELECT value FROM settings WHERE key='daily_brief'").fetchone()
            try:
                obj = _j.loads(row["value"]) if row else {}
            except Exception:
                obj = {}
            obj["ts"] = _t.time()
            if row:
                db.execute("UPDATE settings SET value=? WHERE key='daily_brief'", (_j.dumps(obj, ensure_ascii=False),))
                db.commit()
                return
        db.execute(
            "INSERT INTO settings (key, value) VALUES ('daily_brief', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (_j.dumps(obj, ensure_ascii=False),))
        db.commit()

    def _maybe_weekly_digest(self):
        """Once a week (default Sunday 18:00 local), write the 'Your week' digest the
        app shows on the home screen. Also runs when the user taps Refresh."""
        if self._backend != "quicksilver" or not self.cfg.get("digest_enabled", True):
            return
        import json as _j
        from datetime import datetime as _dt
        from .. import insights
        db = self.memos._db()
        now = _dt.now()
        if not insights.due(db, now, int(self.cfg.get("digest_weekday", 6)), int(self.cfg.get("digest_hour", 18))):
            return
        if self.cfg["thermal_enabled"] and not self.thermal.wait_until_cool(lambda: self.running):
            return
        obj = insights.compose_digest(db, now, complete=self.gemma.complete)
        db.execute("UPDATE settings SET value='0' WHERE key='digest_refresh_requested'")
        if obj is None:
            db.commit(); return
        db.execute("INSERT INTO settings (key, value) VALUES ('weekly_digest', ?) ON CONFLICT(key) "
                   "DO UPDATE SET value=excluded.value, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                   (_j.dumps(obj),))
        db.commit()
        log.info(f"  🗓 weekly digest ready ({obj['generated_by']}, {obj['counts']['notes']} notes)")

    def _maybe_find_duplicates(self):
        """Hourly: record likely duplicate notes for the app's merge suggestions."""
        if self._backend != "quicksilver" or not self.cfg.get("duplicates_enabled", True):
            return
        from .. import insights
        n = insights.find_duplicates(self.memos._db(), float(self.cfg.get("dup_min_score", 0.85)))
        if n:
            log.info(f"  ⧉ {n} possible duplicate pair(s) found")

    def _consume_polish_request(self, name: str) -> bool:
        """Return True if the user requested an on-demand polish for this note,
        clearing the one-shot flag so it fires exactly once. Stateless by design
        — no flag lingers to accidentally re-polish on future enrichments."""
        try:
            db = self.memos._db()
            row = db.execute("SELECT value FROM settings WHERE key=?",
                             (f"polish_once:{name}",)).fetchone()
            requested = bool(row and row["value"] == "1")
            if requested:
                db.execute("DELETE FROM settings WHERE key=?", (f"polish_once:{name}",))
                db.commit()
            return requested
        except Exception as e:
            log.debug(f"polish flag check failed for {name}: {e}")
            return False

    def _user_prefs(self):
        """Read user preferences (JSON) from the shared settings table."""
        import json as _j
        defaults = {"enrich_min_words": 6, "summary_mode": "long",
                    "summary_min_words": 100, "brief_mode": "ondemand",
                    "followups": "on", "sms": "off"}
        try:
            row = self.memos._db().execute(
                "SELECT value FROM settings WHERE key='user_prefs'").fetchone()
            if row:
                defaults.update(_j.loads(row["value"]) or {})
        except Exception:
            pass
        return defaults

    def _maybe_consolidation(self):
        """Notice a theme: a tag with 4+ notes this week. The app offers to write them up
        (its Write from tags does the drafting, within the model's limits and with sources).
        A tag the person has answered about is left alone for two weeks."""
        if self._backend != "quicksilver":
            return
        import json as _j, time as _t
        db = self.memos._db()
        read = lambda k: (db.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone() or [None])[0]
        try:
            if _t.time() - float((_j.loads(read("consolidation_offer") or "{}")).get("ts") or 0) < 24 * 3600:
                return
        except Exception:
            pass
        try:
            answered = _j.loads(read("consolidation_answered") or "{}")
        except Exception:
            answered = {}
        # ISO text against ISO text: datetime('now') has a space where the notes have a T, so
        # the old comparison let an extra day in.
        ago = lambda d: _t.strftime("%Y-%m-%dT%H:%M:%S.000Z", _t.gmtime(_t.time() - d * 86400))
        rows = db.execute(
            "SELECT t.tag, COUNT(DISTINCT t.note_id) c FROM tags t JOIN notes n ON n.id=t.note_id "
            "WHERE n.created_at >= ? AND n.is_daily=0 AND n.hidden=0 AND n.archived=0 "
            "GROUP BY t.tag HAVING c >= 4 ORDER BY c DESC, t.tag LIMIT 12", (ago(7),)).fetchall()
        pick = next((r for r in rows if (answered.get(r["tag"]) or "") < ago(14)), None)
        if not pick:
            if read("consolidation_offer"):
                db.execute("DELETE FROM settings WHERE key='consolidation_offer'"); db.commit()
            return
        offer = {"tag": pick["tag"], "note_count": pick["c"], "ts": _t.time()}
        db.execute(
            "INSERT INTO settings (key, value) VALUES ('consolidation_offer', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (_j.dumps(offer, ensure_ascii=False),))
        db.commit()
        log.info(f"  🧩 theme this week: #{pick['tag']} ({pick['c']} notes)")

    def _telemetry(self) -> dict:
        """Snapshot for the PWA Pulse dashboard: thermal, timing, counts, model."""
        stats = self.state.stats() if hasattr(self.state, "stats") else {}
        metrics = self.state.metrics() if hasattr(self.state, "metrics") else {}
        m = {**stats, **metrics}   # counts live in stats, latencies in metrics
        try:
            t = self.thermal.read_celsius()
        except Exception:
            t = None
        thermal_state = "cool"
        if t is not None:
            if t >= self.cfg.get("thermal_hot_celsius", 47):
                thermal_state = "hot"
            elif t >= self.cfg.get("thermal_resume_celsius", 43):
                thermal_state = "warm"
        model_name = getattr(self, "_model_label", None) or "model"
        medha_ok = None
        _ri = getattr(self.gemma, "release_if_idle", None)
        if callable(_ri):
            try:
                _ri()
            except Exception:
                pass
        _rh = getattr(self.gemma, "refresh_health", None)
        if callable(_rh):
            try:
                medha_ok = bool(_rh())
            except Exception:
                medha_ok = False
        return {
            "medha_ok": medha_ok,
            "soc_temp_c": round(t, 1) if t is not None else None,
            "thermal_state": thermal_state,
            "last_latency_s": round(m.get("last_latency_s", 0.0), 1),
            "avg_latency_s": round(m.get("avg_latency_s", 0.0), 1),
            "suggested": m.get("suggested", 0),
            "approved": m.get("approved", 0),
            "reenriched": m.get("reenriched", 0),
            "errors": m.get("errors", 0),
            "queue_depth": self._q.qsize() if hasattr(self, "_q") else 0,
            "jobs": (self.jobs.counts() if getattr(self, "jobs", None) is not None else None),
            "model": model_name,
            "engine": getattr(self.gemma, "active", None) or str(self.cfg.get("engine", "litert")),
            "media": (self.media.describe() if getattr(self, "media", None) else ""),
            "started_at": getattr(self, "_started_at", None),
            "version": AGENT_VERSION,
            "index": (self.memos.index_progress()
                      if (getattr(self, "embedder", None) and self.embedder.available()
                          and hasattr(self.memos, "index_progress")) else None),
            "relationships_mode": ("semantic" if (getattr(self, "embedder", None) and self.embedder.available()) else "lexical"),
            "calendar_enabled": _cfg_bool(self.cfg.get("calendar_enabled"), False),
            "updated_at": _now_iso(),
        }
