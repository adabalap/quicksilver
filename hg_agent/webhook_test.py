#!/usr/bin/env python3
"""Pushes to the app: one worker, delivered in order, coalesced per note, never lost to a short outage.

The agent tells hg_ui when a note changes (/api/webhook) and when an answer is ready (/api/ask/answer), so open
browsers update live. This used to start a thread per push; with hg_ui down, 300 pushes for 40 notes meant 300
sleeping threads and 900 connection attempts in five seconds. These checks hold the replacement to the behaviour
that matters, against a real HTTP server.

    python webhook_test.py
"""
import os, sys, json, time, threading, logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
logging.disable(logging.CRITICAL)
from memos_daemon.qs_client import QuicksilverClient

G, R, Y, X = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
_ok = _bad = 0


def check(name, cond, detail=""):
    global _ok, _bad
    if cond: _ok += 1; print(f"  {G}✓{X} {name}")
    else: _bad += 1; print(f"  {R}✗ {name}{X}" + (f"  → {detail}" if detail else ""))


def section(t): print(f"\n{Y}▸ {t}{X}")


got, state = [], {"up": True, "status": 200, "slow": 0.0}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if state["slow"]:
            time.sleep(state["slow"])
        if not state["up"]:
            self.connection.close(); return
        got.append((self.path, body))
        self.send_response(state["status"]); self.send_header("Content-Length", "0"); self.end_headers()

    def log_message(self, *a): pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}"


def client(**kw):
    c = QuicksilverClient.__new__(QuicksilverClient)
    c.webhook_url = kw.get("url", URL); c.max_retries = kw.get("retries", 3); c.backoff_base = kw.get("backoff", 0.01)
    c._init_webhook()
    return c


section("Delivered, in order, by one worker")
c = client()
base = threading.active_count()
for i in range(20):
    c._notify_webhook(f"n{i}", {}, "ok")
peak = threading.active_count() - base
check("twenty pushes start one worker, not twenty threads", peak <= 1, str(peak))
check("…and all arrive", c.flush_webhooks(5) and len(got) == 20, str(len(got)))
check("…in the order they were made", [b["note_id"] for _, b in got] == [f"n{i}" for i in range(20)])
check("…at the route the app listens on", {p for p, _ in got} == {"/api/webhook"})

section("Coalesced per note, never across answers")
got.clear(); state["slow"] = 0.15                      # hold the first in flight so the rest queue up
c._notify_webhook("busy", {}, "ok")
time.sleep(0.03)
for _ in range(5):
    c._notify_webhook("n1", {}, "ok")
c._notify_webhook("n1", {}, "ok", event="attachment_ready")
c._notify_ask_webhook("q1", "done", "A", ["n1"], None)
c._notify_ask_webhook("q2", "done", "B", [], None)
c._notify_ask_webhook("q1", "done", "A2", ["n1"], None)
c.flush_webhooks(5); state["slow"] = 0.0
notes = [b for p, b in got if p == "/api/webhook" and b["note_id"] == "n1"]
check("five pending pushes for one note arrive as one", sum(1 for b in notes if "event" not in b) == 1, str(notes))
check("…but a different event for it is not merged away", any(b.get("event") == "attachment_ready" for b in notes))
answers = [b for p, b in got if p == "/api/ask/answer"]
check("two different questions keep two answers", sorted(b["request_id"] for b in answers) == ["q1", "q2"], str(answers))
check("…and the newer answer to the same question wins", next(b for b in answers if b["request_id"] == "q1")["answer"] == "A2")

section("A refusal is not retried; an outage is waited out")
got.clear(); state["status"] = 400
c._notify_webhook("bad", {}, "ok"); c.flush_webhooks(5)
check("a 4xx is accepted as an answer and not hammered", len(got) == 1, str(len(got)))
state["status"] = 200
got.clear(); state["up"] = False
for i in range(10):
    c._notify_webhook(f"o{i}", {}, "ok")
time.sleep(0.3)
state["up"] = True
c._notify_webhook("after", {}, "ok")
check("once the app is back, the queue drains", c.flush_webhooks(10), str(len(c._wh_pending)))
check("…and the push made after the outage arrives", any(b.get("note_id") == "after" for _, b in got), str(got[-3:]))

section("Bounded")
dead = client(url="http://127.0.0.1:9", retries=1, backoff=5)
for i in range(dead.WEBHOOK_QUEUE_MAX + 150):
    dead._notify_webhook(f"x{i}", {}, "ok")
check(f"with the app down, at most {dead.WEBHOOK_QUEUE_MAX} pushes wait", len(dead._wh_pending) <= dead.WEBHOOK_QUEUE_MAX,
      str(len(dead._wh_pending)))
check("…and the oldest are the ones let go", ("/api/webhook", ("x0", None)) not in dead._wh_pending
      and ("/api/webhook", (f"x{dead.WEBHOOK_QUEUE_MAX + 149}", None)) in dead._wh_pending)
none = client(url="")
none._notify_webhook("n", {}, "ok")
check("with no app configured, nothing is queued or started", not none._wh_pending and none._wh_thread is None)

srv.shutdown()
print(f"\n{G if not _bad else R}{_ok} passed, {_bad} failed{X}")
sys.exit(1 if _bad else 0)
