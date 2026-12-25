"""Understanding an Ask question before searching: what the person typed, what
they meant, and what kind of answer they want.

23 Dec: "How to catagory for wp" (WordPress category notes) found one note:
"catagory" matched nothing, "wp" matched nothing, and Ask answered a how-to
instead of showing the notes. Three parts, all deterministic, no model call:

* repair: a misspelt word is corrected against the person's OWN vocabulary
  (the words in their notes, tags, and what the agent says the notes are
  about), and shorthand is expanded to the full form their own notes use
  ("wp" → "wordpress"), learned by the agent from those notes. Words they really
  wrote are never changed; a correction is added to the search, shown as
  "Also searched for", and can be turned off for that question.
* groups: the question's content words, each with its alternatives, so a
  note's evidence can be counted (how many of the asked things it contains).
* intent: find (show me the notes), pending (what is still open), decide (the
  latest decision: newest note wins), or ask (answer it).
"""
import json
import re
import threading
import time
from bisect import bisect_left

from . import fts
from .marks import words as note_words
from .words import WORD_APOS_RE, te_base

STOP = frozenset("""a an the is are was were be been being of in on at to for with and or
    but if what when where who how why do does did my your his her its our their this that
    these those i you he she it we they me us them can could should would will shall may
    might must there here than then so as by from into about up down out over any some all
    no not
    నా నేను నాకు మీ ఈ ఆ అది ఇది అవి ఇవి ఒక మరియు కానీ అయితే కూడా ఉంది ఉన్నాయి ఉన్న ఉందా ఉన్నాయా
    ఏమి ఏం ఏమిటి ఏది ఏవి ఎప్పుడు ఎక్కడ ఎలా ఎందుకు ఎవరు ఎంత ఎన్ని""".split())

# Words that name the request rather than its topic ("show my notes on X").
FILLER = frozenset("""note notes wrote written write saved save captured anything everything
    something stuff thing things please tell show find list open get give see look
    search pull read know need want info information details related regarding
    which way ways use using used
    నోట్స్ నోట్ నోట్లు రాసిన రాసినవి రాశాను రాసుకున్న చూపించు చూపించండి చూపు చూపండి వెతుకు వెతకండి
    చెప్పు చెప్పండి గురించి సంబంధించిన అన్ని అన్నీ కావాలి""".split())

# Shorthand is learned, not listed: the agent records the shorthand each note uses
# with its full form (note_aka.expansions, hg_agent about.py), so "wp" means
# WordPress to someone who writes about WordPress, and nothing to anyone else.

PENDING_WORDS = frozenset("""pending outstanding todo todos unfinished remaining
    undone overdue incomplete
    పెండింగ్ మిగిలిన మిగిలినవి మిగిలింది మిగిలాయి బాకీ చేయాల్సిన చేయాల్సినవి చెయ్యాల్సిన చెయ్యాల్సినవి""".split())
# "open", "left" and "to do" mean unfinished only in some places: not in "open my fedora note",
# "left shoulder exercises" or "how to do a dnf upgrade".
_OPEN_TASKS = re.compile(
    r"\b(?:still|is|are|was|were|what'?s|anything|remains?)\s+(?:still\s+)?open\b(?!\s+source)"
    r"|\bopen\s+(?:my\s+)?(?:tasks?|items?|to-?dos?|questions?|issues?|points?|actions?|threads?|loops?|ends)\b"
    r"|\bleft\s+(?:to\b|undone\b|over\b)|\b(?:is|are|what'?s|anything|something|nothing|much|still|things?|tasks?|items?|work)\s+left\b"
    r"|\bto-do\b|(?<!how )\bto\s+do\b(?!\s+(?:a|an|the|it|that|in|with|this(?!\s+(?:week|month|year|weekend|morning|evening)))\b)", re.I)
_OPEN_PARTS = frozenset("open left still yet todo todos do task tasks item items thing things action actions work".split())
DECIDE_WORDS = frozenset("""decide decided decision decisions chose chosen choose settled
    agreed conclusion concluded
    నిర్ణయం నిర్ణయాలు నిర్ణయించాను నిర్ణయించుకున్నాను నిర్ణయించిన నిర్ణయించుకున్న చివరికి""".split())
