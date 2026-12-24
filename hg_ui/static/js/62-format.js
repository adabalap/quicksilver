/* ═══ Simple formatting in the editor (1.6.16) ═══════════════════════════════
   Notes stay plain Markdown -- the agent reads them, the note view renders
   them, and they survive any device. The editor gets a toolbar above the
   keyboard (bold, italic, heading, bullets, numbers, checkboxes, indent,
   outdent, quote) and smart lists: Enter continues a list, Enter on an empty
   item steps out a level and then ends the list, Tab / Shift+Tab (or the toolbar) nest and un-nest.

   FMT.* are pure: (text, selStart, selEnd) -> {text, start, end} or null, so
   tests run them directly. edFmt() applies one to the editor through
   execCommand("insertText"), which keeps the keyboard's own undo working.
   ══════════════════════════════════════════════════════════════════════════ */
const FMT = (() => {
  const IND = "  ";                                   // one level of nesting
  const LIST = /^(\s*)(- \[[ xX]\] |- |\d{1,3}[.)] )/; // indent + marker
  const lineSpan = (t, s, e) => {
    const a = t.lastIndexOf("\n", s - 1) + 1;
    let b = t.indexOf("\n", Math.max(e - (e > s && t[e - 1] === "\n" ? 1 : 0), s));
    if (b < 0) b = t.length;
    return [a, b];
  };
  // Rewrite every line the selection touches; keep the selection over them.
  const eachLine = (t, s, e, fn) => {
    const [a, b] = lineSpan(t, s, e);
    const lines = t.slice(a, b).split("\n");
    const out = fn(lines).join("\n");
    const d0 = out.split("\n")[0].length - lines[0].length;
    const start = s === e ? Math.max(a, s + d0) : a;
    const end = s === e ? start : a + out.length;
    return { text: t.slice(0, a) + out + t.slice(b), start, end, from: a, to: b, insert: out };
  };
  const strip = l => l.replace(/^(\s*)(- \[[ xX]\] |- |\d{1,3}[.)] |> |#{1,3} )/, "$1");
  const indentOf = l => (l.match(/^\s*/) || [""])[0];

  return {
    /** **bold** / *italic*: wrap the selection, or unwrap it; with nothing selected, place the caret inside. */
    wrap(t, s, e, mark) {
      const sel = t.slice(s, e), m = mark.length;
      if (sel.startsWith(mark) && sel.endsWith(mark) && sel.length >= 2 * m) {
        const inner = sel.slice(m, -m);
        return { text: t.slice(0, s) + inner + t.slice(e), start: s, end: s + inner.length, from: s, to: e, insert: inner };
      }
      if (t.slice(s - m, s) === mark && t.slice(e, e + m) === mark && !(mark === "*" && t.slice(s - 2, s) === "**")) {
        return { text: t.slice(0, s - m) + sel + t.slice(e + m), start: s - m, end: e - m, from: s - m, to: e + m, insert: sel };
      }
      const ins = mark + sel + mark;
      return { text: t.slice(0, s) + ins + t.slice(e), start: s + m, end: e + m, from: s, to: e, insert: ins };
    },
    /** A line style: "- ", "1. ", "- [ ] ", "> ". Applied to every touched line; again, it comes off. */
    line(t, s, e, kind) {
      return eachLine(t, s, e, lines => {
        const has = l => kind === "num" ? /^\s*\d{1,3}[.)] /.test(l)
          : kind === "check" ? /^\s*- \[[ xX]\] /.test(l)
          : kind === "bullet" ? /^\s*- (?!\[[ xX]\] )/.test(l)
          : /^\s*> /.test(l);
        // "Already styled?" -- only over lines with text; an empty line (a fresh
        // one you're about to type on) is never "already" a list.
        const filled = lines.filter(l => l.trim());
        const all = filled.length > 0 && filled.every(has);
        let n = 0;
        return lines.map(l => {
          if (!l.trim() && lines.length > 1) return l;
          const ind = indentOf(l), body = strip(l).slice(ind.length);
          if (all) return ind + body;
          const mk = kind === "num" ? `${++n}. ` : kind === "check" ? "- [ ] " : kind === "bullet" ? "- " : "> ";
          return ind + mk + body;
        });
      });
    },
    /** Heading: none → # → ## → ### → none, on the caret's line. */
    heading(t, s, e) {
      return eachLine(t, s, e, lines => lines.map(l => {
        const m = l.match(/^(#{1,3}) /);
        const lvl = m ? m[1].length : 0;
        const body = l.replace(/^#{1,3} /, "");
        return lvl >= 3 ? body : "#".repeat(lvl + 1) + " " + body;
      }));
    },
    /** Indent (Tab) / outdent (Shift+Tab): two spaces a level, list or not. */
    indent(t, s, e, out) {
      return eachLine(t, s, e, lines => lines.map(l =>
        out ? l.replace(/^( {1,2}|\t)/, "") : (l.trim() || lines.length === 1 ? IND + l : l)));
    },
    /**
     * Enter at the end of a list item: the next item, same depth, next number,
     * an empty box. Enter on an empty item: the list ends (marker removed).
     * Anything else: null, and the keyboard does its usual newline.
     */
    enter(t, s, e) {
      if (s !== e) return null;
      const a = t.lastIndexOf("\n", s - 1) + 1;
      let b = t.indexOf("\n", s); if (b < 0) b = t.length;
      const ln = t.slice(a, b), m = ln.match(LIST);
      if (!m || s < a + m[0].length) return null;
      if (!ln.slice(m[0].length).trim()) {
        // Empty item: a nested one steps out a level (as in Docs and Keep);
        // a top-level one ends the list.
        const ind = m[1].replace(/\t/g, IND);
        const keep = ind.length >= 2 ? ind.slice(2) + m[2] : "";
        return { text: t.slice(0, a) + keep + t.slice(b), start: a + keep.length, end: a + keep.length, from: a, to: b, insert: keep };
      }
      let mk = m[2];
      const num = mk.match(/^(\d{1,3})([.)]) $/);
      if (num) mk = `${+num[1] + 1}${num[2]} `;
      else if (/^- \[[xX]\] $/.test(mk)) mk = "- [ ] ";
      // Split the line at the caret: what follows the caret moves to the new item.
      const ins = "\n" + m[1] + mk;
      return { text: t.slice(0, s) + ins + t.slice(s), start: s + ins.length, end: s + ins.length, from: s, to: s, insert: ins };
    },
  };
})();

/** Apply a FMT result to the editor, through the browser's own undo stack. */
function edApply(ta, r){
  if (!r) return false;
  ta.focus();
  ta.setSelectionRange(r.from, r.to);
  let ok = false;
  try { ok = document.execCommand("insertText", false, r.insert); } catch(e){}
  if (!ok || ta.value !== r.text){
    ta.value = r.text;
    ta.dispatchEvent(new Event("input", {bubbles:true}));
  }
  ta.setSelectionRange(r.start, r.end);
  return true;
}

function edFmt(kind){
  const ta = $("edText"); if (!ta) return;
  const t = ta.value, s = ta.selectionStart, e = ta.selectionEnd;
  const r = kind === "bold" ? FMT.wrap(t, s, e, "**")
    : kind === "italic" ? FMT.wrap(t, s, e, "*")
    : kind === "heading" ? FMT.heading(t, s, e)
    : kind === "indent" ? FMT.indent(t, s, e, false)
    : kind === "outdent" ? FMT.indent(t, s, e, true)
    : FMT.line(t, s, e, kind);
  edApply(ta, r);
}

// The toolbar keeps the keyboard up: pointerdown would move focus off the text.
document.addEventListener("pointerdown", e => { if (e.target.closest && e.target.closest("[data-fmt]")) e.preventDefault(); });
document.addEventListener("click", e => {
  const b = e.target.closest && e.target.closest("[data-fmt]");
  if (b) edFmt(b.dataset.fmt);
});
// Smart lists on Enter (soft and hardware keyboards both send insertLineBreak / insertParagraph).
document.addEventListener("beforeinput", e => {
  if (e.target.id !== "edText" || e.isComposing) return;
  if (e.inputType !== "insertLineBreak" && e.inputType !== "insertParagraph") return;
  const ta = e.target, r = FMT.enter(ta.value, ta.selectionStart, ta.selectionEnd);
  if (r){ e.preventDefault(); edApply(ta, r); }
});
// Tab / Shift+Tab nest and un-nest, in the editor only (elsewhere Tab moves focus).
document.addEventListener("keydown", e => {
  if (e.target.id !== "edText" || e.key !== "Tab" || e.ctrlKey || e.metaKey || e.altKey) return;
  e.preventDefault();
  edFmt(e.shiftKey ? "outdent" : "indent");
});
