/* ═════════ Colours and drawings, while writing and while reading (1.10.0) ═════════
   05-marks.js has the rules; here is what they do on the screen.

   The editor stays a plain text box: typing, autocorrect, Telugu keyboards and
   the keyboard's own undo keep working as they do everywhere. INKED knows the
   colour of each character beside it and follows every edit. Only while a note
   has colours, a layer behind the box repeats the text in colour and the box's
   own letters are clear. If that layer ever breaks a line somewhere else than
   the box does, it goes away and the letters are plain: never a cursor beside
   the word it is in. */
class Inked {
  constructor(ta){
    this.ta = ta; this.box = ta.parentElement; this.under = this.box.querySelector(".ed-under");
    this.set("");
    ta.addEventListener("input", () => this.sync());
  }
  /** Shows a stored text. */
  set(body){
    const o = MK.open(body);
    this.text = this.ta.value = o.text; this.paint = o.paint; this.chips = o.chips;
    this.past = new Map([[o.text, o.paint]]);
    this.text = this.ta.value;                      // the box may have normalised line ends
    if (this.text.length !== this.paint.length) this.paint = new Uint8Array(this.text.length);
    this.draw();
  }
  /** The text as it is stored, colours and drawings included. */
  body(){ this.sync(); return MK.store(this.text, this.paint, this.chips); }
  /** Follows the box to where it is now. */
  sync(){
    const ta = this.ta; let now = ta.value;
    if (now === this.text) return;
    const odd = new Set([...now.matchAll(MK.CHIP)].map(m => m[0]).filter(c => !this.chips[c]));
    if (odd.size){                                   // a drawing's label pasted from another note: the drawing isn't here
      const at = ta.selectionStart, keep = s => [...s].filter(c => !odd.has(c)).join("");
      const to = keep(now.slice(0, at)).length; now = keep(now);
      ta.value = now; ta.setSelectionRange(to, to);
    }
    const back = this.past.get(now);                 // undo, or typing the same again: as it was
    this.paint = back && back.length === now.length ? back : MK.edit(this.text, this.paint, now, ta.selectionStart);
    this.text = now; this.remember(); this.draw();
  }
  remember(){
    this.past.delete(this.text); this.past.set(this.text, this.paint);
    if (this.past.size > 80) this.past.delete(this.past.keys().next().value);
  }
  color(what, s, e){
    this.sync();
    this.paint = MK.put(this.text, this.paint, s, e, what); this.remember(); this.draw();
  }
  draw(){
    const lit = this.paint.some(Boolean);
    if (lit || this._lit) this.under.innerHTML = lit ? MK.under(this.text, this.paint) : "";
    this._lit = lit;
    this.box.classList.toggle("lit", lit);
    if (lit) requestAnimationFrame(() => this.fits());
  }
  /** Both layers must break lines alike; the box is as tall as its text (autoGrow), so their heights tell. */
  fits(){
    if (!this._lit || !this.ta.offsetParent) return;
    const h = this.ta.style.height; this.ta.style.height = "0px"; this.ta.style.minHeight = "0px";
    const mine = this.ta.scrollHeight; this.ta.style.height = h; this.ta.style.minHeight = "";
    const r = document.createRange(); r.selectNodeContents(this.under);
    const p = getComputedStyle(this.under), seen = r.getBoundingClientRect().height + parseFloat(p.paddingTop) + parseFloat(p.paddingBottom);
    this.box.classList.toggle("lit", Math.abs(mine - seen) < parseFloat(p.lineHeight) * .6);
  }
  /** The drawing whose label is at this point of the screen, or "". */
  drawingAt(x, y){
    const i = this.ta.selectionStart, at = [i - 1, i].find(k => this.chips[this.text[k]] !== undefined);
    if (at === undefined || this.ta.selectionEnd !== i) return "";
    this.under.innerHTML = esc(this.text.slice(0, at)) + `<span>${this.text[at]}</span>` + esc(this.text.slice(at + 1));
    const r = this.under.querySelector("span").getBoundingClientRect();
    this._lit = true; this.draw();
    return x > r.left - 8 && x < r.right + 8 && y > r.top - 10 && y < r.bottom + 10 ? this.chips[this.text[at]] : "";
  }
  /** Puts a drawing on a line of its own: on the cursor's line if that is empty, else under it. No word is cut in two. */
  addDrawing(id, caret){
    this.sync();
    const t = this.text, c = MK.chipFor(this.chips, id);
    const a = t.lastIndexOf("\n", caret - 1) + 1; let b = t.indexOf("\n", caret); if (b < 0) b = t.length;
    const empty = !t.slice(a, b).trim(), from = empty ? a : b, tail = b < t.length ? "" : "\n";
    const ins = (empty ? "" : "\n") + c + tail, end = from + ins.length + (tail ? 0 : 1);
    edApply(this.ta, { text: t.slice(0, from) + ins + t.slice(b), start: end, end, from, to: b, insert: ins });
    this.sync(); autoGrow(this.ta);
  }
  dropDrawing(id){
    this.sync();
    const c = Object.keys(this.chips).find(k => this.chips[k] === id), i = c ? this.text.indexOf(c) : -1;
    if (c) delete this.chips[c];
    if (i < 0) return;
    const n = this.text[i + 1] === "\n" ? 2 : 1;
    this.ta.value = this.text.slice(0, i) + this.text.slice(i + n); this.sync(); autoGrow(this.ta);
  }
}
const INKED = new Inked($("edText")), ADOPT = new Inked($("adoptText"));

