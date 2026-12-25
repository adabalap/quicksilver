#!/usr/bin/env python3
"""The label a drawing has in the editor, as a font of one glyph ("QS Chip").

The editor is a plain text box, so it can't hold a picture. A drawing there is one character
(U+E000..U+E0FF, see static/js/05-marks.js), and this font draws it as a small label: a pen
stroke and the word "Drawing". Letters are from Anek (SIL Open Font License, already bundled).

    python tools/make_chip_font.py        rewrites the font inside static/css/editor.css
"""
import base64, io, math, re, sys
from pathlib import Path
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]
EM, W, Y0, Y1, R, LINE = 1000, 4480, -300, 940, 300, 62


def round_rect(p, x0, y0, x1, y1, r, back=False):
    k = r * 0.5523
    pts = [((x0 + r, y0), None), ((x1 - r, y0), None), ((x1, y0 + r), ((x1 - r + k, y0), (x1, y0 + r - k))), ((x1, y1 - r), None),
           ((x1 - r, y1), ((x1, y1 - r + k), (x1 - r + k, y1))), ((x0 + r, y1), None), ((x0, y1 - r), ((x0 + r - k, y1), (x0, y1 - r + k))),
           ((x0, y0 + r), None), ((x0 + r, y0), ((x0, y0 + r - k), (x0 + r - k, y0)))]
    if back:                                             # the same outline the other way round: the hole
        rev, n = [(pts[-1][0], None)], len(pts)
        for i in range(n - 1, 0, -1):
            c = pts[i][1]; rev.append((pts[i - 1][0], (c[1], c[0]) if c else None))
        pts = rev
    p.moveTo(pts[0][0])
    for to, c in pts[1:]:
        p.curveTo(c[0], c[1], to) if c else p.lineTo(to)
    p.closePath()


def squiggle(p, x0, x1, mid, amp, w):
    n = 40; path = [(x0 + (x1 - x0) * i / n, mid + amp * math.sin(i / n * math.pi * 3.1) * (0.55 + 0.45 * i / n)) for i in range(n + 1)]
    up, dn = [], []
    for i, (x, y) in enumerate(path):
        a, b = path[max(0, i - 1)], path[min(n, i + 1)]; d = math.hypot(b[0] - a[0], b[1] - a[1]); nx, ny = -(b[1] - a[1]) / d, (b[0] - a[0]) / d
        t = w * (0.55 + 0.45 * math.sin(math.pi * i / n)); up.append((x + nx * t, y + ny * t)); dn.append((x - nx * t, y - ny * t))
    p.moveTo(dn[0]); [p.lineTo(q) for q in dn[1:] + up[::-1]]; p.closePath()


def main():
    src = instantiateVariableFont(TTFont(ROOT / "static/fonts/anek-telugu-latin-wght-normal.woff2"), {a.axisTag: (560 if a.axisTag == "wght" else a.defaultValue) for a in TTFont(ROOT / "static/fonts/anek-telugu-latin-wght-normal.woff2")["fvar"].axes})
    gs, cmap, k = src.getGlyphSet(), src.getBestCmap(), 800 / src["head"].unitsPerEm
    pen = T2CharStringPen(W, None)
    round_rect(pen, 60, Y0, W - 60, Y1, R)
    round_rect(pen, 60 + LINE, Y0 + LINE, W - 60 - LINE, Y1 - LINE, R - LINE, back=True)
    squiggle(pen, 330, 1080, 320, 210, 46)
    x = 1290
    for ch in "Drawing":
        g = gs[cmap[ord(ch)]]; g.draw(TransformPen(pen, (k, 0, 0, k, x, 45))); x += g.width * k
    print("text ends at", round(x), "of", W)
    fb = FontBuilder(EM, isTTF=False)
    fb.setupGlyphOrder([".notdef", "drawing"])
    fb.setupCharacterMap({c: "drawing" for c in range(0xE000, 0xE100)})
    fb.setupCFF("QSChip", {"FullName": "QS Chip"}, {".notdef": T2CharStringPen(EM, None).getCharString(), "drawing": pen.getCharString()}, {})
    fb.setupHorizontalMetrics({".notdef": (EM, 0), "drawing": (W, 60)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "QS Chip", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200); fb.setupPost()
    out = io.BytesIO(); fb.font.flavor = "woff2"; fb.font["head"].created = fb.font["head"].modified = 0; fb.font.recalcTimestamp = False; fb.save(out)
    css = ROOT / "static/css/editor.css"; s = css.read_text(encoding="utf-8")
    face = ("@font-face{font-family:'QS Chip';unicode-range:U+E000-E0FF;src:url(data:font/woff2;base64,"
            + base64.b64encode(out.getvalue()).decode() + ") format('woff2')}")
    s, n = re.subn(r"@font-face\{font-family:'QS Chip'.*?\}", lambda m: face, s)
    if not n:
        sys.exit("no 'QS Chip' @font-face in editor.css to replace")
    css.write_text(s, encoding="utf-8"); print("woff2", len(out.getvalue()), "bytes")


if __name__ == "__main__":
    main()
