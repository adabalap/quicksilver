"""Ask your notes (Notes / Chat / Write): request, answer write-back, and reference checking."""
import json
import re
from flask import jsonify, request

from . import askq, changes, when
from .marks import words as note_words
from .core import _broadcast, _nanoid, _now, app, get_db, local_day
from .words import WORD, words as all_words
from .notes_common import _note_row
from .search import MAX_ASK_EXCERPT_CHARS, _retrieve


# ── API: Ask your notes (retrieval-augmented Q&A, generated on-device) ───────
# hg_ui never calls the model. It does retrieval (identical ranking to
# /api/search — same helpers, so the two can never drift apart) and writes a
# pending row; the daemon polls ask_requests directly via SQLite, same as it
# already polls note_state for dirty notes, generates locally, and POSTs the
# result to /api/ask/answer below. See schema.sql for the full flow comment.
MAX_ASK_EXCERPTS      = 5     # notes handed to the model per question
MAX_WRITE_EXCERPTS    = 14    # "write from my notes" reads more notes, and more of each
MAX_WRITE_EXCERPT_CHARS = 1400
_WRITE_NOISE = frozenset("""write build make create draft compose prepare generate
    blog article post white paper whitepaper essay report summary guide document
    tutorial based notes note treasured saved stored about around using from
    please me can could would some into""".split())

# _keyword_ranked OR-matches every word in the query, stopwords included — correct
# for /api/search, where a human skims the result list and ignores noise. Ask
# hands the top hits straight to the model as ground truth, so a stopword like
# "the" pulling in an unrelated note (any question with "the" in it will
# prefix-match any note containing "the") is a real problem there in a way it
# isn't for a list a person can eyeball. Stripped only for this endpoint.
_ASK_STOPWORDS = when.SMALL

# After a list ("what's pending?"), "tell me more", "any dates?" and "which one is urgent?" are about the list.
_FOLLOW_GENERIC = frozenset("""more else related that those these them it one ones date dates deadline deadlines
    urgent important first next soonest oldest most compare group sort explain detail details""".split())
MAX_WINDOW_EXCERPTS = 10      # notes handed to the model for a whole-period question
MAX_WINDOW_CHARS = 450

def _ask_search_text(text: str) -> str:
    words = [w for w in re.split(r"\s+", text.lower()) if w]
    stripped = [w for w in words if w not in _ASK_STOPWORDS]
    return " ".join(stripped) if stripped else text

def _clean_ask_history(raw) -> list:
    """Validate the client-supplied conversation so far: at most the last 2
    turns, plain strings only, inline [n] markers stripped (they refer to a
    previous request's numbering and would confuse the model), lengths capped."""
    out = []
    if not isinstance(raw, list):
        return out
    for t in raw[-8:]:                      # bounded input, validated BEFORE taking the last 2
        if not isinstance(t, dict):
            continue
        q = str(t.get("question") or "").strip()[:300]
        a = re.sub(r"\s*\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]", "", str(t.get("answer") or "")).strip()[:600]
        ids = [str(x)[:32] for x in (t.get("cited_note_ids") or []) if isinstance(x, str)][:5]
        if q and a:
            out.append({"question": q, "answer": a, "cited_note_ids": ids})
    return out[-2:]

def _ask_excerpt(n: dict) -> dict:
    """Condense a note to what the daemon needs: a title (enriched title, else
    the same short-body fallback _note_row already uses for related-note
    labels) and text (the enriched summary when there is one — already
    condensed — else the raw body), trimmed to MAX_ASK_EXCERPT_CHARS."""
    enr = n.get("enrichment") or {}
    title = (enr.get("title") or "").strip()
    body = note_words(n.get("body")).strip()
    if not title:
        title = (body[:48] + "…") if len(body) > 48 else (body or "Untitled note")
    text = (enr.get("summary") or "").strip() or body
    if len(text) > MAX_ASK_EXCERPT_CHARS:
        text = text[:MAX_ASK_EXCERPT_CHARS] + "…"
    return {"id": n["id"], "title": title, "text": text,
            "date": n.get("created_at"), "tags": (n.get("tags") or [])[:4]}

