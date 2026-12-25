/* ═════════ What a note's text carries besides words (1.10.0) ═════════
   Highlighter, ink colour and drawings, in the text itself. The same rules as
   server/marks.py, which explains the format; marks_test.py runs both on the
   same texts. Everything here is pure: text in, text out.

   In the app a text is held as { text, paint }: the words, and one byte for
   each character (0 plain, else highlighter * 8 + ink). In the editor a drawing
   is ONE character of a private range, drawn as a small label by the font
   "QS Chip" (editor.css). One character is deleted by one Backspace, and moves
   with cut and paste. */
const MK = (() => {
  const PAPER = "ygpb", INK = "rogbv";
  const A = "\u2060\u2061\u2062\u2064";
  const INK_CODE = [...INK].map((_, i) => A[i >> 2] + A[i & 3]);
  const ANY = /[\u2060-\u2064]/g, CHIP = /[\ue000-\ue0ff]/g;
  const PIECE = /\u2063([\u2060\u2061\u2062\u2064]{1,3})([\s\S]*?)\u2063\u2063|(?<![=!<>])==\{([ygpb])\}(?![\s=])([\s\S]*?)(?<![\s=])==(?!=)/g;
  const DRAWING = /!\[drawing\]\(att:([A-Za-z0-9]{6,40})\)/g;
  const DRAWING_LINE = /^[ \t]*!\[drawing\]\(att:[A-Za-z0-9]{6,40}\)[ \t]*(?:\n|(?![\s\S]))/gm;
  const BARE = /```[\s\S]*?(?:```|(?![\s\S]))|`[^`\n]+`|!\[drawing\]\(att:[A-Za-z0-9]{6,40}\)|^[ \t]*(?:#{1,6} |> |- \[[ xX]\] ?|- |\d{1,3}[.)] )|[*\n]/gm;
  const URL_ = /https?:\/\/[^\s<]+/g;

  const paintOf = (code, old) => old ? (PAPER.indexOf(old) + 1) * 8
    : (code.length !== 2 ? A.indexOf(code[0]) + 1 : 0) * 8 + (code.length > 1 ? INK_CODE.indexOf(code.slice(-2)) + 1 : 0);
  const codeOf = p => (p >> 3 ? A[(p >> 3) - 1] : "") + (p & 7 ? INK_CODE[(p & 7) - 1] : "");
  /** The classes a painted piece gets, in the note view and in the editor. */
  const cls = p => [p >> 3 ? "hl hl-" + PAPER[(p >> 3) - 1] : "", p & 7 ? "ik ik-" + INK[(p & 7) - 1] : ""].filter(Boolean).join(" ");

  function parse(body){
    body = String(body ?? "");
    const parts = []; let text = "", last = 0;
    const add = (s, p) => { s = s.replace(ANY, ""); parts.push([s.length, p]); text += s; };
    for (const m of body.matchAll(PIECE)){
      add(body.slice(last, m.index), 0);
      add(m[1] ? m[2] : m[4], paintOf(m[1], m[3]));
      last = m.index + m[0].length;
    }
    add(body.slice(last), 0);
    const paint = new Uint8Array(text.length); let at = 0;
    for (const [n, p] of parts){ if (p) paint.fill(p, at, at + n); at += n; }
    return { text, paint };
  }
  function runs(paint){
    const out = [];
    for (let i = 0; i < paint.length; ){
      let j = i; while (j < paint.length && paint[j] === paint[i]) j++;
      if (paint[i]) out.push([i, j, paint[i]]);
      i = j;
    }
    return out;
  }
  function clean(text, paint){
    paint = Uint8Array.from(paint);
    for (const m of text.matchAll(BARE)) paint.fill(0, m.index, m.index + m[0].length);
    for (const m of text.matchAll(URL_)){
      const e = m.index + m[0].length, p = paint[m.index];
      for (let i = m.index; i < e; i++) if (paint[i] !== p){ paint.fill(0, m.index, e); break; }
    }
    for (let [s, e] of runs(paint)){
      while (s < e && /\s/.test(text[s])) paint[s++] = 0;
      while (e > s && /\s/.test(text[e - 1])) paint[--e] = 0;
    }
    return paint;
  }
  function build(text, paint){
    let out = "", last = 0;
    for (const [s, e, p] of runs(clean(text, paint))){
      out += text.slice(last, s) + "\u2063" + codeOf(p) + text.slice(s, e) + "\u2063\u2063"; last = e;
    }
    return out + text.slice(last);
  }
  const drawing = id => `![drawing](att:${id})`;
  const drawings = body => [...String(body || "").matchAll(DRAWING)].map(m => m[1]);
  function words(body){
    let t = String(body ?? "");
    if (/[\u2060-\u2064]|==\{/.test(t)) t = parse(t).text;
    return t.includes("](att:") ? t.replace(DRAWING_LINE, "").replace(DRAWING, "").replace(/\n+$/, "") : t;
  }

  const join = list => { const out = new Uint8Array(list.reduce((n, a) => n + a.length, 0)); let i = 0; for (const a of list){ out.set(a, i); i += a.length; } return out; };

  /* ── in the editor ─────────────────────────────────────────────────────── */
  /** Stored text -> { text, paint, chips: {character: drawing id} }. */
  function open(body){
    const { text, paint } = parse(String(body ?? "").replace(CHIP, ""));
    const chips = {}; let out = "", last = 0; const coat = [];
    for (const m of text.matchAll(DRAWING)){
      out += text.slice(last, m.index) + chipFor(chips, m[1]);
      coat.push(paint.subarray(last, m.index), new Uint8Array(1)); last = m.index + m[0].length;
    }
    coat.push(paint.subarray(last));
    return { text: out + text.slice(last), paint: join(coat), chips };
  }
  /** The character for a drawing: the same one each time as far as possible, so pasting into another note can't show a wrong drawing. */
  function chipFor(chips, id){
    for (const c in chips) if (chips[c] === id) return c;
    let h = 7; for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    for (let i = 0; i < 256; i++){ const c = String.fromCharCode(0xe000 + (h + i) % 256); if (!chips[c]){ chips[c] = id; return c; } }
    return "";
  }
  /** ...and back. A drawing gets a line of its own; an unknown character of that range is dropped. */
  function store(text, paint, chips){
    let out = "", last = 0; const seen = new Set(), coat = [];
    for (const m of text.matchAll(CHIP)){
      out += text.slice(last, m.index); coat.push(paint.subarray(last, m.index)); last = m.index + 1;
      const id = chips[m[0]]; if (!id || seen.has(id)) continue;
      seen.add(id);
      const before = out && !out.endsWith("\n") ? "\n" : "", after = last < text.length && text[last] !== "\n" ? "\n" : "";
      const put = before + drawing(id) + after;
      out += put; coat.push(new Uint8Array(put.length));
    }
    coat.push(paint.subarray(last));
    return build(out + text.slice(last), join(coat));
  }

  /** The paint after an edit: old -> now, with the cursor at `caret`. What was not touched keeps its colour; a word being
      finished or respelled keeps the colour it has; anything else is plain. */
  function edit(old, paint, now, caret){
    if (old === now) return paint;
    const max = Math.min(old.length, now.length);
    let q = now.length - caret;
    if (!(q >= 0 && q <= max && old.slice(old.length - q) === now.slice(caret))){
      q = 0; while (q < max && old[old.length - 1 - q] === now[now.length - 1 - q]) q++;
    }
    let p = 0; while (p < max - q && old[p] === now[p]) p++;
    const a = old.slice(p, old.length - q), b = now.slice(p, now.length - q), mid = new Uint8Array(b.length);
    const la = a.split("\n"), lb = b.split("\n");
    if (a && la.length > 1 && la.length === lb.length){          // the toolbar changed several lines: line by line
      let i = p, j = 0;
      la.forEach((x, k) => { mid.set(edit(x, paint.slice(i, i + x.length), lb[k], -1), j); i += x.length + 1; j += lb[k].length + 1; });
    } else if (a){
      const one = paint[p], even = one && paint.subarray(p, p + a.length).every((v, i) => v === one || /\s/.test(a[i]));
      if (even) mid.fill(one);
    } else {
      const left = p ? paint[p - 1] : 0, right = p < paint.length ? paint[p] : 0;
      if (left && left === right) mid.fill(left);
      else if (left && !/\s/.test(old[p - 1])){                   // finishing a coloured word
        for (let i = 0; i < b.length && !/\s/.test(b[i]); i++) mid[i] = left;
      }
    }
    const out = new Uint8Array(now.length);
    out.set(paint.subarray(0, p)); out.set(mid, p); out.set(paint.subarray(paint.length - q), now.length - q);
    return out;
  }

  /* A letter is not cut from its vowel sign, nor a conjunct in two: క్షే is one thing to the eye. */
  const MARK = /[\p{M}\u200d]/u, LETTER = /\p{L}/u;
  const VIRAMA = "\u094d\u09cd\u0a4d\u0acd\u0b4d\u0bcd\u0c4d\u0ccd\u0d4d";
  function joined(t, i){
    if (i <= 0 || i >= t.length) return false;
    const c = t.charCodeAt(i);
    return (c >= 0xdc00 && c <= 0xdfff) || MARK.test(t[i]) || t[i - 1] === "\u200d" || (VIRAMA.includes(t[i - 1]) && LETTER.test(t[i]));
  }
  function snap(text, s, e){
    while (joined(text, s)) s--;
    while (joined(text, e)) e++;
    return [s, e];
  }
  /** Colours a selection. `what`: a letter of PAPER as {paper}, of INK as {ink}, or {none:true}. The same colour again takes it off. */
  function put(text, paint, s, e, what){
    [s, e] = snap(text, s, e);
    const out = Uint8Array.from(paint);
    if (what.none) return out.fill(0, s, e);
    const isInk = !!what.ink, v = isInk ? INK.indexOf(what.ink) + 1 : (PAPER.indexOf(what.paper) + 1) * 8, keep = isInk ? 0x38 : 7;
    const may = clean(text.replace(CHIP, "\n"), new Uint8Array(text.length).fill(1, s, e));     // not list markers, code, ends of lines
    let all = true;
    for (let i = s; i < e && all; i++) if (may[i] && (out[i] & ~keep) !== v) all = false;
    for (let i = s; i < e; i++) if (may[i]) out[i] = (out[i] & keep) | (all ? 0 : v);
    return out;
  }

  /* ── on the page ───────────────────────────────────────────────────────── */
  /** Painted pieces as elements, for text that is already escaped. */
  const pieces = s => s.replace(PIECE, (m, code, t, old, t2) => {
    const p = paintOf(code, old), c = cls(p), tag = p >> 3 ? "mark" : "span";
    return c ? `<${tag} class="${c}">${code ? t : t2}</${tag}>` : (code ? t : t2);
  }).replace(ANY, "");
  /** What is drawn behind the editor's own text while the note has colours. Same characters, no markup that changes a width. */
  function under(text, paint){
    let out = "", last = 0;
    for (const [s, e, p] of runs(paint)){ out += esc(text.slice(last, s)) + `<span class="${cls(p)}">${esc(text.slice(s, e))}</span>`; last = e; }
    return out + esc(text.slice(last)) + "\u200b";
  }
  /** Where each visible character of the page came from. `seen`: what the page shows; -> its places in the plain text, or -1.
      The page shows the text minus its markup, so both are walked together. */
  function align(seen, plain){
    const bare = new Uint8Array(plain.length);
    for (const m of plain.matchAll(BARE)) if (m[0][0] !== "`") bare.fill(1, m.index, m.index + m[0].length);
    const to = new Int32Array(seen.length).fill(-1); let j = 0;
    for (let i = 0; i < seen.length; i++){
      if (/\s/.test(seen[i])) continue;
      let k = j; const end = Math.min(plain.length, j + 600);
      while (k < end && (bare[k] || plain[k] !== seen[i])) k++;
      if (k < end){ to[i] = k; j = k + 1; }
    }
    return to;
  }
  return { PAPER, INK, parse, build, clean, words, drawing, drawings, open, store, chipFor, edit, snap, put, pieces, under, align, runs, cls, CHIP, DRAWING };
})();
