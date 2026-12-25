"""What a note's text carries besides its words: highlighter, ink colour, drawings. -- one definition, shipped twice.

hg_ui (server/marks.py) and hg_agent (memos_daemon/marks.py) each carry this file because they
deploy as separate folders; marks_test checks that the two are identical, and that the app's
own copy (static/js/05-marks.js) reads and writes the same text.

Colour is stored as INVISIBLE characters that never occur in real text:

    U+2063  code  the words  U+2063 U+2063

One code character is a highlighter (y g p b, as since 1.0), two an ink colour, three both. All
of them lie in U+2060..U+2064, so everything that ever stripped highlights strips colours too.
Pieces never nest, never cross a line, and never cover markup ("- ", "**", code, a drawing), so
a coloured list item is still a list item.

A drawing is one of the note's sketches, placed between two lines by a line of its own:

    ![drawing](att:Ab12Cd34Ef)

Handled as one byte of paint for every character: 0 is plain, else highlighter * 8 + ink.
"""
import difflib
import re

PAPER = "ygpb"                                   # yellow green pink blue, 1..4
INK = "rogbv"                                    # red orange green blue violet, 1..5
_A = "\u2060\u2061\u2062\u2064"                  # the four code characters, in the order of PAPER
_INK_CODE = [_A[i // 4] + _A[i % 4] for i in range(len(INK))]
_ANY = re.compile("[\u2060-\u2064]")
_PIECE = re.compile("\u2063([" + _A + r"]{1,3})([\s\S]*?)" + "\u2063\u2063"
                    r"|(?<![=!<>])==\{([ygpb])\}(?![\s=])([\s\S]*?)(?<![\s=])==(?!=)")   # the form before 1.0
DRAWING = re.compile(r"!\[drawing\]\(att:([A-Za-z0-9]{6,40})\)")
_DRAWING_LINE = re.compile(r"^[ \t]*" + DRAWING.pattern + r"[ \t]*(?:\n|\Z)", re.M)
# Characters that are never coloured: line starts, code, stars, drawings, line ends.
_BARE = re.compile(r"```[\s\S]*?(?:```|\Z)|`[^`\n]+`|" + DRAWING.pattern +
                   r"|^[ \t]*(?:#{1,6} |> |- \[[ xX]\] ?|- |\d{1,3}[.)] )|[*\n]", re.M)
_URL = re.compile(r"https?://[^\s<]+")


def drawing(aid):
    return f"![drawing](att:{aid})"


def drawings(body):
    """The ids of the drawings placed in the text, in order."""
    return [m.group(1) for m in DRAWING.finditer(body or "")]


def parse(body):
    """-> (the text without colour characters, its paint). Drawings stay in the text."""
    body, out, paint, last = body or "", [], bytearray(), 0
    for m in _PIECE.finditer(body):
        lead = _ANY.sub("", body[last:m.start()])
        words = _ANY.sub("", m.group(2) if m.group(1) else m.group(4))
        out += [lead, words]
        paint += bytes(len(lead)) + bytes([_paint_of(m.group(1), m.group(3))]) * len(words)
        last = m.end()
    tail = _ANY.sub("", body[last:])
    return "".join(out) + tail, paint + bytes(len(tail))


def _paint_of(code, old):
    if old:
        return (PAPER.index(old) + 1) * 8
    paper = _A.index(code[0]) + 1 if len(code) != 2 else 0
    ink = _INK_CODE.index(code[-2:]) + 1 if len(code) > 1 and code[-2:] in _INK_CODE else 0
    return paper * 8 + ink


def _code_of(p):
    paper, ink = p >> 3, p & 7
    return (_A[paper - 1] if paper else "") + (_INK_CODE[ink - 1] if ink else "")


def clean(text, paint):
    """Paint only where it may be: not on markup, not on part of a link, not on blanks at the ends of a piece."""
    paint = bytearray(paint)
    for m in _BARE.finditer(text):
        paint[m.start():m.end()] = bytes(m.end() - m.start())
    for m in _URL.finditer(text):
        if len(set(paint[m.start():m.end()])) > 1:
            paint[m.start():m.end()] = bytes(m.end() - m.start())
    for s, e, _ in _runs(paint):
        while s < e and text[s].isspace():
            paint[s] = 0; s += 1
        while e > s and text[e - 1].isspace():
            e -= 1; paint[e] = 0
    return paint


def _runs(paint):
    out, i, n = [], 0, len(paint)
    while i < n:
        j = i
        while j < n and paint[j] == paint[i]:
            j += 1
        if paint[i]:
            out.append((i, j, paint[i]))
        i = j
    return out


def build(text, paint):
    """The text with its colours, as it is stored."""
    if not any(paint):
        return text
    out, last = [], 0
    for s, e, p in _runs(clean(text, paint)):
        out += [text[last:s], "\u2063", _code_of(p), text[s:e], "\u2063\u2063"]
        last = e
    return "".join(out) + text[last:]


def words(body):
    """Only what was written: no colours, no drawings. What search, the agent and "did it change?" look at."""
    if not body:
        return body or ""
    text = parse(body)[0] if _ANY.search(body) or "=={" in body else body
    if "](att:" not in text:
        return text
    # A drawing takes its own line with it, so placing one between two lines changes no words.
    text = _DRAWING_LINE.sub("", text)
    return DRAWING.sub("", text).rstrip("\n")


def highlights(body):
    """[(colour, words)]: what the highlighter covers. A piece split only by markup or a line end is one."""
    text, paint = parse(body)
    bare = bytearray(len(text))
    for m in _BARE.finditer(text):
        bare[m.start():m.end()] = b"\1" * (m.end() - m.start())
    out = []
    for s, e, p in _runs(paint):
        if not p >> 3:
            continue
        if out and out[-1][2] == p >> 3 and all(bare[i] or text[i].isspace() for i in range(out[-1][1], s)):
            out[-1][1] = e
        else:
            out.append([s, e, p >> 3])
    found = ((PAPER[p - 1], re.sub(r"\*+", "", text[s:e]).strip()) for s, e, p in out)
    return [(c, t) for c, t in found if t]


def without(body, aid):
    """The text without one drawing."""
    one = r"!\[drawing\]\(att:" + re.escape(aid) + r"\)"
    return re.sub(rf"(?m)^[ \t]*{one}[ \t]*(?:\n|\Z)|{one}", "", body or "").rstrip("\n")


def rename(body, ids):
    """Drawings under new ids (an import gives them); one that is not in `ids` is taken out."""
    for old in drawings(body):
        body = body.replace(drawing(old), drawing(ids[old])) if ids.get(old) else without(body, old)
    return body


# ── the same note, rewritten ──────────────────────────────────────────────────
_TOKEN = re.compile(r"\w+|[^\w\s]")


def carry(before, after):
    """`after` (a rewrite of `before`: the agent's tidied version) with the colours and drawings of `before`.

    The words are matched, so a corrected spelling keeps its colour and a drawing stays under the line
    it was put under. What `after` already carries is left alone; colour on words that are gone, goes."""
    if not before or not after or before == after:
        return after or ""
    old, paint = parse(before)
    new, fresh = parse(after)
    there, places, last, text, coat = set(drawings(new)), [], 0, [], bytearray()
    for m in DRAWING.finditer(old):                      # the old text without its drawings, and where they were
        a, b = m.start(), m.end()
        b += 1 if old[b:b + 1] == "\n" else 0
        text.append(old[last:a]); coat += paint[last:a]; last = b
        if m.group(1) not in there:
            places.append((len(coat), m.group(1))); there.add(m.group(1))
    old, paint = "".join(text) + old[last:], coat + paint[last:]
    colour = any(paint) and not any(fresh)
    if not colour and not places:
        return after
    to = _match(old, new)
    if colour:
        low = new.lower()
        for s, e, p in _runs(paint):
            hit = [to[i] for i in range(s, e) if to[i] >= 0]
            size = sum(not c.isspace() for c in old[s:e])
            if hit and len(hit) * 2 >= size and hit[-1] - hit[0] < (e - s) * 1.5 + 8:
                fresh[hit[0]:hit[-1] + 1] = bytes([p]) * (hit[-1] + 1 - hit[0])
            elif size > 3 and low.count(old[s:e].lower()) == 1:      # the sentence moved
                at = low.index(old[s:e].lower()); fresh[at:at + e - s] = bytes([p]) * (e - s)
    out, last = [], 0
    for at, _, aid in sorted((_under(old, new, to, pos), i, aid) for i, (pos, aid) in enumerate(places)):
        out += [build(new[last:at], fresh[last:at]).rstrip("\n") + "\n" if at > last else "", drawing(aid), "\n"]
        last = at
    return ("".join(out) + build(new[last:], fresh[last:])).strip("\n")


def _under(old, new, to, pos):
    """Where a drawing that stood at `pos` goes in the new text: after the line that holds the nearest words above it."""
    i = pos - 1
    while i >= 0 and to[i] < 0:
        i -= 1
    if i < 0:
        return 0
    end = new.find("\n", to[i])
    return len(new) if end < 0 else end + 1


def _match(old, new):
    """For every character of old, its place in new, or -1. Always ascending."""
    to = [-1] * len(old)
    a, b = list(_TOKEN.finditer(old)), list(_TOKEN.finditer(new))
    m = difflib.SequenceMatcher(None, [t.group().lower() for t in a], [t.group().lower() for t in b], autojunk=False)
    for op, a1, a2, b1, b2 in m.get_opcodes():
        if op == "equal":
            for x, y in zip(a[a1:a2], b[b1:b2]):
                for k in range(min(len(x.group()), len(y.group()))):
                    to[x.start() + k] = y.start() + k
        elif op == "replace":                            # a respelled word: letter by letter
            s, e, s2, e2 = a[a1].start(), a[a2 - 1].end(), b[b1].start(), b[b2 - 1].end()
            if e - s <= 400 and e2 - s2 <= 400:
                c = difflib.SequenceMatcher(None, old[s:e].lower(), new[s2:e2].lower(), autojunk=False)
                if c.ratio() >= 0.6:
                    for i, j, n in c.get_matching_blocks():
                        for k in range(n):
                            to[s + i + k] = s2 + j + k
    return to
