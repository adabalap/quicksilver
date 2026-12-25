"""python -m memos_daemon.evalkit.recall — does the line shown while you write show the right note?

Seeds a throwaway app with notebook.json (or --suite), then sends every draft of drafts.json
to the real /api/recall, whole and cut off at 60%, as if the person had paused there. What
counts, in this order: never a wrong note, silence when there is nothing, then how often the
right one comes up. Needs the real search model.

  python -m memos_daemon.evalkit.recall [--config config.json] [--suite notebook.json] [--verbose]
"""
import argparse
import json
import sys
from pathlib import Path

from .__main__ import HERE, World, find_ui, make_embedder


def run(world, drafts, cut=1.0) -> dict:
    db = world.qc._db()
    db.execute("UPDATE notes SET created_at='2026-01-01T00:00:00.000Z'"); db.commit()
    title = {r[0]: r[1] for r in db.execute("SELECT note_id, title FROM enrichments")}
    s = getattr(world.ui, "recall", None) or sys.modules["server.recall"]
    s._embed_text = lambda t: {"embedding": [float(x) for x in world.emb.encode(t, kind="query")], "model": world.emb.tag, "dim": world.emb.dim}
    out = {"with": 0, "right": 0, "wrong": [], "without": 0, "noise": [], "silent": []}
    for d in drafts:
        w = d["text"].split()
        text = " ".join(w[:max(4, round(len(w) * cut))])
        n = world.client.post("/api/recall", json={"text": text}).get_json()["note"]
        got = title.get(n["id"]) if n else None
        out["with" if d["notes"] else "without"] += 1
        if got is None:
            if d["notes"]: out["silent"].append(text)
        elif got in d["notes"]: out["right"] += 1
        else: out["wrong" if d["notes"] else "noise"].append((text, got))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="evalkit.recall")
    ap.add_argument("--config"); ap.add_argument("--suite", default=str(HERE / "notebook.json"))
    ap.add_argument("--drafts", default=str(HERE / "drafts.json")); ap.add_argument("--ui-path"); ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    from ..config import DEFAULT_CONFIG
    cfg = dict(DEFAULT_CONFIG, **(json.loads(Path(a.config).read_text()) if a.config else {}))
    emb = make_embedder("real", cfg["embed_model"], "", cfg.get("embed_cache_dir", ""))
    if not emb.profile.get("recall"):
        sys.exit(f"'{emb.tag}' has no bars for this, so the app shows nothing with it")
    world = World(json.loads(Path(a.suite).read_text(encoding="utf-8")), emb, find_ui(a.ui_path))
    drafts = json.loads(Path(a.drafts).read_text(encoding="utf-8"))["drafts"]
    bad = 0
    try:
        for cut in (1.0, 0.6):
            r = run(world, drafts, cut)
            print(f"{'whole drafts' if cut == 1 else 'cut off at 60%'}: right note {r['right']} of {r['with']}, "
                  f"wrong note {len(r['wrong'])}, shown though there is nothing {len(r['noise'])} of {r['without']}")
            for t, g in r["wrong"] + r["noise"]: print(f"   ✗ {t!r} → {g!r}")
            if a.verbose:
                for t in r["silent"]: print(f"   – silent: {t!r}")
            bad += len(r["wrong"]) + len(r["noise"])
    finally:
        world.close()
    return 1 if bad > 2 else 0


if __name__ == "__main__":
    sys.exit(main())
