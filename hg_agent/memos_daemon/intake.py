"""intake.py — one path for everything that arrives: propose what it becomes, or apply it when that is safe.

Everything here works on rows of `saved_captures` (the app owns that table; see hg_ui/schema.sql). Two sources fill
it: a Save pressed on Medha's brief (saved.py) and text messages (this module, fed from parts/sms_source.py).

THE SPLIT

    the agent writes   source, meta, proposal, proposed_at   -- and decision='auto' for what it applies itself
    the app writes     decision, note_id, made                -- what the person chose, and Undo

So nothing here creates a note from a person's save: a proposal is a suggestion the app pre-selects, and the person
taps. The one exception is decision='auto', which is limited to narrow kinds from businesses that rules recognise
completely (a train with its date and time, a delivery with its day). Every automatic action is listed in the app
under "Done for you" with Undo, and an Undo teaches this module to ask next time for that sender and kind.

WHAT IS NEVER DONE

  * A text from a person (a phone number, not a business header) is never applied automatically. It can only be
    proposed.
  * OTPs, promotions and payment alerts are never stored. Bills stay with sms.py, exactly as before.
  * A message's text is kept only while it is waiting for you, at most RETAIN_WAITING_DAYS, and is cleared a day
    after it is dealt with (the day is the Undo window).
  * The model is never asked about a message rules can settle, and never when the phone is hot.

Pure functions over the SQLite database plus an optional `draft(prompt) -> str` for the model, so the tests run
everything without a phone.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from . import sms
from .marks import words as note_words

RETAIN_WAITING_DAYS = 14        # an SMS nobody decided on is deleted after this
CLEAR_DECIDED_HOURS = 24        # the text of a decided SMS is cleared after this (the Undo window)
LEARN_DAYS = 90                 # a decided SMS row (no text by then) is kept this long, for learning, then deleted
MUTE_AFTER_REJECTIONS = 3       # this many discards from one sender, and none kept: stop proposing from it
FIRST_LOOK_DAYS = 2             # when intake first sees the inbox, only messages this recent are read
MAX_BODY = 2000
CORPUS_NOTES = 400              # how many recent notes a proposal is judged against
CORPUS_BODY = 3000              # and how much of each one's text

KINDS = ("note", "checklist", "reminder", "task", "append", "link")

_STOP = frozenset("""a an the and or of for to in on at by with your you is are was be been this that it its from
me my we our us i he she they them his her their as if so do did does not no yes ok okay pls please hi hello dear
will can could would should may might just also than then there here what when where who how which""".split())
_WORD = re.compile(r"[^\W\d_]{3,}", re.U)
_PREFIX = re.compile(r"^\s*(?:[-*•]\s*)?(?:\[[ xX]\]\s*)?")
_SHOPPING = re.compile(r"\b(grocer\w*|shopping|kirana|vegetables?|market|buy list|to buy|provisions)\b", re.I)
_TASK_VERBS = re.compile(r"^(?:please\s+)?(call|pay|buy|get|pick up|pickup|collect|book|send|submit|renew|"
                         r"fix|return|order|bring|check|email|message|reply|schedule|cancel|apply|transfer|"
                         r"recharge|clean|visit|meet|finish|prepare|print|sign)\b", re.I)


# ───────────────────────────── text helpers

def tokens(text: str) -> set[str]:
    return {w for w in (m.group().lower() for m in _WORD.finditer(text or "")) if w not in _STOP}


def checklist_items(raw: str) -> list[str]:
    """The app's rule for lines → items (server/saved.py, 99-boot.js), so a proposal counts what the app will make."""
    return [t for t in (_PREFIX.sub("", ln).strip() for ln in re.split(r"\r?\n", raw or "")) if t]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _first_line(text: str, cap: int = 80) -> str:
    line = (text or "").strip().split("\n", 1)[0].strip()
    return line if len(line) <= cap else line[:cap - 1].rstrip() + "…"


# ───────────────────────────── when

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WD_RE = re.compile(r"\b(?:on\s+|this\s+|next\s+)?(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?\b",
                    re.I)
_REL_RE = re.compile(r"\b(today|tonight|tomorrow|tmrw|tmr|day after tomorrow)\b", re.I)
_TIME_RE = re.compile(r"\b(?:at\s+|@\s*|dep[:.]?\s*|departs?\s+(?:at\s+)?|time[:.]?\s*)?"
                      r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|hrs|hours)?\b", re.I)