# ── Ask references: what each cited note actually says, and whether it backs
# the sentence that cites it. Deterministic and cheap (no model call): the
# model's [n] marker is a claim, this is the check. Lexical on purpose — it
# runs on the PWA side from data already stored (answer text + the excerpts the
# model was shown), so it works identically whether the answer arrived over SSE
# or was re-fetched, and needs no schema change.
_REF_MARK = re.compile(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]")
_REF_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_ABBR = re.compile(r"\b(Dr|Mr|Mrs|Ms|Prof|St|Sr|Jr|vs|No|e\.g|i\.e)\.", re.I)

def _split_sents(text: str) -> list:
    """Sentence split that doesn't break after 'Dr.', 'Mr.', etc."""
    t = _ABBR.sub(lambda m: m.group(1) + "\x00", text or "")
    return [x.replace("\x00", ".").strip() for x in _REF_SPLIT.split(t) if x.strip()]

def _ref_words(text: str) -> dict:
    """{stem: original word} for the content words of `text`."""
    out = {}
    for w in all_words(text):
        if w in _ASK_STOPWORDS:
            continue
        if w.isascii():
            if len(w) < 3 and not any(ch.isdigit() for ch in w):
                continue
            stem = w if any(ch.isdigit() for ch in w) else w[:5]
        else:
            if len(w) < 2:
                continue
            stem = w[:4]            # Telugu etc.: crude suffix tolerance
        out.setdefault(stem, w)
    return out

_HASHTAG = re.compile(rf"(?<!\w)#(?:{WORD}|[_-])+")

def _latin_share(text: str) -> float:
    """Share of the letters in `text` that are Latin script (0..1)."""
    letters = [c for c in text or "" if c.isalpha()]
    return (sum(1 for c in letters if c.isascii()) / len(letters)) if letters else 1.0

def _ask_refs(answer: str, excerpts: list, cited_ids: list) -> list:
    """One reference per cited note, numbered by its position in `excerpts`
    (the same number the model was given). See block comment above."""
    refs = []
    if not answer or not excerpts:
        return refs
    sents = _split_sents(answer)
    for idx, ex in enumerate(excerpts):
        if ex.get("id") not in (cited_ids or []):
            continue
        n = idx + 1
        mine = [x for x in sents if re.search(r"\[[^\]]*\b%d\b[^\]]*\]" % n, x)]
        claim = " ".join(_REF_MARK.sub(" ", x) for x in (mine or sents))
        cw = _ref_words(claim)
        text = ex.get("text") or ""
        ex_stems = _ref_words((ex.get("title") or "") + " " + text)
        hit = [st for st in cw if st in ex_stems]
        score = (len(hit) / len(cw)) if cw else 0.0
        level = ("partial" if len(cw) < 2 else
                 "strong" if score >= 0.5 else "partial" if score >= 0.2 else "weak")
        # The check compares words, so it cannot judge a note written in another
        # script than the answer (an English answer citing a Telugu note shares
        # no words with it). It used to call every such source "weak support";
        # now it says nothing rather than something false.
        if abs(_latin_share(claim) - _latin_share((ex.get("title") or "") + " " + text)) > 0.5:
            level = None
        # Best-matching sentence of the excerpt = the evidence snippet. Hashtags
        # are left out: they are shown as tags already, and a note that opens with
        # its tags used to show nothing but "#literature #pothana" here.
        best, best_n = "", -1
        for part in _split_sents(_HASHTAG.sub(" ", text)) or [""]:
            part = re.sub(r"\s{2,}", " ", part).strip()
            if not part:
                continue
            k = sum(1 for st in _ref_words(part) if st in cw)
            if k > best_n:
                best, best_n = part, k
        if len(best) > 240:
            best = best[:240].rsplit(" ", 1)[0] + "…"
        sn = _ref_words(best)
        terms = [sn[st] for st in sn if st in cw][:12]
        refs.append({"n": n, "id": ex["id"], "title": ex.get("title") or "Untitled",
                     "date": ex.get("date"), "tags": ex.get("tags") or [],
                     "relevance": ex.get("score"), "snippet": best, "terms": terms,
                     "support": round(score, 2), "level": level})
    return refs

