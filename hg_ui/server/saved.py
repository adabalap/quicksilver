"""Arrived: the inbox where anything from outside becomes whatever you choose.

Two sources feed it: a Save pressed on Medha's brief (source 'medha') and a
text message the agent read (source 'sms'). For each one the agent writes a
PROPOSAL -- what it thinks this should become, given the notes you already
have -- and the app opens the card with that proposal selected. Nothing is
applied until you tap, except the narrow kinds the agent applies itself
(decision 'auto': bills, bookings, deliveries), which are listed under "Done
for you" with Undo.

The agent copies each Save into `saved_captures` verbatim and stops. Nothing
here runs until a person picks what it is, and the pick is honoured exactly:

    note       a text note, body as it arrived
    checklist  one item per line, by the same rule as pasting a list
    reminder   a note plus a reminder on the day you choose
    task       a note plus one open task
    append     the lines are added to a note you already have (a checklist
               gains items it does not already hold; a text note gains the text)
    link       a note, linked to an existing one it belongs with
    discard    nothing is created; the capture leaves the inbox

THE CHOICE IS ENFORCED, NOT JUST RECORDED

Two of your answers when this was designed are carried into the note itself,
because recording them in this table alone would mean the agent ignores them
the moment the note exists:

  - "keep it verbatim" sets meta_only: the agent may tag and index the note,
    but its polishing pass may not rewrite the body.
  - "the choice is mine" sets no_actions / no_reminders on the kinds you did
    not pick. Choose "note" for a grocery list and the agent does not then
    pull six tasks out of it -- that would be it deciding again, after you.

user_title is written here and only here. Its contract is "a title the
person typed ... the agent never writes it", and this is a person pressing
Apply on a title they could have edited -- which is why the agent's side of
this feature does not create notes at all.

UNDO puts the capture back in the inbox and removes what was created. A
choice that cannot be taken back is one people stop making quickly.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from flask import jsonify, request

from . import marks
from .core import _broadcast, _hash, _nanoid, _now, app, get_db, log
from .notes_common import _note_row, spaced_tags
from .words import hashtags

KINDS = ("note", "checklist", "reminder", "task", "append", "link", "discard")
PROPOSABLE = ("note", "checklist", "reminder", "task", "append", "link")

# How long an automatic action stays under "Done for you" with its Undo.
AUTO_SHOWN_HOURS = 24

# The app's own rule for turning lines into items -- addChecklistLines in
# 99-boot.js. Kept identical so a saved list behaves like a pasted one: an
# existing "- " or "[ ]" is not carried in as part of the item's text.
_PREFIX = re.compile(r"^\s*(?:[-*]\s*)?(?:\[[ xX]\]\s*)?")


def checklist_items(raw):
    return [t for t in (_PREFIX.sub("", ln).strip() for ln in re.split(r"\r?\n", raw or "")) if t]


def _table_ready(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                      "AND name='saved_captures'").fetchone() is not None


def _row(db, fp):
    return db.execute("SELECT * FROM saved_captures WHERE fp=?", (fp,)).fetchone()


def _has_intake(db):
    """Whether the intake columns exist. False only between an update and the
    restart that migrates, when the inbox behaves exactly as it used to."""
    return "proposal" in {c[1] for c in db.execute("PRAGMA table_info(saved_captures)")}


def _json(raw, default):
    try:
        v = json.loads(raw) if raw else default
        return v if isinstance(v, type(default)) else default
    except (TypeError, ValueError):
        return default


def _note_title(db, nid):
    r = db.execute("SELECT n.user_title, n.body, (SELECT title FROM enrichments e WHERE e.note_id=n.id "
                   "ORDER BY enriched_at DESC, rowid DESC LIMIT 1) t FROM notes n WHERE n.id=?", (nid,)).fetchone()
    if not r:
        return None
    return (r["user_title"] or r["t"] or marks.words(r["body"]).strip().split("\n", 1)[0][:60] or "Untitled").strip()


def _proposal(db, r):
    """The agent's proposal, checked against the database as it is NOW.

    A proposal can go stale: the note it wanted to add to may have been
    deleted since. Rather than offer a button that fails, a stale target is
    dropped and the proposal falls back to the kind it would have been
    without one. Anything malformed is dropped entirely -- the card then
    shows the plain choices, which is what an older agent gives anyway."""
    if "proposal" not in r.keys():
        return None
    p = _json(r["proposal"], {})
    kind = p.get("kind")
    if kind not in PROPOSABLE:
        return None
    out = {"kind": kind, "by": p.get("by") if p.get("by") in ("rules", "model") else "rules"}
    t = p.get("title")
    if isinstance(t, str) and t.strip():
        out["title"] = t.strip()[:200]
    w = p.get("why")
    if isinstance(w, str) and w.strip():
        out["why"] = w.strip()[:160]
    d = p.get("date")
    if isinstance(d, str):
        try:
            datetime.strptime(d, "%Y-%m-%d")
            out["date"] = d
        except ValueError:
            pass
    if kind in ("append", "link"):
        nid = p.get("note_id")
        title = _note_title(db, nid) if isinstance(nid, str) else None
        if not title:
            out["kind"] = "checklist" if kind == "append" and len(checklist_items(r["body"])) >= 2 else "note"
        else:
            out["note_id"], out["note_title"] = nid, title
    if out["kind"] == "reminder" and "date" not in out:
        out["kind"] = "note"
    items = p.get("items")
    if out["kind"] == "append" and isinstance(items, list):
        out["items"] = [str(x)[:300] for x in items if isinstance(x, (str, int, float))][:100]
    return out


def _item(db, r):
    it = {"fp": r["fp"], "origin": r["origin"], "title": r["title"], "body": r["body"],
          "posted_at": r["posted_at"], "saved_at": r["saved_at"],
          "truncated": bool(r["truncated"]),
          "lines": len(checklist_items(r["body"]))}
    if "source" in r.keys():
        it["source"] = r["source"] or "medha"
        meta = _json(r["meta"], {})
        it["meta"] = {k: meta[k] for k in ("kind", "link", "links", "lines", "sender", "personal", "class")
                      if k in meta}
        it["proposal"] = _proposal(db, r)
    return it


def _waiting_where(db):
    # An SMS row with no proposal yet is still being read (the model looks at it
    # when the phone is cool). It is not shown: an inbox of unread texts with no
    # suggestion is exactly the noise this feature exists to remove.
    if _has_intake(db):
        return "decision IS NULL AND (source IN ('medha','share') OR proposal IS NOT NULL)"
    return "decision IS NULL"


def _waiting_sql(db):
    return (f"SELECT * FROM saved_captures WHERE {_waiting_where(db)} "
            "ORDER BY COALESCE(saved_at, 0) DESC, created_at DESC LIMIT 100")


def waiting_count(db):
    """What the inbox would show, counted in SQL rather than by loading the rows."""
    return db.execute(f"SELECT COUNT(*) FROM saved_captures WHERE {_waiting_where(db)}").fetchone()[0]


def _auto_cut():
    return (datetime.now(timezone.utc) - timedelta(hours=AUTO_SHOWN_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")


@app.route("/api/saved", methods=["GET"])
def list_saved():
    db = get_db()
    if not _table_ready(db):
        return jsonify({"items": [], "count": 0, "done": []})
    rows = db.execute(_waiting_sql(db)).fetchall()
    done = []
    if _has_intake(db):
        for r in db.execute("SELECT * FROM saved_captures WHERE decision='auto' AND decided_at >= ? "
                            "ORDER BY decided_at DESC LIMIT 50", (_auto_cut(),)).fetchall():
            p = _json(r["proposal"], {})
            done.append({"fp": r["fp"], "origin": r["origin"], "source": r["source"],
                         "title": (p.get("title") or r["title"] or "").strip()[:200],
                         "why": (p.get("why") or "")[:160], "date": p.get("date"),
                         "decided_at": r["decided_at"]})
    return jsonify({"items": [_item(db, r) for r in rows], "count": len(rows), "done": done})


def _create(db, body, title, note_type, no_actions, no_reminders):
    """A note, created the way routes_notes.create_note does it, minus the
    strip(): the capture record is verbatim and so is the note made from it."""
    nid = _nanoid(8)
    db.execute(
        "INSERT INTO notes (id, body, note_type, user_title, meta_only, no_actions, no_reminders) "
        "VALUES (?,?,?,?,1,?,?)",
        (nid, body, note_type, title, 1 if no_actions else 0, 1 if no_reminders else 0))
    db.execute("INSERT INTO note_state (note_id, status, body_hash) VALUES (?,?,?)",
               (nid, "raw", _hash(body)))
    for tag in hashtags(body, spaced_tags(db)):
        db.execute("INSERT OR IGNORE INTO tags (note_id, tag) VALUES (?,?)", (nid, tag))
    return nid


@app.route("/api/saved/<fp>/decide", methods=["POST"])
def decide_saved(fp):
    db = get_db()
    if not _table_ready(db):
        return jsonify({"error": "not_ready", "message": "Restart hg_ui to finish updating."}), 409
    r = _row(db, fp)
    if not r:
        return jsonify({"error": "gone", "message": "That save is no longer here."}), 404
    if r["decision"] is not None:
        return jsonify({"error": "decided", "message": "That one has already been handled.",
                        "decision": r["decision"], "note_id": r["note_id"]}), 409

    data = request.get_json(silent=True) or {}
    kind = data.get("as")
    if kind not in KINDS:
        return jsonify({"error": "bad_kind", "message": f"Choose one of: {', '.join(KINDS)}"}), 400

    # The title as shown in the inbox, which the person may have edited. Outer
    # whitespace only: a title is one line someone typed, unlike the body.
    title = (data["title"] if isinstance(data.get("title"), str) else r["title"]).strip()
    body = r["body"]
    # A line of the person's own, typed in the share sheet ("for the weekend").
    extra = data.get("extra").strip()[:2000] if isinstance(data.get("extra"), str) else ""
    if extra:
        body = (body.rstrip("\n") + "\n" + extra) if body.strip() else extra

    date = ""
    if kind == "reminder":
        date = (data.get("date") or "").strip() if isinstance(data.get("date"), str) else ""
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "bad_date", "message": "Pick a day for the reminder."}), 400
    if kind == "task" and not title:
        return jsonify({"error": "no_title", "message": "Give the task a name."}), 400
    target = None
    if kind in ("append", "link"):
        if not _has_intake(db):
            return jsonify({"error": "not_ready", "message": "Restart hg_ui to finish updating."}), 409
        tid = data.get("note_id")
        target = db.execute("SELECT * FROM notes WHERE id=?", (tid,)).fetchone() if isinstance(tid, str) else None
        if not target:
            return jsonify({"error": "no_target", "message": "That note is no longer here. Choose another way to save it."}), 404

    nid = None
    made = {}
    if kind == "append":
        nid = target["id"]
        before = target["body"] or ""
        if target["note_type"] == "checklist":
            have = {t.lower() for t in checklist_items(before)}
            new = [t for t in (checklist_items(body) or ([title] if title else [])) if t.lower() not in have]
            add = "\n".join(f"- [ ] {t}" for t in dict.fromkeys(new))
        else:
            add = body if body.strip() else title
        after = (before.rstrip("\n") + "\n" + add) if (add and before.strip()) else (before + add)
        db.execute("UPDATE notes SET body=? WHERE id=?", (after, nid))
        # The same state change an edit makes (routes_notes.update_note): a
        # checklist gaining items keeps its status, so adding groceries never
        # sends it back through the agent; a text note becomes 'dirty', which
        # the agent picks up on its normal schedule.
        if target["note_type"] != "checklist":
            db.execute("UPDATE note_state SET status='dirty', body_hash=? WHERE note_id=?", (_hash(after), nid))
        else:
            db.execute("UPDATE note_state SET body_hash=? WHERE note_id=?", (_hash(after), nid))
        made = {"append": {"note_id": nid, "before": before, "after": after}}
    elif kind == "link":
        if not body.strip():
            body, title = title, ""
        nid = _create(db, body, title, "text", no_actions=True, no_reminders=True)
        db.execute("INSERT OR IGNORE INTO backlinks (src_id, dst_id) VALUES (?,?)", (nid, target["id"]))
        made = {"link": {"note_id": nid, "target": target["id"]}}
    elif kind != "discard":
        # A title-only capture ("Pick up the dry cleaning") has no body. Rather
        # than a note whose title and body are the same words, the words become
        # the body and the title is left to be derived from it.
        if not body.strip():
            body, title = title, ""
        if kind == "checklist":
            items = checklist_items(body) or ([title] if title else [])
            body = "\n".join(f"- [ ] {t}" for t in items)
            nid = _create(db, body, title, "checklist", no_actions=True, no_reminders=True)
        elif kind == "reminder":
            nid = _create(db, body, title, "event", no_actions=True, no_reminders=False)
            db.execute("INSERT INTO reminders (id, note_id, title, datetime_hint, datetime_resolved, "
                       "description, source) VALUES (?,?,?,?,?,?, 'user')",
                       (_nanoid(10), nid, title or body.split("\n", 1)[0][:120], date, date, ""))
        elif kind == "task":
            nid = _create(db, body, title, "text", no_actions=False, no_reminders=True)
            db.execute("INSERT INTO action_items (id, note_id, text) VALUES (?,?,?)",
                       (_nanoid(10), nid, title[:300]))
        else:
            nid = _create(db, body, title, "text", no_actions=True, no_reminders=True)

    if _has_intake(db):
        db.execute("UPDATE saved_captures SET decision=?, note_id=?, decided_at=?, made=? WHERE fp=?",
                   ("discarded" if kind == "discard" else kind, nid, _now(), json.dumps(made), fp))
    else:
        db.execute("UPDATE saved_captures SET decision=?, note_id=?, decided_at=? WHERE fp=?",
                   ("discarded" if kind == "discard" else kind, nid, _now(), fp))
    db.commit()
    if nid:
        ev = "note_updated" if kind == "append" else "note_created"
        _broadcast(ev, _note_row(db.execute("SELECT * FROM notes WHERE id=?", (nid,)).fetchone()))
    _broadcast("saved_changed", {"fp": fp})
    log.info(f"saved capture {fp[:8]} -> {kind}" + (f" ({nid})" if nid else ""))
    return jsonify({"ok": True, "as": kind, "note_id": nid, "date": date or None,
                    "note_title": _note_title(db, nid) if kind == "append" else None})


@app.route("/api/saved/<fp>/undo", methods=["POST"])
def undo_saved(fp):
    """Puts a capture back in the inbox and removes the note it became.

    The note is deleted outright rather than sent to trash: it was created a
    moment ago by the choice being undone, so it holds nothing of the person's
    that the capture does not -- and a trashed copy would resurface as a
    duplicate the next time the same choice is made.
    """
    db = get_db()
    if not _table_ready(db):
        return jsonify({"error": "not_ready"}), 409
    r = _row(db, fp)
    if not r:
        return jsonify({"error": "gone"}), 404
    if r["decision"] is None:
        return jsonify({"ok": True, "already": True})
    made = _json(r["made"], {}) if "made" in r.keys() else {}
    deleted = updated = None
    if r["decision"] == "append":
        # Put the note back exactly as it was -- but only if nobody has edited it
        # since. Overwriting a later edit to undo an earlier append would lose
        # the person's own words, which is worse than keeping the added lines.
        a = made.get("append") or {}
        cur = db.execute("SELECT body FROM notes WHERE id=?", (a.get("note_id"),)).fetchone()
        if cur is not None:
            if cur["body"] != a.get("after"):
                return jsonify({"error": "edited", "message": "That note has changed since, so the lines were left in."}), 409
            db.execute("UPDATE notes SET body=? WHERE id=?", (a.get("before", ""), a["note_id"]))
            updated = a["note_id"]
    elif r["decision"] == "auto":
        # What the agent made by itself: its reminders. They live on a shared
        # note (the one bills use), which stays. The row is marked so the agent
        # stops applying this kind from this sender without asking.
        for rid in made.get("reminders") or []:
            db.execute("DELETE FROM reminders WHERE id=?", (rid,))
        meta = _json(r["meta"], {})
        meta["auto_undone"] = 1
        db.execute("UPDATE saved_captures SET meta=? WHERE fp=?", (json.dumps(meta), fp))
    elif r["note_id"]:
        db.execute("DELETE FROM notes WHERE id=?", (r["note_id"],))
        deleted = r["note_id"]
    if "made" in r.keys() and r["source"] == "sms" and not (r["body"] or "").strip():
        # The text of an SMS is not kept once it has been dealt with. With
        # nothing left to decide on, the row goes rather than returning empty.
        db.execute("DELETE FROM saved_captures WHERE fp=?", (fp,))
    elif "made" in r.keys():
        db.execute("UPDATE saved_captures SET decision=NULL, note_id=NULL, decided_at=NULL, made='{}' WHERE fp=?", (fp,))
    else:
        db.execute("UPDATE saved_captures SET decision=NULL, note_id=NULL, decided_at=NULL WHERE fp=?", (fp,))
    db.commit()
    if deleted:
        _broadcast("note_deleted", {"id": deleted})
    if updated:
        _broadcast("note_updated", _note_row(db.execute("SELECT * FROM notes WHERE id=?", (updated,)).fetchone()))
    _broadcast("saved_changed", {"fp": fp})
    return jsonify({"ok": True})
