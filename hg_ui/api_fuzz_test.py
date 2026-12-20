#!/usr/bin/env python3
"""No route answers bad input with a 500.

Every /api/ route is called with unknown and hostile ids, malformed JSON, wrong types in every common field, and
junk query strings. A 4xx is a correct answer to a bad request; a 500 means the server fell over on something a
client could send, and the person sees "something went wrong" instead of a reason.

Found when this was first run (all fixed):
  - Retry on an error card for a note deleted since    -> foreign-key error, card stuck
  - /api/notes?limit=abc                                -> 500
  - a note body sent as a list, or as null              -> 500

    python api_fuzz_test.py
"""
import os, sys, re, json, itertools, tempfile, logging, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_test import load_app

P = F = 0
def check(c, m, d=""):
    global P, F
    if c: P += 1; print(f"  \033[32m✓\033[0m {m}")
    else: F += 1; print(f"  \033[31m✗ {m}\033[0m" + (f"  → {d}" if d else ""))
def section(t): print(f"\n\033[33m▸ {t}\033[0m")

qs = load_app(os.path.join(tempfile.mkdtemp(), "f.db"))
app, cl = qs.app, qs.app.test_client()
import sqlite3
db = sqlite3.connect(os.environ["QS_DB"]); db.row_factory = sqlite3.Row
logging.disable(logging.CRITICAL)


def seed():
    db.execute("INSERT OR IGNORE INTO notes (id, body) VALUES ('n1', 'hello world')")
    db.execute("INSERT OR IGNORE INTO note_state (note_id, status) VALUES ('n1','approved')")
    db.execute("INSERT OR IGNORE INTO action_items (id, note_id, text) VALUES ('a1','n1','do it')")
    db.execute("INSERT OR IGNORE INTO reminders (id, note_id, title, datetime_resolved, source) VALUES ('r1','n1','x','2026-12-20','user')")
    db.execute("INSERT OR IGNORE INTO saved_captures (fp, body) VALUES ('f1','x')")
    db.commit()


section("The fixes, one by one")
seed()
db.execute("INSERT INTO notes (id, body) VALUES ('gone', 'x')"); db.commit()
db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('agent_errors', ?)",
           (json.dumps([{"id": "gone", "error": "boom"}, {"id": "n1", "error": "boom"}]),))
db.execute("DELETE FROM notes WHERE id='gone'"); db.commit()
r = cl.post("/api/errors/gone/retry")
check(r.status_code == 404 and r.get_json().get("error") == "gone",
      "Retry on a note deleted since says it is gone, not a database error", f"{r.status_code} {r.get_data(as_text=True)[:80]}")
left = [e["id"] for e in cl.get("/api/errors").get_json().get("errors", cl.get("/api/errors").get_json())] \
    if isinstance(cl.get("/api/errors").get_json(), dict) else [e["id"] for e in cl.get("/api/errors").get_json()]
check(left == ["n1"], "…and its stale entry leaves the error list, so the card cannot come back", str(left))
check(cl.post("/api/errors/n1/retry").status_code == 200, "Retry on a note that exists still works")
r = cl.get("/api/notes?limit=abc&offset=-5")
check(r.status_code == 200 and r.get_json()["limit"] == 50 and r.get_json()["offset"] == 0,
      "a junk limit or offset falls back to the default", f"{r.status_code}")
check(cl.get("/api/notes?limit=100000").get_json()["limit"] == 200, "…and a huge one is clamped")
check(cl.post("/api/notes", json={"body": ["x"]}).status_code == 400, "a note body that is not text is refused with a reason")
check(cl.post("/api/notes", json=["body"]).status_code == 400, "…and so is a JSON list instead of an object")
check(cl.patch("/api/notes/n1", json={"body": None}).status_code == 400, "an edit with a null body is refused, not a 500")
check(db.execute("SELECT body FROM notes WHERE id='n1'").fetchone()[0] == "hello world", "…and changes nothing")

section("Every route, every kind of bad input")
VALS = ["n1", "a1", "r1", "f1", "nope", "0", "-1", "99999999999999999999", "..%2f..%2fetc", "'; DROP TABLE notes;--",
        "ü" * 300]
BODIES = [None, "not json", {}, [], {"x": 1},
          {"title": None, "body": None, "date": None, "as": None, "text": None},
          {"title": 5, "body": ["x"], "date": "2026-02-30", "as": "note", "text": {"a": 1}, "ids": "x", "tags": "x",
           "note_id": 5, "done": "yes", "status": 7, "limit": "abc", "q": None, "value": None, "key": None},
          {"body": "x" * 300000}]
QS = ("", "?limit=abc&offset=-5&tz=xx&q=%00&since=zz&days=-1&sort=bad&status=x&kind=x&page=-1")
app.config["PROPAGATE_EXCEPTIONS"] = False
crashes = {}
rules = [r for r in app.url_map.iter_rules() if r.rule.startswith("/api/") and r.endpoint != "sse_stream"]
calls = 0
for r in rules:
    args = list(r.arguments)
    combos = [(v,) for v in VALS] if len(args) == 1 else ([(v,) * len(args) for v in VALS] if args else [()])
    for vals in combos:
        url = r.rule
        for a, v in zip(args, vals):
            url = re.sub(r"<(?:\w+:)?" + a + ">", str(v), url)
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            for body in (BODIES if m in ("POST", "PUT", "PATCH", "DELETE") else [None]):
                for q in QS:
                    seed()
                    kw = {"data": body, "content_type": "application/json"} if isinstance(body, str) else {"json": body}
                    code = cl.open(url + q, method=m, **kw).status_code
                    calls += 1
                    if code >= 500 and (r.rule, m) not in crashes:
                        app.config["PROPAGATE_EXCEPTIONS"] = True
                        try:
                            cl.open(url + q, method=m, **kw); why = "(not reproducible)"
                        except Exception:
                            why = traceback.format_exc().strip().splitlines()[-1]
                        app.config["PROPAGATE_EXCEPTIONS"] = False
                        crashes[(r.rule, m)] = f"{url}{q} {str(body)[:50]} -> {why[:160]}"
check(len(rules) >= 90, f"{len(rules)} routes were exercised, {calls} calls")
check(not crashes, f"no route answers bad input with a 500 ({len(crashes)} do)",
      "\n      " + "\n      ".join(f"{m} {rule}: {w}" for (rule, m), w in sorted(crashes.items())))

print(f"\n  {'\033[32m' if not F else '\033[31m'}{P}/{P+F} passed{'  all green ✨' if not F else '  FAILED'}\033[0m")
sys.exit(1 if F else 0)