_TIME_LEAD = ("at", "@", "dep", "depart", "time")


def parse_when(text: str, now: datetime) -> tuple[str | None, str | None]:
    """(YYYY-MM-DD, HH:MM) found in a message, either may be None. A date with no year takes the next occurrence."""
    t = " ".join((text or "").split())
    today = now.date()
    day = None
    rel = _REL_RE.search(t)
    if rel:
        w = rel.group(1).lower()
        day = today + timedelta(days=2 if w.startswith("day after") else 0 if w in ("today", "tonight") else 1)
    if day is None:
        d = sms._parse_date(t, now)
        if d:
            day = datetime.strptime(d, "%Y-%m-%d").date()
    if day is None:
        m = _WD_RE.search(t)
        if m:
            ahead = (_WEEKDAYS.index(m.group(1)[:3].lower()) - today.weekday()) % 7
            if "next" in m.group(0).lower() and ahead == 0:
                ahead = 7
            day = today + timedelta(days=ahead)
    hhmm = None
    for m in _TIME_RE.finditer(t):
        h, mi, ap = int(m.group(1)), m.group(2), (m.group(3) or "").lower().replace(".", "")
        lead = m.group(0).lower().startswith(_TIME_LEAD)
        # A date's numbers ("25-11-2026") and amounts are not times: a time needs a colon, am/pm, or "at".
        if not (ap or mi is not None or lead):
            continue
        if mi is None and not ap and not m.group(0).lower().startswith(("at", "@")):
            continue
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if h > 23 or (mi and int(mi) > 59):
            continue
        if t[max(0, m.start() - 1):m.start()] in ("-", "/", "."):
            continue
        hhmm = f"{h:02d}:{int(mi or 0):02d}"
        break
    if rel and rel.group(1).lower() == "tonight" and hhmm is None:
        hhmm = "20:00"
    return (day.isoformat() if day else None), hhmm


# ───────────────────────────── the corpus a proposal is judged against

def _notes(db, limit: int = CORPUS_NOTES) -> list[dict]:
    """Recent notes, each with its tokens worked out ONCE.

    Tokens are what every comparison below reads, and the same few hundred notes are compared against every item
    in a pass. Tokenising them per comparison was the cost; tokenising per pass is the floor. Only the first
    CORPUS_BODY characters of a body are read, so one very long note cannot dominate memory or time."""
    rows = db.execute(
        "SELECT n.id, substr(n.body, 1, ?) body, n.note_type, n.user_title, "
        "(SELECT title FROM enrichments e WHERE e.note_id=n.id ORDER BY enriched_at DESC, rowid DESC LIMIT 1) etitle "
        "FROM notes n WHERE COALESCE(n.archived,0)=0 AND COALESCE(n.hidden,0)=0 "
        "AND NOT (COALESCE(n.protected,0)=1 AND COALESCE(n.enrich_optout,0)=1) "
        "ORDER BY n.updated_at DESC LIMIT ?", (CORPUS_BODY, limit)).fetchall()
    out = []
    for r in rows:
        body = note_words(r["body"])
        title = (r["user_title"] or r["etitle"] or _first_line(body, 60) or "").strip()
        tt = tokens(title)
        out.append({"id": r["id"], "type": r["note_type"] or "text", "title": title, "body": body,
                    "tt": tt, "tok": tt | tokens(body)})
    return out


def _best_list(notes: list[dict], items: list[str], title: str) -> tuple[dict | None, float, str]:
    """The open checklist these items most likely belong on, how sure, and why."""
    new = set().union(*(tokens(i) for i in items)) if items else set()
    shoppingish = bool(items) and all(len(i.split()) <= 4 for i in items)
    mine = tokens(title)
    best, best_score, why = None, 0.0, ""
    for n in notes:
        if n["type"] != "checklist":
            continue
        shared = new & n["tok"]
        score = len(shared) / max(1, len(new))
        reason = f"shares {len(shared)} item{'s' if len(shared) != 1 else ''} with {n['title']}"
        if shared and (len(shared) >= 2 or score >= 0.5):
            score += 0.5
        elif shoppingish and _SHOPPING.search(n["title"]):
            score, reason = 0.45, f"looks like shopping, and {n['title']} is your shopping list"
        elif mine & n["tt"]:
            score, reason = 0.45, f"same name as your list {n['title']}"
        else:
            continue
        if score > best_score:
            best, best_score, why = n, score, reason
    return best, best_score, why


