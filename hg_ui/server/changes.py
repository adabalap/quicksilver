"""When a note changes something an earlier note said (hg_agent evolve.py).

"Decided to keep the Duster" (2025) and "selling the Duster in January" (now) are
both true records of what was thought at the time, and the newer one is the current
state. The agent spots such pairs in the background and stores what changed, in the
two notes' own words. The dashboard asks about it. Until the person says Yes that is all
that happens: a guess must not colour an answer or stand at the top of a note. After a
Yes both notes carry it, and Ask tells the model that the older one was overtaken.
Nothing is edited or hidden.
"""
import sqlite3

from flask import abort, jsonify

from .core import _broadcast, _now, app, get_db

_TITLE = ("COALESCE(NULLIF(TRIM(n.user_title),''), (SELECT title FROM enrichments WHERE note_id=n.id "
          "ORDER BY enriched_at DESC, rowid DESC LIMIT 1), SUBSTR(note_words(n.body),1,48))")


def _rows(db, where, params=(), limit=20):
    try:
        return [dict(r) for r in db.execute(
            f"SELECT c.id, c.old_id, c.new_id, c.topic, c.before_text AS before, c.after_text AS after, c.status, "
            f"o.created_at AS old_at, w.created_at AS new_at, "
            f"{_TITLE.replace('n.', 'o.')} AS old_title, {_TITLE.replace('n.', 'w.')} AS new_title "
            f"FROM note_changes c JOIN notes o ON o.id=c.old_id JOIN notes w ON w.id=c.new_id "
            f"WHERE o.hidden=0 AND w.hidden=0 AND w.archived=0 AND {where} ORDER BY w.created_at DESC LIMIT ?",
            (*params, limit))]
    except sqlite3.OperationalError:       # first start after an update, before the table exists
        return []


def for_note(db, nid):
    """The confirmed changes this note takes part in, as either side."""
    return _rows(db, "c.status='ok' AND (c.old_id=? OR c.new_id=?)", (nid, nid), 6)


def overtaken(db, ids):
    """{old note id: newest change row} for the given notes: what Ask needs to know."""
    ids = list(ids)
    if not ids:
        return {}
    out = {}
    for r in _rows(db, f"c.status='ok' AND c.old_id IN ({','.join('?' * len(ids))})", ids, 40):
        out.setdefault(r["old_id"], r)     # rows are newest first
    return out


@app.route("/api/changes", methods=["GET"])
def changes_list():
    """What the dashboard asks about: changes nobody has confirmed or dismissed yet."""
    rows = _rows(get_db(), "c.status='pending'", (), 200)
    return jsonify({"items": rows[:5], "count": len(rows)})


@app.route("/api/changes/<int:cid>/<any(ok,dismiss,undo):act>", methods=["POST"])
def changes_act(cid, act):
    db = get_db()
    r = db.execute("SELECT old_id, new_id FROM note_changes WHERE id=?", (cid,)).fetchone()
    if not r:
        abort(404)
    st = {"ok": "ok", "dismiss": "dismissed", "undo": "pending"}[act]
    db.execute("UPDATE note_changes SET status=?, resolved_at=? WHERE id=?",
               (st, None if act == "undo" else _now(), cid))
    db.commit()
    _broadcast("changes_changed", {"id": cid})
    return jsonify({"ok": True, "status": st})