/* ── the colours: a row in the editor, a strip at the side of an open note ── */
const INK_NAMES = {r:"Red", o:"Orange", g:"Green", b:"Blue", v:"Violet"}, PAPER_NAMES = {y:"Yellow", g:"Green", p:"Pink", b:"Blue"};
document.querySelectorAll("[data-inks]").forEach(el => { el.innerHTML =
  [...MK.INK].map(c => `<button type="button" class="ink-b" data-ink="${c}" aria-label="${INK_NAMES[c]} text" title="${INK_NAMES[c]} text"><i class="ik-${c}">A</i></button>`).join("")
  + [...MK.PAPER].map(c => `<button type="button" class="ink-b" data-paper="${c}" aria-label="${PAPER_NAMES[c]} highlighter" title="${PAPER_NAMES[c]} highlighter"><i class="hl-${c}">A</i></button>`).join("")
  + `<button type="button" class="ink-b" data-noink="1" aria-label="No colour" title="No colour"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 20H7L3 16a1.5 1.5 0 0 1 0-2.1l9-9a1.5 1.5 0 0 1 2.1 0l5.9 5.9a1.5 1.5 0 0 1 0 2.1L13 20"/><path d="M8.5 8.5l6 6"/></svg></button>`; });
const inkWhat = b => b.dataset.ink ? {ink:b.dataset.ink} : b.dataset.paper ? {paper:b.dataset.paper} : {none:true};

/** The row is there while something is selected in the editor, and only then. */
function inkRow(){
  const row = $("edInk"), ta = $("edText"), on = Ed.open && document.activeElement === ta && ta.selectionEnd > ta.selectionStart;
  if (row.hidden === !on) return;
  const sc = $("edLayer").querySelector(".ed-sc"), end = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 60;
  row.hidden = !on;
  if (on && end) sc.scrollTop = sc.scrollHeight;
}
let _inkT = null;
const inkRowSoon = () => { clearTimeout(_inkT); _inkT = setTimeout(inkRow, 60); };
["selectionchange", "select", "keyup", "pointerup", "focusin", "focusout"].forEach(ev => document.addEventListener(ev, inkRowSoon));

/** The part of the open note that is selected, as places in its plain text. */
let _inkSel = null;
function noteSelection(){
  const page = $("noteReadText"), sel = window.getSelection();
  if (!page || !S.cur || S._editMode === "suggestion" || !sel || sel.isCollapsed || !sel.rangeCount) return null;
  const r = sel.getRangeAt(0);
  if (!page.contains(r.commonAncestorContainer)) return null;
  // What the page shows, character by character, and which part of it is selected.
  const w = document.createTreeWalker(page, NodeFilter.SHOW_TEXT, n => n.parentElement.closest(".codecopy") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);
  let seen = "", from = -1, to = -1;
  for (let n = w.nextNode(); n; n = w.nextNode()){
    if (r.intersectsNode(n)){
      const a = n === r.startContainer ? r.startOffset : 0, b = n === r.endContainer ? r.endOffset : n.length;
      if (b > a){ if (from < 0) from = seen.length + a; to = seen.length + b; }
    }
    seen += n.data;
  }
  if (from < 0 || !seen.slice(from, to).trim()) return null;
  const { text } = MK.parse(S.cur.body), at = MK.align(seen, text); let s = -1, e = -1;
  for (let i = from; i < to; i++) if (at[i] >= 0){ if (s < 0) s = at[i]; e = at[i] + 1; }
  return s < 0 ? null : { s, e };
}
document.addEventListener("selectionchange", () => { clearTimeout(window._hlT); window._hlT = setTimeout(() => {
  _inkSel = Ed.open ? null : noteSelection(); $("hlbar").classList.toggle("on", !!_inkSel); }, 80); });