# "What is my current plan for fedora?" wants the newest word on it; "latest notes on fedora" wants
# notes, newest first; "final exam" and "current affairs" want neither.
_NOW_WORDS = frozenset("latest newest recent current currently final finally".split())
_NEWEST = re.compile(r"\b(?:latest|newest|recent|most\s+recent|last\s+few)\s+(?:\w+\s+)?notes?\b", re.I)
_QWORD = re.compile(r"^\s*(how|why|what|when|which|who|whom|whose|where|is|are|was|were|do|does|did|"
                    r"can|could|should|would|will|shall|explain|summari[sz]e|compare|tell)\b", re.I)
_FIND = re.compile(r"^\s*(show|find|list|open|pull\s+up|search(\s+for)?|look\s+up|look\s+for)\b(\s+me)?(\s+all)?(\s+(of\s+)?my)?\b"
                   r"|\b(my\s+)?notes?\s+(on|about|for|regarding|related\s+to|with)\b"
                   r"|\b(any|all)\s+notes?\b"
                   r"|చూపించు|చూపించండి|చూపు\s*$|చూపండి|వెతుకు|వెతకండి|(గురించి|మీద)\s+(రాసిన\s+)?నోట్", re.I)
# A question word anywhere: Telugu puts the verb last, so "how/when" is rarely the first word.
_TE_Q = re.compile(r"(?:^|\s)(ఎప్పుడు|ఎక్కడ|ఎలా|ఎందుకు|ఎవరు|ఏమి|ఏం|ఏమిటి|ఏది|ఎంత|ఎన్ని)(?=\s|$|\?)|(ఉందా|ఉన్నాయా|కదా)\s*\??\s*$")

def _words(text):
    return WORD_APOS_RE.findall((text or "").lower())

def _plain(w):
    return w.isascii() and w.isalpha()

# ── the person's vocabulary ─────────────────────────────────────────────────
_vlock = threading.Lock()
_vcache = {"key": None, "at": 0.0, "words": [], "freq": {}, "short": {}}

def _vocab_rows(db):
    """(word, doc count) for every word in the person's notes and tags."""
    freq = {}
    if fts.HAS_FTS5:
        try:
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts_vocab USING fts5vocab(notes_fts, 'row')")
            for r in db.execute("SELECT term, doc FROM notes_fts_vocab"):
                freq[r[0]] = int(r[1])
        except Exception:
            freq = {}
    if not freq:
        for r in db.execute("SELECT body FROM notes WHERE COALESCE(hidden,0)=0 ORDER BY updated_at DESC LIMIT 5000"):
            for w in set(_words(note_words(r[0]))):
                freq[w] = freq.get(w, 0) + 1
    for r in db.execute("SELECT LOWER(tag), COUNT(*) FROM tags GROUP BY LOWER(tag)"):
        for w in _words(r[0]):
            freq[w] = freq.get(w, 0) + int(r[1])
    try:                                   # what the agent says the notes are about
        for r in db.execute("SELECT text FROM note_aka WHERE text<>''"):
            for w in set(_words(r[0])):
                freq[w] = freq.get(w, 0) + 1
    except Exception:
        pass
    return freq

def _learned_shorthand(db):
    """{short: full form} from the shorthand the agent found in the person's notes.
    When notes disagree, the full form most notes use wins; it is kept to one word
    or a phrase's first word as the search alternative ("wordpress")."""
    votes = {}
    try:
        rows = db.execute("SELECT expansions FROM note_aka WHERE expansions NOT IN ('', '{}')").fetchall()
    except Exception:
        return {}
    for r in rows:
        try:
            e = json.loads(r[0])
        except Exception:
            continue
        if not isinstance(e, dict):
            continue
        for k, v in e.items():
            if isinstance(k, str) and isinstance(v, str):
                k, v = k.lower().strip(), " ".join(_words(v))
                if k and v and k != v:
                    votes.setdefault(k, {}); votes[k][v] = votes[k].get(v, 0) + 1
    return {k: max(vs, key=lambda x: (vs[x], -len(x))) for k, vs in votes.items()}

