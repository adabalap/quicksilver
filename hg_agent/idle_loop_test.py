#!/usr/bin/env python3
"""The agent at rest: what its real main loop writes to the phone's storage when there is nothing to do.

The loop runs most of the day with nothing to do, so its idle cost is the cost that matters for battery and flash.
This drives the REAL loop (MemosDaemon._run_qs_events) through ten minutes of a fake clock, with no listener
threads, and traces every SQL statement it sends.

What it holds the loop to:
  - few commits a minute at rest (it was 16: a heartbeat every 5 s, and minutely housekeeping)
  - the "alive" stamp still lands well inside the app's 210 s threshold, whatever the telemetry interval
  - housekeeping whose windows are hours or days does not run every minute

    python idle_loop_test.py        (needs ../hg_ui beside the agent)
"""
import os, sys, re, tempfile, importlib.util, logging, threading, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))


PWA = os.path.abspath(os.path.join(HERE, "..", "hg_ui", "app.py"))
if not os.path.exists(PWA):
    print("hg_ui not found beside the agent — skipped"); sys.exit(0)
ALIVE_SECONDS = 210            # hg_ui/server/core.py AGENT_ALIVE_SECONDS


def idle(minutes, **over):
    tmp = tempfile.mkdtemp(); dbp = os.path.join(tmp, "n.db"); os.environ["QS_DB"] = dbp
    if "pwa_app" not in sys.modules:
        spec = importlib.util.spec_from_file_location("pwa_app", PWA)
        pwa = importlib.util.module_from_spec(spec); sys.modules["pwa_app"] = pwa; spec.loader.exec_module(pwa)
    pwa = sys.modules["pwa_app"]
    pwa.DB_PATH = dbp
    try: pwa.core.DB_PATH = dbp
    except Exception: pass
    pwa.init_db()
    from memos_daemon.config import DEFAULT_CONFIG
    from memos_daemon.daemon import MemosDaemon
    import memos_daemon.parts.sources as src
    import memos_daemon.parts.saved_source as svs
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(db_path=dbp, backend="quicksilver", state_file=os.path.join(tmp, "s.json"),
               pending_writes_file=os.path.join(tmp, "p"), todo_file=os.path.join(tmp, "t.json"), thermal_enabled=False,
               embed_model="", engine="auto", model_path="", calendar_enabled=False, dashboard_enabled=False,
               connections_enabled=False, todo_enabled=False)
    cfg.update(over)
    logging.disable(logging.CRITICAL)
    d = MemosDaemon(cfg); d.gemma = None
    d._telemetry = lambda: {"version": "test"}
    clock = {"t": 1_800_000_000.0}
    end = clock["t"] + minutes * 60

    def fake_sleep(s):
        clock["t"] += s
        if clock["t"] >= end:
            d.running = False
    fake_time = types.SimpleNamespace(time=lambda: clock["t"], sleep=fake_sleep, monotonic=lambda: clock["t"])
    saved = (src.time, svs.time, threading.Thread.start)
    src.time = svs.time = fake_time
    threading.Thread.start = lambda self: None            # the loop alone: no SSE listener, no workers
    log = []
    d.memos._db().set_trace_callback(lambda s: log.append((clock["t"], s)))
    d.running = True
    try:
        d._run_qs_events()
    finally:
        src.time, svs.time, threading.Thread.start = saved
        d.memos._db().set_trace_callback(None)
    return log


def commits(log):
    return [t for t, s in log if s.strip().upper().startswith("COMMIT")]


def stamps(log):
    return [t for t, s in log if "'agent_heartbeat'" in s and s.lstrip().upper().startswith("INSERT")]


def gaps(ts):
    return [b - a for a, b in zip(ts, ts[1:])]


print(f"\n{Y}▸ Ten idle minutes, default settings{X}")
log = idle(10)
c, h = commits(log), stamps(log)
check(f"at most 4 commits a minute at rest ({len(c) / 10:.1f}; it was 16.3)", len(c) / 10 <= 4, str(len(c)))
check(f"the alive stamp never goes {ALIVE_SECONDS // 3} s without a write (longest gap {max(gaps(h)) if len(h) > 1 else '∞'} s)",
      len(h) > 1 and max(gaps(h)) <= ALIVE_SECONDS / 3, str(gaps(h)[:5]))
check("…and is not written more often than every 30 s", len(h) > 1 and min(gaps(h)) >= 30, str(min(gaps(h)) if len(h) > 1 else h))
prunes = [t for t, s in log if "DELETE FROM agent_jobs" in s]
check(f"old jobs are pruned at most hourly ({len(prunes)} statements in 10 min)", len(prunes) <= 2, str(len(prunes)))
sweeps = [t for t, s in log if "UPDATE saved_captures SET body=''" in s]
check(f"message retention is swept at most every half hour ({len(sweeps)} in 10 min)", len(sweeps) <= 1, str(len(sweeps)))

print(f"\n{Y}▸ Ten idle minutes, telemetry every hour (the battery setting){X}")
log = idle(10, heartbeat_interval_seconds=3600)
h = stamps(log)
check(f"the agent still reads as alive: longest gap {max(gaps(h)) if len(h) > 1 else '∞'} s, under {ALIVE_SECONDS} s",
      len(h) > 1 and max(gaps(h)) < ALIVE_SECONDS, str(gaps(h)[:5]))

print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
