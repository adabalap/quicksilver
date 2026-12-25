"""When a question means: "two weeks back", "last Monday", "in November", "నిన్న".

The time words become a created_at window and the rest of the question is what is searched for. A
vector has no idea of "last week", and searching for the words "two weeks back" finds notes that
happen to say "back" (25 Dec: exactly that, asked twice, answered with nothing).

Rules, not a model, so the dates are always right, and the window comes with a label ("from 7 to
13 Dec") for the person and the model to see. All days are the person's own; the result is in UTC,
like created_at. "Ago" means the calendar day, week (from Monday), month or year it fell in; "last
two weeks" and "past week" run up to now. A date that could be what a note is ABOUT ("the trip in
November", "train on 10 December") is a window only when the question is about writing.
"""
import re
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple, Optional

from .askq import FILLER, STOP
from .words import _MARKS, WORD_APOS_RE

B, E = f"(?<![\\w{_MARKS}])", f"(?![\\w{_MARKS}])"          # \b breaks Telugu words at vowel signs


class When(NamedTuple):
    lo: Optional[str]
    hi: Optional[str]
    rest: str                 # the question without its time words
    label: str = ""           # "on Fri 11 Dec", "from 7 to 13 Dec", "since 18 Dec"
    current: bool = False     # "today", "this week", "recently": now, rather than a stretch of the past


