"""What is coming up: one list, built from facts, for the dashboard's Today card.

The dashboard used to show the same bill twice (its two reminders, each with the
label it was written with, so "due in 2 days" was on screen eight days before) and
the brief repeated it a third time in the model's words, without the date or the
amount. This is the single list both now read: bills once each with their due day,
and dated reminders, soonest first. No model is involved, so nothing here can be
misquoted, and it is as fresh as the last tap.
"""
import json
import re
import sqlite3
from datetime import datetime, timedelta

from flask import jsonify, request

from .bills import _enabled, open_bills
from .core import app, get_db

AHEAD_DAYS = 14
_DUE_TAIL = re.compile(r"\s*·\s*due\b.*$", re.I)


def _local(stamp):
    """(date, 'HH:MM' or '') from a stored reminder time, in the phone's own time."""
    s = (stamp or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return datetime.strptime(s, "%Y-%m-%d").date(), ""
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None, ""
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d.date(), d.strftime("%H:%M")


def _bill_reminder_ids(db):
    out = set()
    try:
        for r in db.execute("SELECT reminder_ids FROM sms_bills"):
            out.update(json.loads(r[0] or "[]"))
    except (sqlite3.OperationalError, ValueError):
        pass
    return out


def coming_up(db, today=None, days=AHEAD_DAYS, limit=12):
    """Bills (once each, late ones included) and dated reminders up to `days` ahead, soonest first."""
    today = today or datetime.now().date()
    items = []
    try:
        on = _enabled(db)
        for b in open_bills(db, today=today, window=False, limit=60):
            if not -14 <= b["days"] <= days or not (on or b["manual"]):
                continue
            items.append({"kind": "bill", "title": b["merchant"], "amount": b["amount"], "date": b["due_date"],
                          "time": "", "days": b["days"], "bill_id": b["id"], "note_id": b["note_id"], "calendar": False})
    except sqlite3.OperationalError:
        pass
    of_bills = _bill_reminder_ids(db)
    seen = set()
    for r in db.execute(
            "SELECT x.id, x.note_id, x.title, x.datetime_resolved, x.calendar_event_id FROM reminders x "
            "JOIN notes n ON n.id=x.note_id WHERE COALESCE(x.dismissed,0)=0 AND n.hidden=0 AND n.archived=0 "
            "AND COALESCE(x.datetime_resolved,'')<>''"):
        if r["id"] in of_bills:
            continue
        d, t = _local(r["datetime_resolved"])
        if d is None or not 0 <= (d - today).days <= days:
            continue
        title = _DUE_TAIL.sub("", r["title"] or "").strip() or "Reminder"
        k = (title.lower(), d)
        if k in seen:
            continue                       # the same thing found in two notes, or twice in one
        seen.add(k)
        items.append({"kind": "reminder", "title": title, "amount": None, "date": d.isoformat(), "time": t,
                      "days": (d - today).days, "bill_id": None, "note_id": r["note_id"],
                      "calendar": (r["calendar_event_id"] or "") not in ("", "dup:skipped")})
    items.sort(key=lambda x: (x["date"], x["time"] or "99", x["title"]))
    return items[:limit], max(0, len(items) - limit)


@app.route("/api/today", methods=["GET"])
def today_list():
    try:
        days = max(1, min(60, int(request.args.get("days", AHEAD_DAYS))))
    except ValueError:
        days = AHEAD_DAYS
    items, more = coming_up(get_db(), days=days)
    return jsonify({"items": items, "more": more})
