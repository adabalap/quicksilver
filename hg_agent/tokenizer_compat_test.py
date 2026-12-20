#!/usr/bin/env python3
"""ready_tokenizer works with whichever tokenizers is installed (0.x or 1.0+).

Run with each: `python3 tokenizer_compat_test.py`. Skips cleanly if tokenizers is not installed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ok = bad = 0


def check(label, cond, got=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  ✓ {label}")
    else:
        bad += 1
        print(f"  ✗ {label}  {got}")


try:
    import tokenizers
    from tokenizers import Tokenizer, models, pre_tokenizers
except ImportError:
    print("tokenizers not installed: skipped")
    sys.exit(0)

from memos_daemon.embeddings import ready_tokenizer

print(f"tokenizers {tokenizers.__version__}")
vocab = {"[PAD]": 0, "[UNK]": 1, "hello": 2, "world": 3, "note": 4}
t = Tokenizer(models.WordPiece(vocab=vocab, unk_token="[UNK]"))
t.pre_tokenizer = pre_tokenizers.Whitespace()
tok = ready_tokenizer(t, max_length=4)
e = tok.encode("hello world note hello world note")
check("long text is truncated to max_length", len(e.ids) == 4, e.ids)
check("ids and attention_mask are there, the same length", len(e.attention_mask) == len(e.ids), e.attention_mask)
check("unknown words map to [UNK]", tok.encode("zebra").ids == [1], tok.encode("zebra").ids)
batch = tok.encode_batch(["hello world note", "hello"])
check("a batch is padded to one length with [PAD]=0", batch[1].ids == [2, 0, 0] and batch[1].attention_mask == [1, 0, 0],
      (batch[1].ids, batch[1].attention_mask))
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
