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


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--cache-dir", default=""); a = ap.parse_args()
    from memos_daemon import embed_models as em
    from memos_daemon.embeddings import Embedder
    e = Embedder(em.E5, a.cache_dir, calibrate=False)
    if not e.available():
        sys.exit("the model could not be loaded")
    data = json.load(open(os.path.join(HERE, "calibration.json"), encoding="utf-8"))
    out = em.offsets(e.encode, data, VERSION)
    with open(em.CENTRES, "w", encoding="utf-8") as f:
        json.dump({em.E5: out}, f, separators=(",", ":")); f.write("\n")
    print("wrote", em.CENTRES, os.path.getsize(em.CENTRES), "bytes")


if __name__ == "__main__":
    main()
