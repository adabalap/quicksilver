"""What you did to a brief item on the phone, applied where the item lives.

Medha records Done / Snooze / Not a task / Accept against the item's key (`rem-41`, `act-12`, `bill-7`, `fu-3`) and
hands them over at GET /brief/actions. Here they become real changes in hg_ui's database, so the note, the app and
every surface agree, and are kept as a decision so the brief honours them on every later pass. The daemon applies,
posts the new brief, and only then acks: Medha hides the item until the ack, and our brief is the word after it.

Also here, because it decides what is allowed onto the brief at all: the review gate -- undated tasks the model
inferred go to "To review" (committed=False) until you accept one.
"""
import time
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_decisions (
    key   TEXT PRIMARY KEY,           -- the brief item key: rem-41, act-12, bill-7, fu-3
    verb  TEXT NOT NULL,              -- done | not_task | snooze | accept
    until REAL,                       -- snooze end, epoch seconds
    at    REAL NOT NULL,
    origin TEXT NOT NULL DEFAULT ''   -- notification | widget | brief
)
"""
VERBS = ("done", "not_task", "snooze", "accept")
# Decisions on items that no longer exist are kept a while, then forgotten.
KEEP_S = 60 * 86400


def ensure(db):
    db.execute(SCHEMA)


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def _native(db, key, verb):
    """The change in hg_ui's own tables, so the app shows it too. Unknown kinds keep only the decision."""
    kind, _, rid = key.partition("-")
    if not rid:
        return False
    if verb == "done":
        sql = {"rem": ("UPDATE reminders SET dismissed=1 WHERE id=?", (rid,)),
               "act": ("UPDATE action_items SET done=1, done_at=? WHERE id=?", (_now_iso(), rid)),
               "bill": ("UPDATE sms_bills SET status='paid' WHERE id=? AND status='open'", (rid,)),
               "fu": ("UPDATE followups SET status='done' WHERE id=?", (rid,))}.get(kind)
    elif verb == "not_task":
        sql = {"rem": ("UPDATE reminders SET dismissed=1 WHERE id=?", (rid,)),
               "act": ("UPDATE action_items SET dismissed=1 WHERE id=?", (rid,)),
               "bill": ("UPDATE sms_bills SET status='dismissed' WHERE id=? AND status='open'", (rid,)),
               "fu": ("UPDATE followups SET status='dismissed' WHERE id=?", (rid,))}.get(kind)
    else:
        return False
    if not sql:
        return False
    try:
        return db.execute(*sql).rowcount > 0
    except Exception:
        if kind == "act" and verb == "done":          # an older hg_ui without done_at
            try:
                return db.execute("UPDATE action_items SET done=1 WHERE id=?", (rid,)).rowcount > 0
            except Exception:
                return False
        return False


def apply(db, actions):
    """Apply Medha's action rows. Returns (applied, highest seq seen). Malformed rows are skipped, not fatal."""
    ensure(db)
    n, top = 0, None
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        seq = a.get("seq")
        if isinstance(seq, int):
            top = seq if top is None else max(top, seq)
        key, verb = str(a.get("id") or "").strip(), str(a.get("verb") or "").strip()
        if not key or verb not in VERBS:
            continue
        until = a.get("until")
        until_s = float(until) / 1000.0 if isinstance(until, (int, float)) and until > 0 else None
        if verb == "snooze" and until_s is None:
            continue
        _native(db, key, verb)
        db.execute("INSERT OR REPLACE INTO brief_decisions(key, verb, until, at, origin) VALUES (?,?,?,?,?)",
                   (key, verb, until_s, time.time(), str(a.get("origin") or "")[:20]))
        n += 1
    db.execute("DELETE FROM brief_decisions WHERE at < ? AND (until IS NULL OR until < ?)",
               (time.time() - KEEP_S, time.time()))
    db.commit()
    return n, top


def decisions(db):
    ensure(db)
    return {r[0]: (r[1], r[2]) for r in db.execute("SELECT key, verb, until FROM brief_decisions")}


def gate_and_filter(cands, dec, now=None, review=True):
    """Honour your decisions and apply the review gate.

    done / not_task: gone. snooze: gone until it ends. accept: committed. And with `review` on, an item the model
    inferred with no date (`inferred` on the candidate) is sent committed=False -- Medha shows it under To review,
    never on the widget or as a notification -- until you accept it. A follow-up carries its task's keys in
    `accept_keys`, so your answer on the task decides the nudge too."""
    now = now if now is not None else time.time()
    out = []
    for c in cands:
        verb, until = dec.get(c.get("key", ""), (None, None))
        if verb is None:
            # A follow-up answers to the task it follows up (`accept_keys`): accept, done, not a task or a
            # snooze on the task applies to its nudge too.
            for k in c.get("accept_keys") or ():
                if k in dec:
                    verb, until = dec[k]
                    break
        if verb in ("done", "not_task"):
            continue
        if verb == "snooze" and until and until > now:
            continue
        if verb == "accept":
            c = dict(c, committed=True)
        elif review and c.get("inferred") and not c.get("dueAt"):
            c = dict(c, committed=False)
        out.append(c)
    return out
