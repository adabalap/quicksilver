"""Typo fixes in approved notes: re-lock without the model (see edits.py)."""
from ..anchor import content_hash, _now_iso
from ..logging_setup import log
from .. import edits


class RelockMixin:
    def _cosmetic_edit(self, name, body) -> bool:
        try:
            base = edits.baseline(self.memos._db(), name)
            return base is not None and edits.is_cosmetic_edit(
                base, body, float(self.cfg.get("reenrich_similarity_threshold", 0.90)))
        except Exception as e:
            log.debug(f"cosmetic-edit check skipped for {name}: {e}")
            return False

    def _relock_if_cosmetic(self, action, name, note) -> bool:
        """An approved note whose only change since the model read it is spelling,
        case or punctuation: re-lock it without a model run. The search index
        still refreshes, so the fixed word is findable. True when handled."""
        if not (action == "reenrich" and self._backend == "quicksilver"
                and note.get("status") == "approved"
                and self._cosmetic_edit(name, note.get("_body0", ""))):
            return False
        self.state.set(name, hash=content_hash((note.get("content") or "").strip()), seen=_now_iso())
        self.state.bump("skipped"); self.state.save()
        self._index_quietly(name)
        log.info(f"  ✎ cosmetic edit, re-locked without the model: {name}")
        return True
