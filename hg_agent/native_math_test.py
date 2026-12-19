#!/usr/bin/env python3
"""The start-up crash check: a child that dies on SIGILL turns semantic mode off instead of taking the daemon down.

Run with: python3 native_math_test.py"""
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


import platform
_before = os.environ.get("OPENBLAS_CORETYPE")
import memos_daemon                                             # noqa: F401  (sets OPENBLAS_CORETYPE on ARM)
from memos_daemon.embeddings import Embedder, MedhaEmbedder, native_math_ok

r = native_math_ok(code="import os, signal; os.kill(os.getpid(), signal.SIGILL)")
check("a child killed by SIGILL is a crash, named", r == (False, "signal 4 (SIGILL)"), r)
r = native_math_ok(code="import os, signal; os.kill(os.getpid(), signal.SIGSEGV)")
check("so is SIGSEGV", r[0] is False and "SIGSEGV" in r[1], r)
r = native_math_ok(code="raise SystemExit(3)")
check("a Python error is not a crash", r[0] is True and "exit 3" in r[1], r)
r = native_math_ok(code="import time; time.sleep(5)", timeout=0.5)
check("a hang is not a crash (and does not block)", r[0] is True and "timed out" in r[1], r)
r = native_math_ok()
check("the real check passes on this machine (numpy matmul)", r == (True, "ok"), r)

e = Embedder("")
e.ok = True
e._tried = True
check("an embedder is available before", e.available())
e.disable("signal 4 (SIGILL)")
check("and not after disable(), even if something sets ok again", (setattr(e, "ok", True) or True) and not e.available())
m = MedhaEmbedder("http://127.0.0.1:9")
m.disable("x")
check("the Medha embedder can be disabled too", not m.available())

if platform.machine().lower() in ("aarch64", "arm64", "armv8l"):
    check("on ARM, OpenBLAS uses plain ARMv8 kernels unless told otherwise",
          os.environ.get("OPENBLAS_CORETYPE") == (_before or "ARMV8"))
else:
    check("off ARM, OPENBLAS_CORETYPE is left exactly as it was", os.environ.get("OPENBLAS_CORETYPE") == _before)

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