def vocab(db):
    """Sorted word list and doc-frequency map, cached until the notes change."""
    try:
        k = tuple(db.execute("SELECT COUNT(*), MAX(updated_at) FROM notes").fetchone())
        k = k + tuple(db.execute("SELECT COUNT(*) FROM tags").fetchone())
        try:
            k = k + tuple(db.execute("SELECT COUNT(*), MAX(made_at) FROM note_aka").fetchone())
        except Exception:
            pass
    except Exception:
        k = None
    with _vlock:
        if k is not None and _vcache["key"] == k and time.time() - _vcache["at"] < 600:
            return _vcache["words"], _vcache["freq"]
    freq = _vocab_rows(db)
    words = sorted(freq)
    short = _learned_shorthand(db)
    with _vlock:
        _vcache.update(key=k, at=time.time(), words=words, freq=freq, short=short)
    return words, freq

def shorthand(db):
    """The person's learned shorthand (call after vocab(), which fills the cache)."""
    with _vlock:
        return dict(_vcache["short"])

def _has_prefix(words, p):
    i = bisect_left(words, p)
    return i < len(words) and words[i].startswith(p)

def _known(words, freq, w):
    """True when the notes contain this word, or a word it starts (search matches prefixes)."""
    return w in freq or _has_prefix(words, w)

def _osa(a, b, cap):
    """Edit distance with adjacent swaps (optimal string alignment), stopping past `cap`."""
    la, lb = len(a), len(b)
    if abs(la - lb) > cap:
        return cap + 1
    prev2, prev = None, list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        lo = cur[0]
        for j in range(1, lb + 1):
            c = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + c)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            lo = min(lo, v)
        if lo > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[lb]

_SUFFIXES = (("ies", "y"), ("ses", "s"), ("es", ""), ("s", ""), ("ing", ""), ("ing", "e"), ("ed", ""), ("ed", "e"))

def _correct(words, freq, w):
    """The person's own word this one most likely meant, or None."""
    for suf, rep in _SUFFIXES:                      # "categories" when the notes say "category"
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            base = w[: len(w) - len(suf)] + rep
            if base in freq:
                return base
    cap = 1 if len(w) <= 5 else 2
    best, best_key = None, None
    lo = bisect_left(words, w[0])
    for i in range(lo, len(words)):
        c = words[i]
        if not c.startswith(w[0]):
            break
        if not _plain(c) or abs(len(c) - len(w)) > cap or len(c) < 3:
            continue
        d = _osa(w, c, cap)
        if d > cap:
            continue
        key = (d, -freq.get(c, 0), abs(len(c) - len(w)))
        if best_key is None or key < best_key:
            best, best_key = c, key
    return best

def parse(db, question, exact=False):
    """{groups: [[word, alternatives…], …], changes: [{from, to, kind}], intent, whole, newest, searched_for}.

    groups hold only content words (stopwords and request words removed); a
    group is satisfied by any of its words. `exact` turns repair off."""
    q = question or ""
    raw = _words(q)
    content = [w for w in raw if w not in STOP and w not in FILLER]
    asks = bool(_QWORD.search(q) or _TE_Q.search(q) or "?" in q)
    newest = bool(_NEWEST.search(q))
    intent = "ask"
    if any(w in PENDING_WORDS for w in content) or _OPEN_TASKS.search(q):
        intent = "pending"
        content = [w for w in content if w not in PENDING_WORDS and w not in _OPEN_PARTS and w not in ("what's", "whats")]
    elif any(w in DECIDE_WORDS for w in content) or (asks and not newest and any(w in _NOW_WORDS for w in content)):
        intent = "decide"
        content = [w for w in content if w not in DECIDE_WORDS and w not in _NOW_WORDS] or content
    elif _FIND.search(q) and not re.match(r"^\s*(how|why)\b", q, re.I):
        intent = "find"
    elif not asks and 0 < len(content) <= 4:
        intent = "find"               # a few bare words ("fedora proot") is a search
    if newest and intent == "find":
        content = [w for w in content if w not in _NOW_WORDS]
    # No topic at all: "what's pending?", "show my latest notes". There is nothing to search for;
    # the open tasks, or the newest notes, are the answer.
    whole = not content and intent in ("pending", "find")
    if not content:
        content = [w for w in raw if w not in STOP] or raw

    words, freq = vocab(db) if not exact else ([], {})
    short = shorthand(db) if freq else {}
    groups, changes, seen = [], [], set()
    for w in content:
        if w in seen:
            continue
        seen.add(w)
        g = [w]
        base = te_base(w)                 # "కారులో" also finds notes that say "కారు"
        if base and not exact and _known(words, freq, base):
            g.append(base)
        if not exact and freq:
            long = short.get(w)
            if long and long != w:
                for x in long.split():
                    if x not in g and x not in STOP:
                        g.append(x)
                changes.append({"from": w, "to": long, "kind": "short"})
            elif _plain(w) and len(w) >= 4 and not _known(words, freq, w):
                c = _correct(words, freq, w)
                if c and c != w:
                    g.append(c); changes.append({"from": w, "to": c, "kind": "typo"})
        groups.append(g)
    # How many asked things the notebook has words for at all. None: the question is about
    # something never written down, and only a meaning match far above the rest may stand.
    known = sum(1 for g in groups if any(_known(words, freq, a) for a in g)) if freq else None
    return {"groups": groups, "changes": changes if not whole else [], "intent": intent, "known": known,
            "whole": whole, "newest": newest,
            "searched_for": (", ".join(c["to"] for c in changes) or None) if not whole else None}

