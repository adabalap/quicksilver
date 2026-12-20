#!/usr/bin/env python3
"""The agent waits for the app's lock instead of failing.

The app and the agent write one SQLite file. The app waits up to 30 s for a lock; the agent's connections used
Python's default of 5 s, so a longer write in the app (an import, a bulk merge) made the agent's next write fail
with "database is locked". This holds the app's lock for 6 s and makes the agent write through it.

    python lock_wait_test.py
"""
import os, sys, sqlite3, threading, time, tempfile, logging
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
logging.disable(logging.CRITICAL)
from memos_daemon.qs_client import QuicksilverClient

p = os.path.join(tempfile.mkdtemp(), "l.db")
s = sqlite3.connect(p); s.execute("PRAGMA journal_mode=WAL")
s.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)"); s.commit(); s.close()
c = QuicksilverClient.__new__(QuicksilverClient); c.db_path = p; c._local = threading.local()
held = threading.Event()


def app_writer():
    a = sqlite3.connect(p, timeout=30); a.execute("BEGIN IMMEDIATE"); a.execute("INSERT INTO settings VALUES ('app','1')")
    held.set(); time.sleep(6); a.commit(); a.close()


threading.Thread(target=app_writer).start(); held.wait()
t = time.time()
try:
    c._exec("INSERT OR REPLACE INTO settings VALUES ('agent_heartbeat','x')")
    ok, why = True, f"waited {time.time() - t:.1f}s"
except sqlite3.OperationalError as e:
    ok, why = False, f"failed after {time.time() - t:.1f}s: {e}"
print(("  \033[32m✓\033[0m " if ok else "  \033[31m✗ ") + f"an agent write waits out a 6 s lock held by the app ({why})\033[0m")
print(f"\n{'\033[32m1 passed, 0 failed' if ok else '\033[31m0 passed, 1 failed'}\033[0m")
sys.exit(0 if ok else 1)