# ── Write from tags ───────────────────────────────────────────────────────────
# "Draft a note from everything tagged #work, #gcc": the notes are chosen by tag,
# not by search, and handed to the same section-by-section writer as Write. A
# term matches every tag that CONTAINS it ("work" → #work, #work-travel), so a
# family of tags is one term. "any": a note with a tag for at least one term;
# "all": a note with a tag for every term. Newest first; the writer reads the
# newest MAX_WRITE_EXCERPTS and the answer says how many of how many.
MAX_SCOPE_TERMS = 8
DEFAULT_SCOPE_REQUEST = ("Draft one note that brings these notes together: what they cover, "
                         "the decisions made, and what is still open.")

def _scope_terms(raw) -> list:
    """Tags to write from, spelt as they are: "nagaram hc", "adabala.com" and "ప్రయాణం" all used to
    lose characters here and match nothing. (They reach SQL as escaped parameters.)"""
    if isinstance(raw, str):
        raw = re.split(r"[,\s]+", raw)
    out = []
    for t in raw or []:
        t = " ".join(str(t).lower().split()).lstrip("#").strip(" ,;:!?.\"'")[:60]
        if t and t not in out:
            out.append(t)
    return out[:MAX_SCOPE_TERMS]

def _tag_scope(db, terms: list, match: str) -> dict:
    """Notes (newest first) and the tags that matched, for these terms."""
    if not terms:
        return {"ids": [], "tags": []}
    like = ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in terms]
    live = ("COALESCE(n.hidden,0)=0 AND COALESCE(n.archived,0)=0 AND TRIM(COALESCE(n.body,''))<>''")
    per_term = ["EXISTS (SELECT 1 FROM tags t WHERE t.note_id=n.id AND LOWER(t.tag) LIKE ? ESCAPE '\\')" for _ in terms]
    cond = (" AND " if match == "all" else " OR ").join(per_term)
    ids = [r["id"] for r in db.execute(
        f"SELECT n.id FROM notes n WHERE {live} AND ({cond}) ORDER BY n.created_at DESC", like).fetchall()]
    tags = []
    if ids:
        ph = ",".join("?" * len(ids))
        any_term = " OR ".join("LOWER(tag) LIKE ? ESCAPE '\\'" for _ in terms)
        tags = [{"tag": r["tag"], "count": r["c"]} for r in db.execute(
            f"SELECT tag, COUNT(*) c FROM tags WHERE note_id IN ({ph}) AND ({any_term}) "
            f"GROUP BY tag ORDER BY c DESC, tag LIMIT 24", ids + like).fetchall()]
    return {"ids": ids, "tags": tags}

@app.route("/api/tags/scope", methods=["GET"])
def tag_scope():
    """Preview for Write from tags: how many notes, and which tags, the terms pick."""
    terms = _scope_terms(request.args.getlist("t") or request.args.get("q", ""))
    match = "all" if request.args.get("match") == "all" else "any"
    sc = _tag_scope(get_db(), terms, match)
    return jsonify({"terms": terms, "match": match, "notes": len(sc["ids"]),
                    "reads": min(len(sc["ids"]), MAX_WRITE_EXCERPTS), "tags": sc["tags"]})

MAX_FIND_NOTES = 12           # "show my notes on X" lists up to this many
_LEVEL_ORDER = {"strong": 0, "related": 1}
_OPEN_LINE = re.compile(r"^\s*(?:[-*+]\s*)?(?:\[ \]|☐)\s+(.+)$", re.M)

def _note_snippet(text: str, terms: list) -> str:
    """The sentence of the note with most of the asked words (the note's start if none)."""
    best, best_k = "", -1
    for part in _split_sents(_HASHTAG.sub(" ", note_words(text))) or [""]:
        part = re.sub(r"\s{2,}", " ", part).strip()
        if not part:
            continue
        low = part.lower()
        k = sum(1 for t in terms if askq._present(t, low))
        if k > best_k:
            best, best_k = part, k
    return best[:200].rsplit(" ", 1)[0] + "…" if len(best) > 200 else best

def _open_items(db, nid: str, body: str) -> list:
    """What is still open in a note: its tasks, then unticked boxes in its text. A box whose task
    was ticked or dismissed in the task list is not open, whatever the text still shows."""
    norm = lambda t: " ".join((t or "").lower().split()).rstrip(".!?")
    items, closed = [], set()
    for r in db.execute("SELECT text, done, COALESCE(dismissed,0) x FROM action_items WHERE note_id=? ORDER BY created_at", (nid,)):
        if r["done"] or r["x"]:
            closed.add(norm(r["text"]))
        else:
            items.append(r["text"])
    seen = {norm(t) for t in items} | closed
    for t in _OPEN_LINE.findall(note_words(body)):
        if norm(t) and norm(t) not in seen:
            seen.add(norm(t)); items.append(t.strip())
    return items