def kw_text(groups):
    """The keyword query: every word and alternative (the search ORs them)."""
    return " ".join(x for g in groups for x in g)

def vec_text(question, changes):
    """The question with corrections applied, for the meaning (vector) search."""
    out = question or ""
    for c in changes:
        pat = re.compile(r"(?<![^\W_])" + re.escape(c["from"]) + r"(?![^\W_])", re.I)
        out = pat.sub(c["to"] if c["kind"] == "typo" else f'{c["from"]} {c["to"]}', out)
    return out

# ── evidence: how much of the question a note contains ──────────────────────
def _stem(w):
    if not w.isascii():
        return w[: max(2, len(w) - 2)] if len(w) > 3 else w
    return w[: max(4, len(w) - 2)] if len(w) >= 6 else w

def _present(alt, text):
    """Is this word in the text? Long words by their stem ("categor" finds "categories");
    short ones whole, plural allowed, so "car" doesn't find "carry"."""
    s = _stem(alt)
    if not s.isascii():
        return s in text
    if len(alt) <= 4:
        return re.search(r"(?<![a-z0-9])" + re.escape(alt) + r"(?:s|es)?(?![a-z0-9])", text) is not None
    return re.search(r"(?<![a-z0-9])" + re.escape(s), text) is not None

def coverage(groups, text):
    """(matched groups, total groups, matched words) for a note's lowercased text."""
    text = (text or "").lower()
    hit, terms = 0, []
    for g in groups:
        got = [a for a in g if _present(a, text)]
        if got:
            hit += 1
            terms += got
    return hit, len(groups), terms

def level(hit, total, src, rel, sim, kw_best_sim, any_kw, standout=None, meaning=None):
    """strong | related | weak, from absolute evidence (not a rank).

    Words: most of the asked things in the note is strong, some is related.
    Meaning alone (no asked word in the note): related only when the note is
    at least as close in meaning as the notes that do contain the words, or,
    when no note contains them (a question in other words), when it stands out
    from the whole notebook's scores (`standout`: mean + 1.5 sd; a flat profile
    means nothing is really close). Everything else is weak: not shown.

    `meaning` (clear, faint): a model whose scores mean the same on every
    question (the multilingual one) can say so by itself. A clear score is
    evidence even beside notes that share a word, if it is not far below
    theirs; a faint one only when it beats them, or stands out."""
    if total and hit:
        share = hit / total
        if share >= 0.6 or (total == 2 and hit == 1 and src == "both"):
            return "strong"
        return "related"
    if src in ("vec", "both") and isinstance(sim, (int, float)):
        if meaning:
            clear, faint = meaning
            bar = kw_best_sim if any_kw else standout
            return "related" if sim >= max(clear, 0.75 * (kw_best_sim or 0)) or (bar is not None and sim >= max(faint, bar)) else "weak"
        if any_kw:
            return "related" if (kw_best_sim is not None and sim >= kw_best_sim) else "weak"
        if standout is not None and sim < standout:
            return "weak"
        return "related" if (rel or 0) >= 0.5 else "weak"
    return "weak"
