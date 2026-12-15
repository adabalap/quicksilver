"""Saved source: moves what a person pressed Save on in Medha into the inbox.

Deliberately NOT gated on the "Read your notifications" switch that governs
the captures source, though both read through Medha's capture capability.

That switch exists because reading the whole notification stream is a
standing decision about privacy, and it defaults off. A save is the opposite
case: one notification, picked by hand, with a button whose only meaning is
"put this in Quicksilver". Gating it on the ambient switch would make Save
silently do nothing for anyone who had not also found a setting in another
app -- and a button that appears to work and does not is worse than no
button.

What it does need is a configured Medha. Without one there is nothing to read
from, and the status says so rather than going quiet.
"""
import json
import time
from datetime import datetime

from ..logging_setup import log
from ..engine import _cfg_bool
from .. import intake
from .. import saved as sv
from .. import sms


class SavedSourceMixin:
    """Polls Medha's `GET /saved` and drains it into `saved_captures`."""

    def _saved_status(self, db, state: str, detail: str = "", **extra):
        rec = {"ts": int(time.time()), "state": state, "detail": detail}
        rec.update(extra)
        sms._set_setting(db, "saved_status", json.dumps(rec))
        db.commit()

    def _maybe_saved(self):
        """From the minutely tick. One cheap GET when there is nothing waiting."""
        if getattr(self, "_backend", "quicksilver") != "quicksilver":
            return
        db = self.memos._db()
        client = self._brief_client()
        if client is None:
            return                     # the brief source already reports a missing token

        now = time.time()
        # Short, because someone just pressed a button and may open the app
        # next. The request is one GET that usually returns nothing.
        every = int(self.cfg.get("saved_poll_seconds", 60))
        last = float(sms._get_setting(db, "saved_last_poll", "0") or 0)
        if now - last < every:
            return
        sms._set_setting(db, "saved_last_poll", str(now))
        db.commit()

        out = sv.drain(client, db)
        if out["skipped"]:
            self._saved_status(db, "skipped", str(out["skipped"]))
            return
        if out["stored"]:
            # No push to the app from here: the agent and the app share only
            # the database, and the app already re-reads its counts every 15
            # seconds while it is visible. A notify call would be a call to a
            # method this process does not have.
            log.info(f"📥 saved: {out['stored']} new from Medha, waiting for a decision")
            self._saved_status(db, "ok", f"{out['stored']} new", stored=out["stored"])
        else:
            self._saved_status(db, "ok", "nothing new")

    def _maybe_intake(self):
        """Proposals for what is waiting, the model's reading of texts rules could not settle, and retention.

        Every pass is cheap when nothing waits. The model is asked about at most `intake_model_per_tick` items, and
        not at all while the phone is hot: proposals by rules are already there, so a hot phone costs only polish."""
        if getattr(self, "_backend", "quicksilver") != "quicksilver":
            return
        now_t = time.time()
        if now_t - getattr(self, "_intake_last", 0.0) < int(self.cfg.get("intake_poll_seconds", 60)):
            return                                   # in memory: a pass that is not due touches no database
        self._intake_last = now_t
        db = self.memos._db()
        if not intake.columns_ready(db):
            return                                   # the app has not restarted since the update: nothing to write to
        draft = None
        if getattr(self, "gemma", None) is not None and _cfg_bool(self.cfg.get("intake_model_enabled"), True):
            try:
                t = self.thermal.read_celsius()
                hot = t is not None and t >= self.cfg.get("thermal_hot_celsius", 47)
            except Exception:
                hot = False
            if not hot:
                cap = int(self.cfg.get("intake_model_tokens", 80))
                draft = lambda p: self.gemma.complete(p, max_tokens=cap)
        budget = int(self.cfg.get("intake_model_per_tick", 2))
        now = datetime.now()
        made = intake.propose_waiting(db, now, draft=draft, model_budget=budget)
        judged = intake.judge_waiting(db, now, draft, budget=max(0, budget - min(made, budget)))
        kept = {"cleared": 0, "expired": 0, "forgotten": 0}
        # Retention windows are a day and two weeks: sweeping every half hour is
        # exact enough, and sweeping every minute was two writes a minute.
        if now_t - getattr(self, "_intake_kept", 0.0) >= 1800:
            self._intake_kept = now_t
            kept = intake.housekeep(db)
        if made or judged or kept["cleared"] or kept["expired"]:
            log.info(f"  📥 intake: {made} proposed, {judged} read by the model, "
                     f"{kept['cleared']} texts cleared, {kept['expired']} expired")