def _best_related(notes: list[dict], text: str) -> tuple[dict | None, float]:
    mine = tokens(text)
    if len(mine) < 3:
        return None, 0.0
    best, best_score = None, 0.0
    for n in notes:
        shared = mine & n["tok"]
        if len(shared) < 3:
            continue
        score = len(shared) / len(mine)
        if n["tt"] & mine:
            score += 0.2                                  # sharing the note's own name is the strongest hint
        if score > best_score:
            best, best_score = n, score
    return (best, best_score) if best_score >= 0.5 else (None, 0.0)


# ───────────────────────────── proposals

def propose(db, title: str, body: str, now: datetime, origin: str = "", notes: list[dict] | None = None) -> dict:
    """What this should become, by rules, against the notes that exist now. Always returns a proposal.

    `notes` lets a caller proposing for several items read the corpus once (see propose_waiting)."""
    text = body if (body or "").strip() else (title or "")
    items = checklist_items(text)
    if notes is None:
        notes = _notes(db)
    if len(items) >= 2:
        target, score, why = _best_list(notes, items, title)
        if target:
            have = {i.lower() for i in checklist_items(target["body"])}
            fresh = [i for i in items if i.lower() not in have]
            return {"kind": "append", "note_id": target["id"], "items": fresh, "title": target["title"],
                    "why": why[0].upper() + why[1:], "confidence": round(min(0.9, score), 2), "by": "rules"}
        return {"kind": "checklist", "title": (title or "").strip()[:80] or f"List from {origin or 'a message'}",
                "why": f"{len(items)} lines, one item each", "confidence": 0.6, "by": "rules"}
    day, hhmm = parse_when(text, now)
    if day and day >= now.date().isoformat():
        when = datetime.strptime(day, "%Y-%m-%d").strftime("%a %d %b") + (f", {hhmm}" if hhmm else "")
        p = {"kind": "reminder", "date": day, "title": _first_line(text) or title, "why": f"Mentions {when}",
             "confidence": 0.7, "by": "rules"}
        if hhmm:
            p["time"] = hhmm
        return p
    if _TASK_VERBS.match((text or "").strip()):
        return {"kind": "task", "title": _first_line(text), "why": "Reads like something to do",
                "confidence": 0.6, "by": "rules"}
    rel, rscore = _best_related(notes, f"{title}\n{text}")
    if rel:
        return {"kind": "link", "note_id": rel["id"], "title": (title or "").strip()[:80],
                "why": f"Belongs with {rel['title']}", "confidence": round(min(0.8, rscore), 2), "by": "rules"}
    return {"kind": "note", "title": (title or "").strip()[:80], "why": "", "confidence": 0.4, "by": "rules"}


_JSON_RE = re.compile(r"\{.*\}", re.S)


def _ask_model(draft, prompt: str) -> dict | None:
    try:
        raw = draft(prompt) or ""
    except Exception:
        return None
    m = _JSON_RE.search(raw)
    if not m:
        return None
    try:
        v = json.loads(m.group())
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _future_day(d, now: datetime) -> str | None:
    """d if it is a valid YYYY-MM-DD today or later, else None. The one test every model date passes."""
    if not isinstance(d, str):
        return None
    try:
        return d if datetime.strptime(d, "%Y-%m-%d").date() >= now.date() else None
    except ValueError:
        return None


def refine(base: dict, title: str, body: str, origin: str, now: datetime, draft) -> dict:
    """Let the model improve a rules proposal: a better title, and the kind when rules only guessed.

    Rules keep the last word on STRUCTURE they can see (a list stays a list, a corpus match stays an append or a
    link), and on anything that must be valid: a model's date is used only if it parses and is not in the past."""
    if draft is None:
        return base
    text = (body or title or "")[:MAX_BODY]
    prompt = ("Decide what this message should become in a personal notes app.\n"
              f"Today is {now:%A %d %B %Y}.\n"
              'Reply with one JSON object only: {"kind": "note|checklist|reminder|task", '
              '"title": "at most 8 words", "date": "YYYY-MM-DD or empty"}\n\n'
              f"From: {origin or 'unknown'}\nMessage:\n{text}")
    v = _ask_model(draft, prompt)
    if not v:
        return base
    out = dict(base)
    t = v.get("title")
    if isinstance(t, str) and 2 <= len(t.strip()) <= 80 and base["kind"] != "append":
        out["title"] = t.strip()
    k = v.get("kind")
    if base["kind"] in ("append", "link", "checklist"):
        pass
    elif k == "reminder":
        d = _future_day(v.get("date"), now)
        if d:
            out.update(kind="reminder", date=d)
            out["why"] = out.get("why") or f"Mentions {datetime.strptime(d, '%Y-%m-%d'):%a %d %b}"
    elif k in ("note", "task"):
        out["kind"] = k
        out.pop("date", None)
    if out != base:
        out["by"] = "model"
    return out


