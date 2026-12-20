"""memos_daemon — on-device note enrichment agent (modular package)."""
import os as _os
import platform as _platform

# Before anything imports numpy: on ARM phones, numpy's bundled OpenBLAS picks a kernel for the CPU it detects, and
# on recent cores (seen on a Snapdragon phone in a Fedora proot) that kernel uses instructions Android leaves
# disabled -- the daemon died with SIGILL ("terminated with signal 4") on its first semantic matrix multiply and
# runit restarted it every 3 seconds. The plain ARMv8 kernels run everywhere; at a few hundred notes the difference
# is milliseconds. An explicit OPENBLAS_CORETYPE in the environment still wins.
if _platform.machine().lower() in ("aarch64", "arm64", "armv8l"):
    _os.environ.setdefault("OPENBLAS_CORETYPE", "ARMV8")

from .cli import main

__all__ = ["main"]