def _whole_answer(db, pending: bool, since: str, until: str) -> tuple:
    """(answer, ids, judged) for a question with no topic: "what's pending?" is the open tasks,
    "show my latest notes" the newest notes. Both are facts, so no search and no model."""
    rows = db.execute("SELECT id, body FROM notes WHERE COALESCE(hidden,0)=0 AND COALESCE(archived,0)=0 "
                      "AND TRIM(COALESCE(body,''))<>'' AND created_at >= ? AND created_at <= ? "
                      + ("AND (id IN (SELECT note_id FROM action_items WHERE done=0 AND COALESCE(dismissed,0)=0) "
                         "OR body LIKE '%[ ]%' OR body LIKE '%☐%') " if pending else "")
                      + "ORDER BY created_at DESC" + ("" if pending else f" LIMIT {MAX_FIND_NOTES}"), (since, until)).fetchall()
    if not pending:
        n = len(rows)
        return (f"Your {n} newest notes." if n > 1 else "Your newest note.", [r["id"] for r in rows],
                {r["id"]: {"level": None, "terms": [], "snippet": _note_snippet(r["body"], [])} for r in rows})
    judged, total = {}, 0
    for r in rows:
        items = _open_items(db, r["id"], r["body"])
        if items:
            total += len(items)
            judged[r["id"]] = {"level": None, "terms": [], "snippet": "", "open": items[:8], "open_total": len(items)}
    n = len(judged)
    if not n:
        return "Nothing is open in your notes.", [], {}
    answer = f"{total} thing{'s are' if total != 1 else ' is'} still open, in {n} note{'s' if n != 1 else ''}."
    if n > MAX_FIND_NOTES:
        answer = answer[:-1] + f". The {MAX_FIND_NOTES} newest:"
    return answer, list(judged), judged

def _judge(db, qp: dict, ids: list, rinfo: dict, intent: str, standout=None, meaning=None) -> dict:
    """{id: {level, terms, snippet, open?}} for the notes worth showing, best first.

    Level comes from what the note contains (askq.level), not from its rank, so
    "strong" means the same on every question. Weak notes are dropped. For a
    decision, newest first within a level; for pending, each note's open items."""
    groups = qp["groups"]
    if standout:                      # (mean, sd) of the whole notebook's meaning scores
        standout = standout[0] + (2.5 if meaning else 3.0 if qp.get("known") == 0 else 1.5) * standout[1]
    rows = {}
    for nid in ids:
        r = db.execute("SELECT id, body, created_at FROM notes WHERE id=? AND COALESCE(hidden,0)=0", (nid,)).fetchone()
        if not r:
            continue
        tags = [t[0] for t in db.execute("SELECT tag FROM tags WHERE note_id=?", (nid,))]
        title = db.execute("SELECT title FROM enrichments WHERE note_id=? "
                           "ORDER BY enriched_at DESC, rowid DESC LIMIT 1", (nid,)).fetchone()
        tr = " ".join(t[0] or "" for t in db.execute(
            "SELECT transcript FROM attachments WHERE note_id=? AND transcript<>''", (nid,)))
        try:                              # what the agent says it is about counts as evidence too
            ak = db.execute("SELECT text FROM note_aka WHERE note_id=?", (nid,)).fetchone()
        except Exception:
            ak = None
        text = " ".join([(title[0] if title else "") or "", note_words(r["body"]), " ".join(tags), tr, (ak[0] if ak else "") or ""])
        hit, total, terms = askq.coverage(groups, text)
        rows[nid] = {"hit": hit, "total": total, "terms": terms, "body": note_words(r["body"]),
                     "date": r["created_at"] or ""}
    any_kw = any(v["hit"] for v in rows.values())
    sims = [(rinfo.get(i) or {}).get("sim") for i, v in rows.items() if v["hit"]]
    sims = [x for x in sims if isinstance(x, (int, float))]
    kw_best = max(sims) if sims else None
    out = []
    for pos, (nid, v) in enumerate(rows.items()):
        ri = rinfo.get(nid) or {}
        lv = askq.level(v["hit"], v["total"], ri.get("src", "kw"), ri.get("score"), ri.get("sim"), kw_best, any_kw, standout, meaning)
        if lv == "weak":
            continue
        out.append((nid, lv, pos, v))
    if intent == "decide" or qp.get("newest"):
        out.sort(key=lambda x: (_LEVEL_ORDER[x[1]], [-ord(c) for c in x[3]["date"]]))
    else:
        out.sort(key=lambda x: (_LEVEL_ORDER[x[1]], x[2]))
    res = {}
    for nid, lv, _pos, v in out:
        j = {"level": lv, "terms": list(dict.fromkeys(v["terms"]))[:8],
             "snippet": _note_snippet(v["body"], v["terms"])}
        if intent == "pending":
            items = _open_items(db, nid, v["body"])
            if items:
                j["open"], j["open_total"] = items[:8], len(items)
        res[nid] = j
    return res

