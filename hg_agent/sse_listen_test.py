#!/usr/bin/env python3
"""The agent's live listener recovers from an app that froze instead of exiting.

Android can suspend a background process without closing its sockets. The
listener had no read timeout, so it waited on a silent stream for good and new
notes were only picked up by the slow safety poll. Now silence longer than
SSE_READ_TIMEOUT_S (three of hg_ui's heartbeats) drops the stream and reconnects.

    python sse_listen_test.py
"""
import os, sys, socket, threading, time, logging
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)
G, R, X = "\033[32m", "\033[31m", "\033[0m"
_ok = _bad = 0
def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))

import memos_daemon.parts.sources as src
from memos_daemon.parts.sources import SourcesMixin

HB = 50   # hg_ui's heartbeat; read from its source below
ui_core = os.path.join(HERE, "..", "hg_ui", "server", "core.py")
if os.path.exists(ui_core):
    import re
    HB = int(re.search(r"^SSE_HEARTBEAT_S = (\d+)", open(ui_core).read(), re.M).group(1))
check(f"the read timeout ({src.SSE_READ_TIMEOUT_S} s) outlasts several of hg_ui's heartbeats ({HB} s), "
      "so a quiet but healthy stream is never dropped", src.SSE_READ_TIMEOUT_S >= 2 * HB)

# A stand-in for a frozen hg_ui: accepts, says connected, then never speaks again.
conns = []
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 0)); srv.listen(8); port = srv.getsockname()[1]
def frozen():
    while True:
        c, _ = srv.accept(); conns.append(c)
        c.recv(4096)
        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
                  b"event: connected\ndata: {}\n\n")
threading.Thread(target=frozen, daemon=True).start()


class Agent(SourcesMixin):
    def __init__(self):
        self.cfg = {"quicksilver_url": f"http://127.0.0.1:{port}"}
        self.running = True


src.SSE_READ_TIMEOUT_S = 1      # scale the wait down for the test
a = Agent()
threading.Thread(target=a._qs_sse_loop, daemon=True).start()
time.sleep(4.5)
a.running = False
check("after the app goes silent, the listener gives up on the dead stream and connects again",
      len(conns) >= 2, f"{len(conns)} connection(s)")
check("…without hammering: a handful of reconnects in 4 s, not dozens", len(conns) <= 4, str(len(conns)))

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
