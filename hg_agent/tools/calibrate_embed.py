#!/usr/bin/env python3
"""Measure the offsets embed_models.Centres takes away, and write memos_daemon/embed_centres.json.

    python tools/calibrate_embed.py --cache-dir ~/.cache/hg_embed

Only needed after a change of model or of the layout notes are indexed in (title, tags, text). The
sentences (tools/calibration.json) are everyday ones, the same in English and Telugu, so what differs
between the two averages is the language and not the subject. None is in the evaluation notebooks.
Raise `version` when the numbers change: it is part of the index's name, so notes are re-indexed.
"""
import argparse, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, ".."))
VERSION = "c1"
TAGS = ("home bank travel family work health shopping reading repair school money music garden food office friends "
        "weather exam temple ideas").split()


def as_note(i: int, all_: list) -> str:
    """Sentence i laid out as a note is indexed: title, tags, then two sentences."""
    return "\n".join((" ".join(all_[i].rstrip(".").split()[:4]), f"{TAGS[i % 20]} {TAGS[(i * 7 + 3) % 20]}",
                      f"{all_[i]} {all_[(i + 17) % len(all_)]}"))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--cache-dir", default=""); a = ap.parse_args()
    import numpy as np
    from memos_daemon import embed_models as em
    from memos_daemon.embeddings import Embedder
    e = Embedder(em.E5, a.cache_dir, calibrate=False)
    if not e.available():
        sys.exit("the model could not be loaded")
    data = json.load(open(os.path.join(HERE, "calibration.json"), encoding="utf-8"))
    out = {"version": VERSION}
    for kind, key in (("passage", "notes"), ("query", "questions")):
        en, te = [p[0] for p in data[key]], [p[1] for p in data[key]]
        texts = {"en": [as_note(i, en) for i in range(len(en))], "te": [as_note(i, te) for i in range(len(te))]} if kind == "passage" else {"en": en, "te": te}
        mean = {k: np.mean([e.encode(t, kind=kind) for t in v], axis=0) for k, v in texts.items()}
        out[kind] = {"telugu_share": round(float(np.mean([em.telugu_share(t) for t in texts["te"]])), 3),
                     **{k: [round(float(x), 5) for x in v] for k, v in mean.items()}}
    with open(em.CENTRES, "w", encoding="utf-8") as f:
        json.dump({em.E5: out}, f, separators=(",", ":")); f.write("\n")
    print("wrote", em.CENTRES, os.path.getsize(em.CENTRES), "bytes")


if __name__ == "__main__":
    main()