@app.route("/api/ask", methods=["POST"])
def ask_notes():
    db = get_db()
    data = request.get_json(force=True) or {}
    question = (data.get("question") or "").strip()
    mode = data.get("mode") if data.get("mode") in ("chat", "write") else "notes"
    scope = data.get("scope") if isinstance(data.get("scope"), dict) else None
    terms = _scope_terms(scope.get("tags")) if scope and mode == "write" else []
    if scope and mode == "write" and not terms:
        return jsonify({"error": "pick at least one tag"}), 400
    if terms and not question:
        question = DEFAULT_SCOPE_REQUEST
    if not question:
        return jsonify({"error": "question required"}), 400
    question = question[:(1000 if mode == "write" else 500)]
    history = _clean_ask_history(data.get("history"))
    if mode == "chat":
        # A plain prompt to the model: no retrieval, nothing from the notes is sent.
        rid = _nanoid(12)
        db.execute("""INSERT INTO ask_requests (id, question, context_json, status, history_json, mode)
                      VALUES (?,?,?,'pending',?,'chat')""",
                   (rid, question, "[]", json.dumps(history)))
        db.commit()
        _broadcast("ask_requested", {"request_id": rid})
        return jsonify({"request_id": rid, "status": "pending", "mode": "chat", "retrieved": []})

    # Same retrieval /api/search runs: temporal window, FTS keyword hit set,
    # then semantic re-rank over that residual query.
    then = when.parse(question)
    lo, hi, residual = then.lo, then.hi, then.rest
    if history and lo and when.complete(residual):
        history = []                      # "what did I write two weeks back" asks for nothing from the last answer
    search_text = residual if residual else question
    # A follow-up like "and the one after that?" has almost no searchable
    # content of its own. Borrow the previous question's words so retrieval
    # still lands on the right topic; a self-contained follow-up is left alone.
    if history and len([w for w in all_words(search_text) if w not in _ASK_STOPWORDS and w not in askq.STOP]) <= 3:
        search_text = (history[-1]["question"] + " " + search_text).strip()
    time_filter, time_params = "", []
    if lo and hi:
        time_filter = " AND n.created_at >= ? AND n.created_at <= ?"
        time_params = [lo, hi]
    # Hybrid retrieval over passages: best chunk per note (vector) fused with the
    # FTS keyword order by RRF. With a working embedder, "nothing cleared the
    # gate" is an honest "no confident match" — Ask must not hand the model an
    # unrelated note as if it were the answer.
    kw = _ask_search_text(search_text)
    if mode == "write":
        # "build me a white paper based on my notes about fedora" → search on "fedora".
        topic = [w for w in kw.split() if w.strip(".,!?\"'") not in _WRITE_NOISE]
        kw = " ".join(topic) or kw
        search_text = kw
    # A follow-up to a topicless list has nothing of its own to search for: it is about that list.
    after_list = None
    if mode == "notes" and history:
        before = when.parse(history[-1]["question"])
        prev = askq.parse(db, before.rest or history[-1]["question"])
        if prev["whole"] and all(w in _FOLLOW_GENERIC or w in when.GENERIC or w in _ASK_STOPWORDS
                                 or w in askq.STOP or w in askq.FILLER for w in all_words(residual or question)):
            after_list = (prev["intent"], before)
    # What was meant: misspellings and shorthand repaired from the person's own words,
    # and the kind of answer wanted (askq). Write keeps its own flow, with the repair.
    qp = askq.parse(db, search_text, exact=bool(data.get("exact")))
    intent = qp["intent"] if mode == "notes" else "write"
    if mode == "notes" and (history or data.get("intent") == "ask") and intent == "find":
        intent = "ask"                    # a follow-up, or "Ask about these": answer it
    if qp["groups"]:
        kw = askq.kw_text(qp["groups"])
        search_text = askq.vec_text(search_text, qp["changes"])
    window_total = 0
    scope_info = whole = None
    if terms:
        # Write from tags: the notes are the ones tagged, not the ones a search would rank.
        match = "all" if scope.get("match") == "all" else "any"
        sc = _tag_scope(db, terms, match)
        scope_info = {"terms": terms, "match": match, "total": len(sc["ids"]),
                      "shown": min(len(sc["ids"]), MAX_WRITE_EXCERPTS)}
        ret = {"ids": sc["ids"], "qvec": None, "info": {}}
    elif lo and hi and when.no_topic(residual) and not history:
        # A whole-period question ("summarise my notes from last week"): skip relevance ranking, which has
        # no topic to rank on, and hand the model the period's notes, newest first.
        rows = db.execute("SELECT id FROM notes n WHERE COALESCE(n.hidden,0)=0 AND COALESCE(n.archived,0)=0 "
                          "AND TRIM(COALESCE(n.body,''))<>'' AND n.created_at >= ? AND n.created_at <= ? "
                          "ORDER BY n.created_at DESC", (lo, hi)).fetchall()
        window_total = len(rows)
        ret = {"ids": [r["id"] for r in rows[:MAX_WINDOW_EXCERPTS]], "qvec": None, "info": {}}
    elif mode == "notes" and (qp["whole"] or after_list):
        listed, span = after_list or (intent, then)
        # "What's pending this week?" is about the tasks, whenever they were written; "from last
        # week" is about those notes.
        past = span.lo and not span.current
        whole = _whole_answer(db, listed == "pending", span.lo if past else "", span.hi if past else "9999")
        if past and not whole[1]:
            whole = (whole[0].rstrip(".") + f" {'from ' if span.label in ('today', 'yesterday') else ''}{span.label}.", *whole[1:])
        ret = {"ids": whole[1], "qvec": None, "info": {}}
        if not history and data.get("intent") != "ask":
            intent = "find"                   # the list is the answer
        elif after_list:
            intent = "ask"                    # a question about the list, not for it
    else:
        ret = _retrieve(db, search_text if search_text else None, kw, "ask", time_filter, time_params)
    ranked_ids = ret["ids"]
    rinfo = ret["info"]

    # Notes the previous answer relied on stay in play (≤2, most recent turn
    # first): a follow-up is usually ABOUT them, even if the new question's
    # words wouldn't rank them. They take the first slots; ranked notes fill the rest.
    carried = []
    if history:
        for nid in history[-1]["cited_note_ids"]:
            if nid not in carried and db.execute(
                    "SELECT 1 FROM notes WHERE id=? AND hidden=0", (nid,)).fetchone():
                carried.append(nid)
        carried = carried[:2]
    judged, elsewhere = {}, False
    if window_total:
        intent = "ask"                    # a whole period is summarised, not listed
    if whole:
        judged = whole[2]
    elif mode == "notes" and not window_total:
        # Honest evidence instead of a rank: a note that contains none of the
        # asked things, and isn't closer in meaning than the ones that do, is
        # not a match, and is neither shown nor handed to the model.
        judged = _judge(db, qp, [i for i in ranked_ids if i not in carried][:MAX_FIND_NOTES * 2], rinfo, intent,
                        ret.get("standout"), ret.get("meaning"))
        ranked_ids = list(judged)
        if not judged and not carried and lo and hi and not whole:
            # Nothing on this from then. The person may have the date wrong: look at the whole
            # notebook, and say so (below, and to the model) rather than stop at "nothing".
            ret = _retrieve(db, search_text if search_text else None, kw, "ask", "", [])
            rinfo = ret["info"]
            judged = _judge(db, qp, ret["ids"][:MAX_FIND_NOTES * 2], rinfo, intent, ret.get("standout"), ret.get("meaning"))
            ranked_ids, elsewhere = list(judged), bool(judged)
    top_ids = carried + [i for i in ranked_ids if i not in carried]
    top_ids = top_ids[:(MAX_WRITE_EXCERPTS if mode == "write" else MAX_FIND_NOTES if intent == "find" else
                        MAX_WINDOW_EXCERPTS if window_total or whole else MAX_ASK_EXCERPTS)]
    rid = _nanoid(12)
    extra = {"intent": intent, "searched_for": None if whole else qp["searched_for"], "changes": [] if whole else qp["changes"],
             # The dates the time words were taken to mean, so a wrong guess is plain to see.
             "period": {"label": then.label, "elsewhere": elsewhere} if lo and not (whole and then.current) else None}

    if not top_ids:
        # Nothing plausible in the corpus — answer immediately, no model call,
        # no battery spent on a near-certain miss.
        if terms:
            answer = ("No notes have " + (" and " if scope_info["match"] == "all" else " or ").join(
                f"a tag containing “{t}”" for t in terms) + ".")
        elif mode == "write":
            answer = "I couldn't find notes on that topic to write from."
        elif whole:
            answer = whole[0]
        elif lo and hi and when.no_topic(residual):
            answer = f"You didn't write any notes {then.label}."
        elif lo and hi:
            answer = "Nothing in your notes seems to answer that, from then or any other time."
        elif intent == "find":
            answer = "Nothing in your notes about that."
        else:
            answer = "Nothing in your notes seems to answer that."
        db.execute("""INSERT INTO ask_requests
                      (id, question, context_json, status, answer, cited_note_ids, answered_at, mode)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   (rid, question, "[]", "done", answer, "[]", _now(), mode))
        db.commit()
        return jsonify({"request_id": rid, "status": "done", "scope": scope_info, "notes": [],
                         "answer": answer, "cited_note_ids": [], **extra})

    excerpts = []
    for nid in top_ids:
        row = db.execute("SELECT * FROM notes WHERE id=? AND COALESCE(hidden,0)=0",
                         (nid,)).fetchone()
        if row:
            ex = _ask_excerpt(_note_row(row))
            if mode == "write":
                full = note_words(row["body"]).strip()
                ex["text"] = full[:MAX_WRITE_EXCERPT_CHARS] + ("…" if len(full) > MAX_WRITE_EXCERPT_CHARS else "")
            ri = rinfo.get(nid) or {}
            # The best-matching PASSAGE is the evidence, not the note's summary
            # or its first 700 chars: the answer to a question about a long note
            # is rarely at the top of it. Notes with no chunk row (not indexed
            # yet, keyword-only) keep the old summary/body excerpt.
            if (window_total or whole) and len(ex["text"]) > MAX_WINDOW_CHARS:
                ex["text"] = ex["text"][:MAX_WINDOW_CHARS] + "…"
            if ri.get("chunk_text") and mode != "write":
                ex["text"] = ri["chunk_text"]
                ex["passage"] = True
            if isinstance(ri.get("score"), (int, float)):
                ex["score"] = round(min(1.0, max(0.0, float(ri["score"]))), 3)
            j = judged.get(nid)
            if j:
                ex.update(level=j["level"], terms=j["terms"], snippet=j["snippet"])
                if j.get("open"):
                    ex["open"], ex["open_total"] = j["open"], j["open_total"]
                    ex["text"] = "Still open: " + "; ".join(j["open"]) + "\n" + ex["text"]
            elif nid in carried:
                ex["level"] = "related"
            excerpts.append(ex)

    # A note the person has since overtaken says so, to them and to the model: an old decision
    # in the excerpts must not come back as the answer (changes.py).
    if excerpts and mode != "chat":
        late = changes.overtaken(db, [e["id"] for e in excerpts])
        for e in excerpts:
            c = late.get(e["id"])
            if c:
                e["changed"] = {"id": c["new_id"], "after": c["after"], "at": c["new_at"], "title": c["new_title"]}
                e["text"] = f"(Changed later, on {local_day(c['new_at'])}: {c['after']})\n" + e["text"]

    if intent == "find":
        # "Show my notes on X": the notes are the answer. No model call, no wait.
        n = len(excerpts)
        answer = whole[0] if whole else f"{n} note{'s' if n != 1 else ''} on this{', from other times' if elsewhere else ''}."
        db.execute("""INSERT INTO ask_requests
                      (id, question, context_json, status, answer, cited_note_ids, answered_at, mode)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   (rid, question, json.dumps(excerpts), "done", answer, "[]", _now(), mode))
        db.commit()
        return jsonify({"request_id": rid, "status": "done", "mode": mode, "answer": answer,
                        "cited_note_ids": [], "notes": excerpts, "retrieved": excerpts, **extra})

    model_q = question
    if intent == "decide":
        model_q = (question.rstrip() + "\n(Each note has its date. If they disagree, the note with the latest date is "
                   "the current decision: give it, and say when it was made.)")
    elif intent == "pending":
        model_q = (question.rstrip() + "\n(List what is still open, from the \"Still open\" lines and the notes. "
                   "Say plainly if nothing is open.)")
    if window_total and mode != "write":
        # Say which dates the time words meant, or "two weeks back" reads as missing information.
        model_q = (question.rstrip() + f"\n(Every note above was written {then.label}, the period asked about, so the "
                   "period is already satisfied. Summarise what these notes cover, grouped by theme.)")
    elif elsewhere:
        model_q = model_q.rstrip() + (f"\n(No note on this was written {then.label}. Say that first, then answer from "
                                      "these notes, giving their dates.)")
    elif lo and hi and mode == "notes" and not whole and not carried:
        model_q = model_q.rstrip() + f"\n(The notes above were written {then.label}, the time asked about.)"
    db.execute("""INSERT INTO ask_requests (id, question, context_json, status, history_json, mode)
                  VALUES (?,?,?,'pending',?,?)""",
               (rid, model_q, json.dumps(excerpts), json.dumps(history), mode))
    db.commit()
    _broadcast("ask_requested", {"request_id": rid})
    return jsonify({"request_id": rid, "status": "pending", "mode": mode, "scope": scope_info,
                    "notes": excerpts if mode == "notes" else [], **extra,
                    "window": {"total": window_total, "shown": len(excerpts)} if window_total > len(excerpts) else None,
                    "retrieved": [{k: v for k, v in e.items() if k != "text"} if mode == "write" else e
                                  for e in excerpts]})