async function colorNote(what){
  if (!_inkSel || !S.cur) return;
  const { text, paint } = MK.parse(S.cur.body), { s, e } = _inkSel;
  const out = MK.build(text, MK.put(text, paint, s, e, what));
  $("hlbar").classList.remove("on"); window.getSelection()?.removeAllRanges(); _inkSel = null;
  if (out === S.cur.body) return;
  const up = await patchNote(S.cur.id, { body: out }, true).catch(() => null);
  if (up){ S.cur = up; renderDetail(up); renderNotes(); }
  else { S.cur.body = out; renderDetail(S.cur); }
}
const INK_ROWS = "#edInk,#hlbar,[data-ed]";
document.addEventListener("pointerdown", e => { if (e.target.closest && e.target.closest(INK_ROWS)) e.preventDefault(); });
document.addEventListener("mousedown", e => { if (e.target.closest && e.target.closest(INK_ROWS)) e.preventDefault(); });
document.addEventListener("click", e => {
  const t = e.target; if (!t.closest) return;
  const b = t.closest(".ink-b");
  if (b && b.closest("#hlbar")){ e.preventDefault(); colorNote(inkWhat(b)); return; }
  if (b){
    const ta = $("edText"); INKED.color(inkWhat(b), ta.selectionStart, ta.selectionEnd); edTouched(); return;
  }
  if (t.closest("[data-ed='draw']")){ edDraw(); return; }
  if (t.id === "edText"){ const id = INKED.drawingAt(e.clientX, e.clientY); if (id) edDraw(id); }
});

/* ── a drawing in the text ─────────────────────────────────────────────────── */
/** Opens the pad: for a new drawing at the cursor, or for the one whose label was tapped. */
function edDraw(id){
  const ta = $("edText"); INKED.sync();
  const caret = ta.selectionEnd; ta.blur();
  openSketch(Ed.noteId, id ? {id} : null, { line:true, caret });
}
/** The strokes of a drawing: just drawn, still waiting to be uploaded, or on the server. Throws when they can't be had. */
const INK_FRESH = {};
async function strokesOf(id){
  if (INK_FRESH[id]) return INK_FRESH[id];
  const op = (await idb.all("outbox")).find(o => o.kind === "attach" && o.aid === id);
  if (op) return op.meta?.strokes;
  return (await api("/attachments/" + id + "/strokes")).strokes;
}
/** Saves a drawing that belongs in the text. False: it couldn't be, and the pad must stay. */
async function saveInText(blob, meta, old, caret){
  if (old){
    const op = (await idb.all("outbox")).find(o => o.kind === "attach" && o.aid === old.id);
    if (op){ idb.rmOp(op.ts); idb.queue({ ...op, blob, meta:{ ...meta, id:old.id }, changed:true }); delete MEDIA.urls[old.id]; }
    else {
      const fd = new FormData(); fd.append("kind", "sketch"); fd.append("meta", JSON.stringify(meta)); fd.append("file", blob, "sketch.png");
      try { await apiForm("/attachments/" + old.id, fd, "PUT"); }
      catch(e){ toast(e.offline ? "Connect to save changes to this drawing" : (e.msg || "Couldn't save the drawing"), "err"); return false; }
    }
    INK_FRESH[old.id] = meta.strokes;
    if (!Ed.open){ await refreshAll(); if (S.cur) await refreshDetail(); }
    return true;
  }
  const id = nano(10);
  INKED.addDrawing(id, caret);
  // The note first (a new one doesn't exist yet), with the drawing's place in it; then the drawing.
  await edFlush();
  try {
    if (!Ed.noteId) throw {};
    await uploadAttachment(Ed.noteId, "sketch", blob, meta, id);
  } catch(e){
    INKED.dropDrawing(id); edTouched();
    toast(e.msg || "Couldn't save the drawing. It is still on the pad.", "err"); return false;
  }
  INK_FRESH[id] = meta.strokes;
  return true;
}
/** The part of the page that has ink, with a little air: a small hand note is a small picture. */
function inkCrop(strokes, H){
  let a = H, b = 0;
  for (const s of strokes) for (const p of s.p){ a = Math.min(a, p[1] - s.k); b = Math.max(b, p[1] + s.k); }
  a = Math.max(0, Math.floor(a - 26)); b = Math.min(H, Math.ceil(b + 26));
  if (b - a < 90){ a = Math.max(0, Math.min(a, H - 90)); b = Math.min(H, a + 90); }
  return [a, b];
}
/** In the note view: one drawing at its place. Its paper is the note itself (ink.css). */
const inkFigure = a => `<figure class="ink" data-att="ink" data-id="${esc(a.id)}" role="button" tabindex="0" aria-label="Drawing. Open it to change it"><img src="${esc(attUrl(a))}" alt="Drawing"${a.width && a.height ? ` width="${a.width}" height="${a.height}"` : ""}/></figure>`;
document.addEventListener("keydown", e => {
  if ((e.key === "Enter" || e.key === " ") && e.target.classList?.contains("ink")){ e.preventDefault(); e.target.click(); }
});