_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_TE_NUM = {"ఒక": 1, "ఒక్క": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "అయిదు": 5, "ఆరు": 6, "ఏడు": 7,
           "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10}
_FEW = 0                                                       # "a few", "several", "కొన్ని"
_NUM = r"(\d{1,3}|(?:a\s+|the\s+)?couple(?:\s+of)?|(?:a\s+|the\s+)?few|several|some|an?|" + "|".join(list(_ONES)[1:]) + ")"
_UNIT = r"(minute|min|hour|hr|day|week|fortnight|month|year|yr)s?"
_TE_N = r"(\d{1,3}|కొన్ని|కొద్ది|" + "|".join(sorted(_TE_NUM, key=len, reverse=True)) + ")"
_TE_UNITS = (("గంట", "hour"), ("రోజు", "day"), ("వార", "week"), ("నెల", "month"), ("సంవత్సర", "year"), ("ఏడాది", "year"), ("ఏళ్", "year"))
_TE_UNIT = r"(గంట(?:ల|లు)?|రోజు(?:ల|లు)?|వార(?:ం|ాల|ాలు)|నెల(?:ల|లు)?|సంవత్సర(?:ం|ాల|ాలు)|ఏడాది|ఏళ్[లళ](?:ు)?)"
_TE_LAST = "(?:గత|పోయిన|కిందటి|క్రితం)"
_TE_END = r"(?:లోని|లో|నుంచి|నుండి)?"

_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_TE_DAYS = "సోమవారం మంగళవారం బుధవారం గురువారం శుక్రవారం శనివారం ఆదివారం".split()
_WEEKDAY = r"(mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_YEAR = r"((?:19|20)\d\d)"
_TH = r"(\d{1,2})(?:st|nd|rd|th)?"
_LEAD = r"(?:(from|in|during|over|within|on|since|around|about|for|of|at)\s+)?(?:the\s+)?"

# The question is about when something was written, not about a date in it.
_WRITING = re.compile(B + r"(?:write|wrote|written|writing|notes?|noted|jot(?:ted)?|captured?|saved?|add(?:ed)?|record(?:ed)?|log(?:ged)?)" + E
                      + r"|రాశా|రాసా|రాసి|రాసు|నోట్")


def parse(q: str, now: Optional[datetime] = None) -> When:
    local = (now or datetime.now()).astimezone()
    today = local.date()
    ql = (q or "").lower()
    writing = bool(_WRITING.search(ql))

    def at(d: date) -> datetime:
        return datetime(d.year, d.month, d.day).astimezone()
    def monday(weeks: int) -> date:
        return today - timedelta(days=today.weekday() + 7 * weeks)
    def month(n: int) -> date:                                   # the 1st, n months ago
        y, m = divmod(today.year * 12 + today.month - 1 - n, 12)
        return date(y, m + 1, 1)
    def next_month(d: date) -> date:
        return date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    def days(d: date, n: int = 1):
        return at(d), at(d + timedelta(days=n))
    def mk(y, m, d):
        try: return date(int(y), int(m), int(d))
        except (ValueError, TypeError): return None

    def number(s):
        s = " ".join((s or "a").split())
        if s.isdigit(): return int(s)
        if "couple" in s: return 2
        if s in _TE_NUM: return _TE_NUM[s]
        if "few" in s or s in ("several", "some", "కొన్ని", "కొద్ది"): return _FEW
        return _ONES.get(s, 1)                                   # "a", "an"
    def unit(s):
        for te, en in _TE_UNITS:
            if s.startswith(te): return en
        return {"min": "minute", "hr": "hour", "yr": "year"}.get(s, s)

    def ago(n, u):
        if u == "fortnight": n, u = (n or 2) * 2, "week"
        far, near = (n, n) if n else (6, 2)                      # "a few weeks back": two to six
        if u in ("minute", "hour"):
            step = timedelta(**{u + "s": 1})
            slack = step * (10 if u == "minute" else 1)
            return local - step * far - slack, min(local, local - step * near + slack)
        if u == "day":
            return at(today - timedelta(days=far)), at(today - timedelta(days=near - 1))
        if u == "week":
            return at(monday(far)), at(monday(near - 1))
        if u == "month":
            return at(month(far)), at(month(near - 1))
        return at(date(today.year - far, 1, 1)), at(date(today.year - near + 1, 1, 1))
    def last(n, u):
        if u == "fortnight": n, u = (n or 2) * 2, "week"
        n = n or {"minute": 30, "hour": 6, "day": 7, "week": 4, "month": 4, "year": 3}[u]
        if u == "month":
            first = month(n)
            return at(min(first + timedelta(days=today.day - 1), next_month(first) - timedelta(days=1))), local
        return local - timedelta(**{"minute": {"minutes": n}, "hour": {"hours": n}, "day": {"days": n},
                                    "week": {"weeks": n}, "year": {"days": 365 * n}}[u]), local

    def weekday(i, this=False):
        back = (today.weekday() - i) % 7
        return days(today - timedelta(days=back if (back or this) else 7))
    def in_month(m, y=None):
        first = date(int(y or today.year), m, 1)
        if not y and first > today: first = date(today.year - 1, m, 1)
        return at(first), at(next_month(first))
    def on(d, m, y=None):
        dd = mk(y or today.year, m, d)
        if dd and not y and dd > today: dd = mk(today.year - 1, m, d)
        return days(dd) if dd else None
    mon = lambda s: next(i for i, m in enumerate(_MONTHS, 1) if m.startswith(s[:3]))
    wd = lambda s: next(i for i, d in enumerate(_DAYS) if d.startswith(s[:3]))

    te = lambda core: B + core + _TE_END + E
    this_time = at(today - timedelta(days=365 + 15)), at(today - timedelta(days=365 - 16))
    w = writing or None                                          # rules that need a question about writing
    # (pattern, window, allowed). The first that fits is used, so the longer phrases come first.
    rules = [
        (r"(?:last\s+year\s+(?:around\s+)?this\s+time|this\s+time\s+last\s+year)", lambda m: this_time, 1),     # last year this time
        (r"(?:between|from)\s+" + _TH + r"(?:\s+" + _MONTH + r")?\s*(?:to|and|till|until|-|–)\s*" + _TH + r"\s+" + _MONTH + r"(?:,?\s+" + _YEAR + ")?",
         lambda m: (lambda a, b: a and b and a[0] < b[1] and (a[0], b[1]))(on(m[1], mon(m[2] or m[4]), m[5]), on(m[3], mon(m[4]), m[5])), w),
        (r"(?:the\s+)?day\s+before\s+yesterday", lambda m: days(today - timedelta(days=2)), 1),
        (r"last\s+night", lambda m: (at(today) - timedelta(hours=6), at(today) + timedelta(hours=5)), 1),
        (r"yesterday(?:\s+(?:morning|afternoon|evening|night))?", lambda m: days(today - timedelta(days=1)), 1),
        (r"this\s+morning", lambda m: (at(today), at(today) + timedelta(hours=12)), 1),
        (r"(?:this\s+(?:afternoon|evening)|today)", lambda m: days(today), 1),
        (r"(?:last|past|previous)\s+" + _NUM + r"\s*" + _UNIT, lambda m: last(number(m[1]), unit(m[2])), 1),
        (_NUM + r"\s*" + _UNIT + r"\s+(?:ago|back|before(?=\s*(?:[?.!,]|$)))", lambda m: ago(number(m[1]), unit(m[2])), 1),
        (r"(?:last|previous)\s+week", lambda m: ago(1, "week"), 1),
        (r"(?:last|previous)\s+month", lambda m: ago(1, "month"), 1),
        (r"(?:last|past|previous)\s+year", lambda m: ago(1, "year"), 1),
        (r"past\s+(week|month)", lambda m: (local - timedelta(days=7 if m[1] == "week" else 30), local), 1),
        (r"this\s+week", lambda m: (at(monday(0)), local), 1),
        (r"this\s+month", lambda m: (at(month(0)), local), 1),
        (r"this\s+year", lambda m: (at(date(today.year, 1, 1)), local), 1),
        (r"(?:recently|lately)", lambda m: (local - timedelta(days=14), local), 1),
        (r"(?:last|past|previous)\s+weekend", lambda m: days(monday(0) - timedelta(days=2), 2), 1),
        (r"this\s+weekend", lambda m: days(monday(0) + timedelta(days=5), 2) if today.weekday() >= 5 else None, 1),
        (r"(?:last|past|previous)\s+" + _WEEKDAY, lambda m: weekday(wd(m[1])), 1),
        (r"this\s+" + _WEEKDAY, lambda m: weekday(wd(m[1]), True), w),
        (r"(?:last|past|previous)\s+" + _MONTH, lambda m: in_month(mon(m[1]), today.year - (mon(m[1]) >= today.month)), 1),
        (_YEAR + r"-(\d\d?)-(\d\d?)", lambda m: on(m[3], m[2], m[1]), w),
        (r"(\d\d?)[/.](\d\d?)[/.]" + _YEAR, lambda m: on(m[1], m[2], m[3]), w),                                 # day first, as in India
        (_TH + r"(?:\s+of)?\s+" + _MONTH + r"(?:,?\s+" + _YEAR + ")?", lambda m: on(m[1], mon(m[2]), m[3]), w),
        (_MONTH + r"\s+" + _TH + r"(?:,?\s+" + _YEAR + ")?(?!\\d)", lambda m: on(m[2], mon(m[1]), m[3]), w),
        (_MONTH + r"\s+" + _YEAR, lambda m: in_month(mon(m[1]), m[2]), w),
        # నిన్న, మొన్న, ఈ రోజు, గత వారం, రెండు వారాల క్రితం
        (te("మొన్న(?:టి)?"), lambda m: days(today - timedelta(days=2)), 1),
        (te("నిన్న(?:టి)?"), lambda m: days(today - timedelta(days=1)), 1),
        (te(r"(?:ఈ\s*రోజు|ఇవాళ|ఇవ్వాళ|ఈవేళ|నేడు)"), lambda m: days(today), 1),
        (te(_TE_LAST + r"\s+" + _TE_N + r"\s+" + _TE_UNIT), lambda m: last(number(m[1]), unit(m[2])), 1),
        (te(r"(?:" + _TE_N + r"\s+)?" + _TE_UNIT + r"\s+(?:క్రితం|కిందట|కింద|ముందు)"), lambda m: ago(number(m[1]), unit(m[2])), 1),
        (te(_TE_LAST + r"\s+" + _TE_UNIT), lambda m: ago(1, unit(m[1])), 1),
        (te(r"ఈ\s+" + _TE_UNIT), lambda m: {"week": (at(monday(0)), local), "month": (at(month(0)), local),
                                            "year": (at(date(today.year, 1, 1)), local)}.get(unit(m[1])), 1),
        (te(_TE_LAST + r"\s+(" + "|".join(_TE_DAYS) + ")"), lambda m: weekday(_TE_DAYS.index(m[1])), 1),
    ]
    # Only after a word that makes them a time: "on Monday", "in November", "since 2025". Not "may" or "march".
    after = [
        (r"(?:on|since|from)\s+" + _WEEKDAY, lambda m: weekday(wd(m[1])), w),
        (r"(?:in|during|from|since|of)\s+" + _MONTH + r"(?!\s+(?:19|20)\d\d)", lambda m: in_month(mon(m[1])), w),
        (r"(?:in|during|from|since|of)\s+(?:the\s+year\s+)?" + _YEAR, lambda m: (at(date(int(m[1]), 1, 1)), at(date(int(m[1]) + 1, 1, 1))) if int(m[1]) <= today.year else None, w),
    ]
    for lead, (pat, fn, allowed) in [(_LEAD, r) for r in rules] + [("", r) for r in after]:
        m = re.search(B + lead + "(?P<t>" + _ungrouped(pat) + ")(?:['’]s)?" + E, ql) if allowed else None
        win = fn(re.search(pat, m["t"])) if m else None
        if not win:
            continue
        lo, hi = win
        if re.match(r"since" + E, m[0]) or re.search(r"(?:నుంచి|నుండి)$", m["t"]) \
                or re.match(r"\s*(?:నుంచి|నుండి|onwards?)" + E, ql[m.end():]):
            hi = local
        if lo >= local:
            continue                                             # still to come: not when a note was written
        hi = min(hi, local) if hi > local else hi
        rest = re.sub(r"\s+", " ", ql[:m.start()] + " " + re.sub(r"^\s*(?:నుంచి|నుండి|onwards?)" + E, " ", ql[m.end():])).strip()
        rest = re.sub(r"\s*\b(?:from|in|during|about|the|on|since)\b\s*([?.!]*)$", r"\1", rest).strip()
        rest = re.sub(r"^(?:from|in|during|about|the|on|since)\b\s*", "", rest).strip()
        utc = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        return When(utc(lo), utc(hi), rest, label(lo, hi, local),
                    hi >= local and bool(re.match(r"(?:this|today|recently|lately|ఈ|ఇవాళ|ఇవ్వాళ|నేడు)", m["t"])))
    return When(None, None, q)


def _ungrouped(pat: str) -> str:
    """A rule with plain groups, to find it by; its own groups are read from what was found."""
    return re.sub(r"(?<!\\)\((?!\?)", "(?:", pat)


# Words that ask for "everything" rather than name a topic. "Summarise my notes from last week" is a request
# for the window itself: there is nothing to match against, so the window's notes ARE the answer.
GENERIC = frozenset("""summarise summarize summary summaries recap overview review digest highlights
    highlight show list tell give me all everything anything notes note wrote written write writing captured
    capture saved save made make did done happened happening up down about from during any there been own
    thing things stuff more please can could would you whats what's find get see look read remind
    brief briefly short quick add added jot jotted record recorded log logged""".split()) | {
    w for w in STOP | FILLER if not w.isascii()}
# Of those, the ones that make a question complete by itself: "what did I write last month" after a
# question about fedora is a new question, "and last month?" is still about fedora.
_COMPLETE = frozenset("""summarise summarize summary summaries recap overview digest highlights notes note wrote written
    write writing captured saved everything jotted recorded నోట్స్ నోట్ నోట్లు రాసిన రాసినవి రాశాను""".split())
SMALL = frozenset("""a an the is are was were be been being of in on
    at to for with and or but if what when where who how why do does did
    my your his her its our their this that these those i you he she it we
    they""".split())


def no_topic(rest: str) -> bool:
    """Nothing is left of the question once its time words and filler are gone."""
    return all(w in SMALL or w in GENERIC for w in WORD_APOS_RE.findall((rest or "").lower()))


def complete(rest: str) -> bool:
    """A question about the period that needs nothing from the one before it."""
    return no_topic(rest) and any(w in _COMPLETE for w in WORD_APOS_RE.findall((rest or "").lower()))


def label(lo: datetime, hi: datetime, now: datetime) -> str:
    """The window in words: "on Fri 11 Dec", "from 7 to 13 Dec", "in November", "in 2025", "since 18 Dec"."""
    a, end = lo.date(), (hi - timedelta(seconds=1)).date()
    mon3 = lambda d: _MONTHS[d.month - 1][:3].title()
    yr = lambda d: f" {d.year}" if d.year != now.year else ""
    day = lambda d: f"{d.day} {mon3(d)}{yr(d)}"
    clock = lambda t: t.strftime("%I:%M %p").lstrip("0").lower()
    midnight = lambda t: (t.hour, t.minute) == (0, 0)
    if hi >= now and (now - lo) < timedelta(hours=20) and not midnight(lo):
        return f"since {clock(lo)}" + ("" if a == now.date() else " yesterday")
    if a == end:
        return ("today" if a == now.date() else "yesterday" if a == now.date() - timedelta(days=1) else f"on {_DAYS[a.weekday()][:3].title()} {day(a)}")
    if (a.month, a.day) == (1, 1) and midnight(hi) and (hi.month, hi.day) == (1, 1):
        return f"in {a.year}" if hi.year == a.year + 1 else f"from {a.year} to {hi.year - 1}"
    if a.day == 1 and midnight(hi) and hi.day == 1 and (hi.year * 12 + hi.month) - (a.year * 12 + a.month) == 1:
        return f"in {_MONTHS[a.month - 1].title()}{yr(a)}"
    if hi >= now:
        return f"since {day(a)}"
    if (a.year, a.month) == (end.year, end.month):
        return f"from {a.day} to {day(end)}"
    return f"from {a.day} {mon3(a)}{yr(a) if a.year != end.year else ''} to {day(end)}"