@app.route("/api/ask/<rid>", methods=["GET"])
def get_ask(rid):
    """Resilience path: if the client's SSE connection dropped the push (or the
    app was backgrounded when it arrived), it can re-fetch the request by id."""
    db = get_db()
    row = db.execute("SELECT * FROM ask_requests WHERE id=?", (rid,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify({
        "request_id": rid, "question": row["question"], "status": row["status"],
        "mode": row["mode"] if "mode" in row.keys() else "notes",
        "answer": row["answer"], "error": row["error"],
        "cited_note_ids": json.loads(row["cited_note_ids"] or "[]"),
        "retrieved": json.loads(row["context_json"] or "[]"),
        "refs": _ask_refs(row["answer"], json.loads(row["context_json"] or "[]"),
                          json.loads(row["cited_note_ids"] or "[]")),
    })

@app.route("/api/ask/answer", methods=["POST"])
def ask_answer():
    """Daemon write-back after local generation — same shape as /api/webhook:
    persist the result, then broadcast so any open PWA client updates live."""
    db = get_db()
    data = request.get_json(force=True) or {}
    rid = data.get("request_id")
    if not rid:
        return jsonify({"error": "request_id required"}), 400
    if not db.execute("SELECT 1 FROM ask_requests WHERE id=?", (rid,)).fetchone():
        return jsonify({"error": "request not found"}), 404

    status = data.get("status", "done")
    answer = data.get("answer")
    cited  = data.get("cited_note_ids") or []
    error  = data.get("error")
    db.execute("""UPDATE ask_requests
                  SET status=?, answer=?, cited_note_ids=?, error=?, answered_at=?
                  WHERE id=?""",
               (status, answer, json.dumps(cited), error, _now(), rid))
    db.commit()
    _ctx = json.loads(db.execute("SELECT context_json FROM ask_requests WHERE id=?",
                                 (rid,)).fetchone()["context_json"] or "[]")
    _broadcast("ask_answered", {
        "request_id": rid, "status": status, "answer": answer,
        "cited_note_ids": cited, "error": error,
        "refs": _ask_refs(answer, _ctx, cited),
    })
    return jsonify({"ok": True, "request_id": rid})