def columns_ready(db) -> bool:
    try:
        cols = {c[1] for c in db.execute("PRAGMA table_info(saved_captures)")}
    except Exception:
        return False
    return {"source", "meta", "proposal", "proposed_at", "made"} <= cols


def propose_waiting(db, now: datetime, draft=None, limit: int = 20, model_budget: int = 2) -> int:
    """Write a proposal for every waiting save that has none. Rules always; the model for up to `model_budget`."""
    if not columns_ready(db):
        return 0
    rows = db.execute("SELECT * FROM saved_captures WHERE decision IS NULL AND proposal IS NULL AND source='medha' "
                      "ORDER BY COALESCE(saved_at,0) DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        return 0                                          # the common case: read nothing at all
    notes = _notes(db)
    for r in rows:
        p = propose(db, r["title"], r["body"], now, r["origin"], notes=notes)
        if draft is not None and model_budget > 0:
            p = refine(p, r["title"], r["body"], r["origin"], now, draft)
            model_budget -= 1
        db.execute("UPDATE saved_captures SET proposal=?, proposed_at=? WHERE fp=?", (json.dumps(p), _now_iso(), r["fp"]))
    db.commit()
    return len(rows)


# ───────────────────────────── SMS

_TRAIN_RE = re.compile(r"\bPNR\b", re.I)
_TRN_RE = re.compile(r"\b(?:TRN|train(?:\s*no)?)\s*[:.\-]?\s*(\d{5})\b", re.I)
_DOJ_RE = re.compile(r"\bDOJ\s*[:.\-]?\s*(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})", re.I)
_DEP_RE = re.compile(r"\b(?:dep|departure|departs?)\s*(?:time)?\s*[:.\-]?\s*(?:at\s+)?(\d{1,2}[:.]\d{2})", re.I)
_ROUTE_RE = re.compile(r"\b([A-Z]{2,5})\s*(?:-|to)\s*([A-Z]{2,5})\b")
_FLIGHT_RE = re.compile(r"\bflight\b", re.I)
_FLIGHT_NO_RE = re.compile(r"\b((?:6E|AI|UK|SG|QP|IX|I5|G8|EK|QR|SQ|LH|BA)\s?-?\d{2,4})\b")
_BUS_RE = re.compile(r"\bbus\b.*\b(boarding|departure|seat|ticket)\b|\b(boarding|ticket)\b.*\bbus\b", re.I)
_HOTEL_RE = re.compile(r"\bcheck[- ]?in\b", re.I)
_STAY_RE = re.compile(r"\b(booking|reservation|stay|hotel)\b", re.I)
_SHOW_RE = re.compile(r"\b(?:movie|show|screen|audi)\b.*\b(?:ticket|booking|seats?)\b|\bbooking id\b.*\b(?:screen|show)\b", re.I)
_APPT_RE = re.compile(r"\b(appointment|consultation|vaccination|test is scheduled|slot (?:is )?(?:confirmed|booked))\b", re.I)
_DOCTOR_RE = re.compile(r"\b(Dr\.?\s+[A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z]+)?)")
_DELIVERY_RE = re.compile(r"\b(out for delivery|will be delivered|arriving (?:today|tomorrow|on|by)|expected (?:delivery )?(?:by|on)|"
                          r"delivery (?:by|on|expected|scheduled)|is on (?:its|the) way)\b", re.I)
_DELIVERED_RE = re.compile(r"\b(?:has been|was|successfully)\s+delivered\b|\bdelivered\s+(?:today|to you|successfully)\b", re.I)
_CANCEL_RE = re.compile(r"\bcancel+ed\b|\bcancellation (?:is )?confirmed\b", re.I)
_SPEND_RE = re.compile(r"\b(debited|credited|spent|txn|transaction|upi|sent rs|received rs|withdrawn|refund)\b", re.I)

_BRANDS = (("irctc", "IRCTC"), ("amazon", "Amazon"), ("amzn", "Amazon"), ("flpkrt", "Flipkart"), ("flipkart", "Flipkart"),
           ("swiggy", "Swiggy"), ("zomato", "Zomato"), ("indigo", "IndiGo"), ("goindigo", "IndiGo"), ("airind", "Air India"),
           ("vistara", "Vistara"), ("apollo", "Apollo"), ("practo", "Practo"), ("redbus", "redBus"), ("bmyshow", "BookMyShow"),
           ("bkmysh", "BookMyShow"), ("myntra", "Myntra"), ("bigbkt", "bigbasket"), ("blinkit", "Blinkit"),
           ("zepto", "Zepto"), ("delhivery", "Delhivery"), ("bluedart", "Blue Dart"), ("ekart", "Ekart"),
           ("mmtrip", "MakeMyTrip"), ("goibibo", "Goibibo"), ("oyo", "OYO"), ("uber", "Uber"), ("ola", "Ola"))
_BRAND_IN_BODY = tuple((re.compile(rf"\b{re.escape(k)}\b", re.I), n) for k, n in _BRANDS)


def brand(sender: str, body: str = "") -> str:
    head = (sender.split("-", 1)[1] if "-" in sender else sender).split("-")[0].lower()
    for key, name in _BRANDS:
        if key in head:
            return name
    for rx, name in _BRAND_IN_BODY:
        if rx.search(body or ""):
            return name
    return head.upper() if len(head) >= 3 else (sender or "A business")


def is_personal(sender: str) -> bool:
    s = (sender or "").strip()
    if sms._HEADER_RE.match(s):
        return False
    return bool(re.search(r"\d{6,}", re.sub(r"[\s\-()+]", "", s))) or not re.search(r"\d", s)


def sender_key(sender: str) -> str:
    """A stable key for one sender, so learning works without storing the number itself."""
    raw = re.sub(r"\D", "", sender or "") or (sender or "").lower()
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _shown_sender(sender: str, name: str = "") -> str:
    if name:
        return name[:40]
    digits = re.sub(r"\D", "", sender or "")
    if len(digits) >= 6:
        return ("+" if (sender or "").startswith("+") else "") + "••••" + digits[-4:]
    return (sender or "")[:24]


def classify(sender: str, body: str, now: datetime | None = None) -> str:
    """One word for what a message is. The order matters: an OTP that mentions a booking is still an OTP.

    `now` is the moment the message is judged at -- the same one the caller uses for everything else. Reading the
    real clock here instead made a bill's due date count against a different day than the rest of take_sms."""
    b = " ".join((body or "").split())
    if not b:
        return "empty"
    if sms.is_otp(b):
        return "otp"
    if is_personal(sender):
        return "personal"
    ok, why = sms.sender_ok(sender)
    if not ok and why == "promo_header":
        return "promo"
    if sms._PROMO_RE.search(b) and not (sms._DUE_RE.search(b) or _TRAIN_RE.search(b) or _APPT_RE.search(b)
                                         or _DELIVERY_RE.search(b)):
        return "promo"
    if _DELIVERED_RE.search(b):
        return "delivered"
    if _CANCEL_RE.search(b):
        return "cancelled"
    if sms.parse(b, sender, now or datetime.now())[0] is not None or sms.payment_evidence(b):
        return "bill"                                    # sms.scan owns bills and their payments
    if _TRAIN_RE.search(b) and (_TRN_RE.search(b) or _DOJ_RE.search(b)):
        return "train"
    if _FLIGHT_RE.search(b) and (_FLIGHT_NO_RE.search(b) or "pnr" in b.lower()):
        return "flight"
    if _BUS_RE.search(b):
        return "bus"
    if _HOTEL_RE.search(b) and _STAY_RE.search(b):
        return "hotel"
    if _SHOW_RE.search(b):
        return "show"
    if _APPT_RE.search(b):
        return "appointment"
    if _DELIVERY_RE.search(b):
        return "delivery"
    if _SPEND_RE.search(b):
        return "spend"
    return "other"


BOOKINGS = ("train", "flight", "bus", "hotel", "show", "appointment")
AUTO_CLASSES = BOOKINGS + ("delivery",)
_LABEL = {"train": "Train booking", "flight": "Flight booking", "bus": "Bus booking", "hotel": "Hotel booking",
          "show": "Show booking", "appointment": "Appointment", "delivery": "Delivery"}


def template(cls: str, sender: str, body: str, now: datetime) -> dict | None:
    """Title, day and time a recognised business message carries, or None when it does not carry a day."""
    b = " ".join((body or "").split())
    who = brand(sender, b)
    day, hhmm = parse_when(b, now)
    if cls in ("train", "flight"):
        dep = _DEP_RE.search(b)
        if dep:
            hhmm = dep.group(1).replace(".", ":").zfill(5)
        route = _ROUTE_RE.search(b)
        leg = f" {route.group(1)}–{route.group(2)}" if route else ""
        if cls == "train":
            m = _DOJ_RE.search(b)
            if m:
                day = sms._parse_date(m.group(1), now) or day
            trn = _TRN_RE.search(b)
            title = "Train" + (f" {trn.group(1)}" if trn else "") + leg
        else:
            no = _FLIGHT_NO_RE.search(b)
            title = "Flight" + (f" {no.group(1).replace(' ', '')}" if no else "") + leg
    elif cls == "delivery":
        title, hhmm = f"{who} delivery", None
    elif cls == "appointment":
        doc = _DOCTOR_RE.search(b)
        title = "Appointment" + (f" with {doc.group(1)}" if doc else f" · {who}")
    else:
        title = f"{_LABEL[cls]} · {who}"
    if not day:
        return None
    return {"title": title[:80], "date": day, "time": hhmm, "brand": who}


def _sender_rows(db, skey: str):
    # The key is written with json.dumps's default separators, so this LIKE matches exactly what take_sms stored.
    return db.execute("SELECT fp, decision, proposal, made, meta FROM saved_captures WHERE source='sms' AND meta LIKE ?",
                      (f'%"skey": "{skey}"%',)).fetchall()


def _sender_history(db, skey: str) -> dict:
    out = {"rejected": 0, "kept": 0, "undone": set()}
    for r in _sender_rows(db, skey):
        meta = json.loads(r["meta"] or "{}")
        if r["decision"] == "discarded":
            out["rejected"] += 1
        elif r["decision"] and r["decision"] not in ("auto", "settled"):
            out["kept"] += 1
        if meta.get("auto_undone"):
            out["undone"].add(meta.get("class"))
    return out


def muted(db, skey: str, history: dict | None = None) -> bool:
    h = history or _sender_history(db, skey)
    return h["rejected"] >= MUTE_AFTER_REJECTIONS and h["kept"] == 0


def _remind(db, title: str, day: str, hhmm: str | None, body: str, now: datetime) -> str | None:
    stamp = f"{day}T{hhmm or '09:00'}"
    try:
        at = datetime.strptime(stamp, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    if at < now.replace(tzinfo=None) - timedelta(minutes=30):
        if day != now.date().isoformat():
            return None
        stamp = (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")   # today, already past 09:00: soon instead
    rid = sms._nanoid(10)
    db.execute("INSERT INTO reminders (id, note_id, title, datetime_hint, datetime_resolved, description, source) "
               "VALUES (?,?,?,?,?,?, 'user')", (rid, sms.host_note(db), title, stamp, stamp, body))
    return rid


def _settle(db, skey: str, families: tuple, day: str | None) -> int:
    """Close what a 'delivered' or 'cancelled' message from the same sender makes unnecessary."""
    n = 0
    for r in _sender_rows(db, skey):
        if r["decision"] not in (None, "auto"):
            continue
        if json.loads(r["meta"] or "{}").get("class") not in families:
            continue
        p = json.loads(r["proposal"] or "{}")
        if day and p.get("date") and p.get("date") != day:
            continue
        for rid in (json.loads(r["made"] or "{}").get("reminders") or []):
            db.execute("UPDATE reminders SET dismissed=1, description='' WHERE id=?", (rid,))
        if r["decision"] is None:
            db.execute("UPDATE saved_captures SET decision='settled', decided_at=? WHERE fp=?", (_now_iso(), r["fp"]))
        n += 1
    return n


def take_sms(db, messages: list, now: datetime | None = None, cfg: dict | None = None) -> dict:
    """Everything sms.scan does not keep, sorted. Returns counts by what happened.

    Bills, OTPs, promotions and payment alerts are left alone (sms.scan has the bills). Recognised bookings and
    deliveries from businesses are applied when complete; texts from people are proposed; any other business
    message waits, unproposed and unseen, for the model to judge (see judge_waiting)."""
    now = (now or datetime.now()).replace(tzinfo=None)
    cfg = cfg or {}
    stats = {"seen": 0, "auto": 0, "proposed": 0, "waiting": 0, "settled": 0, "dropped": 0, "muted": 0}
    if not columns_ready(db):
        return stats
    stored = float(sms._get_setting(db, "intake_sms_since", "0") or 0)
    floor = stored or (now - timedelta(days=int(cfg.get("first_look_days", FIRST_LOOK_DAYS)))).timestamp() * 1000
    newest = floor
    notes = None                                          # read the corpus only if a person's text needs it
    for msg in messages or []:
        if not isinstance(msg, dict) or str(msg.get("type") or "inbox").lower() not in ("inbox", ""):
            continue
        sender = str(msg.get("number") or msg.get("sender") or "").strip()
        body = " ".join(str(msg.get("body") or "").split())[:MAX_BODY]
        rec = sms._received(msg, now)
        ms = rec.timestamp() * 1000
        if ms <= floor:
            continue
        newest = max(newest, ms)
        stats["seen"] += 1
        cls = classify(sender, body, now)
        if cls in ("empty", "otp", "promo", "bill", "spend"):
            stats["dropped"] += 1
            continue
        skey = sender_key(sender)
        if cls in ("delivered", "cancelled"):
            fams = ("delivery",) if cls == "delivered" else BOOKINGS
            stats["settled"] += _settle(db, skey, fams, parse_when(body, now)[0] if cls == "cancelled" else None)
            continue
        history = _sender_history(db, skey)
        if muted(db, skey, history):
            stats["muted"] += 1
            continue
        fp = "sms:" + sms._msg_key(sender, rec, body)
        if db.execute("SELECT 1 FROM saved_captures WHERE fp=?", (fp,)).fetchone():
            continue
        personal = cls == "personal"
        name = str(msg.get("name") or msg.get("contact") or "") if personal else ""
        meta = {"sender": _shown_sender(sender, name), "skey": skey, "class": cls, "personal": 1 if personal else 0}
        origin = meta["sender"] if personal else brand(sender, body)
        masked = sms._mask(body)
        proposal, decision, made = None, None, {}
        if cls in AUTO_CLASSES:
            t = template(cls, sender, body, now)
            if t and t["date"] >= now.date().isoformat():
                when = datetime.strptime(t["date"], "%Y-%m-%d").strftime("%a %d %b") + (f", {t['time']}" if t["time"] else "")
                proposal = {"kind": "reminder", "date": t["date"], "title": t["title"] + (f" at {t['time']}" if t["time"] else ""),
                            "why": f"{_LABEL[cls]}, {when}", "confidence": 0.9, "by": "rules"}
                if t["time"]:
                    proposal["time"] = t["time"]
                complete = cls == "delivery" or bool(t["time"])
                if complete and cls not in history["undone"]:
                    rid = _remind(db, proposal["title"], t["date"], t["time"], masked, now)
                    if rid:
                        decision, made = "auto", {"reminders": [rid]}
        elif personal:
            if notes is None:
                notes = _notes(db)
            p = propose(db, "", body, now, origin, notes=notes)
            # Chit-chat has nothing to propose by rules: it waits for the model, unseen, or ages out.
            proposal = p if p["kind"] in ("reminder", "task", "checklist", "append") else None
        db.execute("INSERT OR IGNORE INTO saved_captures (fp, origin, title, body, posted_at, saved_at, source, meta, "
                   "proposal, proposed_at, decision, decided_at, made) VALUES (?,?,?,?,?,?, 'sms', ?,?,?,?,?,?)",
                   (fp, origin[:60], "", masked, int(ms), int(ms), json.dumps(meta),
                    json.dumps(proposal) if proposal else None, _now_iso() if proposal else None,
                    decision, _now_iso() if decision else None, json.dumps(made)))
        if decision == "auto":
            stats["auto"] += 1
        elif proposal:
            stats["proposed"] += 1
        else:
            stats["waiting"] += 1
    if newest > floor or not stored:
        sms._set_setting(db, "intake_sms_since", str(int(newest)))
    db.commit()
    return stats


def judge_waiting(db, now: datetime, draft, budget: int = 2) -> int:
    """Ask the model about SMS rows nobody has proposed for yet: is there anything to do here, and what.

    A row the model finds nothing in is deleted -- its text was only kept to ask the question. A person's text can
    become a proposal, never an action."""
    if draft is None or budget <= 0 or not columns_ready(db):
        return 0
    rows = db.execute("SELECT * FROM saved_captures WHERE source='sms' AND decision IS NULL AND proposal IS NULL "
                      "ORDER BY created_at LIMIT ?", (budget,)).fetchall()
    if not rows:
        return 0
    notes = _notes(db)
    for r in rows:
        meta = json.loads(r["meta"] or "{}")
        prompt = ("Is there anything in this text message that its reader should do, remember, or be reminded of? "
                  f"Today is {now:%A %d %B %Y}.\n"
                  'Reply with one JSON object only: {"actionable": true|false, "kind": "note|reminder|task", '
                  '"title": "at most 8 words", "date": "YYYY-MM-DD or empty"}\n\n'
                  f"From: {'a person' if meta.get('personal') else r['origin']}\nMessage:\n{r['body']}")
        v = _ask_model(draft, prompt)
        if v is None:
            continue                                      # no answer: ask again on a later pass
        if v.get("actionable") is not True:
            db.execute("DELETE FROM saved_captures WHERE fp=?", (r["fp"],))
            continue
        base = propose(db, "", r["body"], now, r["origin"], notes=notes)
        kind = v.get("kind") if v.get("kind") in ("note", "reminder", "task") else base["kind"]
        p = dict(base, by="model")
        t = v.get("title")
        if isinstance(t, str) and 2 <= len(t.strip()) <= 80:
            p["title"] = t.strip()
        if kind == "reminder":
            d = _future_day(v.get("date"), now)
            if d:
                p.update(kind="reminder", date=d, why=f"Mentions {datetime.strptime(d, '%Y-%m-%d'):%a %d %b}")
            elif base["kind"] != "reminder":
                p["kind"] = "note"
        elif base["kind"] not in ("append", "link"):
            p["kind"] = kind
            p.pop("date", None)
        db.execute("UPDATE saved_captures SET proposal=?, proposed_at=? WHERE fp=?", (json.dumps(p), _now_iso(), r["fp"]))
    db.commit()
    return len(rows)


def housekeep(db, now: datetime | None = None) -> dict:
    """Keep a message's text only as long as it is useful. Saves from Medha are never touched here."""
    out = {"cleared": 0, "expired": 0, "forgotten": 0}
    if not columns_ready(db):
        return out
    if now is None:
        now_utc = datetime.now(timezone.utc)
    else:
        now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    cut_decided = (now_utc - timedelta(hours=CLEAR_DECIDED_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
    cut_waiting = (now_utc - timedelta(days=RETAIN_WAITING_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    out["cleared"] = db.execute("UPDATE saved_captures SET body='' WHERE source='sms' AND decision IS NOT NULL "
                                "AND body<>'' AND decided_at < ?", (cut_decided,)).rowcount
    out["expired"] = db.execute("DELETE FROM saved_captures WHERE source='sms' AND decision IS NULL AND created_at < ?",
                                (cut_waiting,)).rowcount
    # A decided row keeps no text, only what learning needs (who sent it, what you chose). Kept for ever, every new
    # text scanned more of them; a sender you rejected three times a season ago is not one to mute today either.
    cut_learn = (now_utc - timedelta(days=LEARN_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    out["forgotten"] = db.execute("DELETE FROM saved_captures WHERE source='sms' AND decision IS NOT NULL AND decided_at < ?",
                                  (cut_learn,)).rowcount
    db.commit()
    return out


def forget(db) -> int:
    """Remove everything intake kept from messages (the SMS Forget button), and the reminders it made."""
    if not columns_ready(db):
        return 0
    for r in db.execute("SELECT made FROM saved_captures WHERE source='sms'").fetchall():
        for rid in (json.loads(r["made"] or "{}").get("reminders") or []):
            db.execute("DELETE FROM reminders WHERE id=?", (rid,))
    n = db.execute("DELETE FROM saved_captures WHERE source='sms'").rowcount
    db.execute("DELETE FROM settings WHERE key='intake_sms_since'")
    return n
