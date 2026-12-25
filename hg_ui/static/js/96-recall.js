/* ═════════ The older note that matters, while you write ═════════
   You pause; one quiet line above the formatting bar names an older note about
   the same thing, or nothing appears (server/recall.py decides, and mostly it is
   nothing). Tap it to read that note without leaving yours: your text, cursor and
   keyboard are where you left them. ✕ says "not this one", and is remembered.

   It keeps out of the way: only after a pause, only when a few new words are
   there, never moving the line you are on, never taking the focus. */
const RC = { note:null, next:null, seen:new Set(), asked:"", at:0, key:0, gen:0, timer:0, sel:null, peek:null };
const RC_PAUSE = 1800, RC_GAP = 5000, RC_NEW = 3;

function rcDate(iso){
  const d = new Date(iso); if (isNaN(d)) return "";
  if (localDay(d) === localDay()) return "today";
  const o = {day:"numeric", month:"short"};
  if (d.getFullYear() !== new Date().getFullYear()) o.year = "numeric";
  return d.toLocaleDateString("en-IN", o);
}
// What you are writing now: the paragraph at the cursor, and the one before it while that is short.
function rcText(ta){
  const v = ta.value, at = ta.selectionStart ?? v.length;
  let a = v.lastIndexOf("\n\n", Math.max(0, at - 1)), b = v.indexOf("\n\n", at);
  a = a < 0 ? 0 : a + 2; if (b < 0) b = v.length;
  while (a > 0 && v.slice(a, b).trim().split(/\s+/).length < 8){
    const p = v.lastIndexOf("\n\n", a - 3); a = p < 0 ? 0 : p + 2;
  }
  return v.slice(a, b).replace(MK.CHIP, "").trim().slice(-600);
}
const rcWords = t => new Set(t.toLowerCase().split(/[^\p{L}\p{M}\p{N}]+/u).filter(Boolean));

function rcReset(){
  clearTimeout(RC.timer); RC.gen++;
  Object.assign(RC, { note:null, next:null, asked:"", at:0, sel:null, peek:null, seen:new Set() });
  rcPaint(null);
}
function rcPaint(n){
  const host = $("recall"), sc = $("edLayer").querySelector(".ed-sc"); if (!host) return;
  // The line takes its height from the bottom of the page: stay at the end if that is where you were.
  const end = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 40;
  RC.note = n; host.hidden = !n;
  if (n){
    $("rcTitle").textContent = n.title; $("rcDate").textContent = "Older note, " + rcDate(n.at);
    $("rcGo").setAttribute("aria-label", `Older note about this, ${rcDate(n.at)}: ${n.title}. Read it`);
  }
  if (end) sc.scrollTop = sc.scrollHeight;
}
function rcTyped(){
  RC.key = Date.now(); clearTimeout(RC.timer);
  if (_prefs && _prefs.recall === "off") return;
  RC.timer = setTimeout(rcPause, RC_PAUSE);
}
async function rcPause(){
  if (!Ed.open || document.hidden) return;
  if (RC.next){ const n = RC.next; RC.next = null; rcShow(n.note); }
  const text = rcText($("edText"));
  if (!text){ rcPaint(null); RC.asked = ""; return; }
  const a = rcWords(text), b = rcWords(RC.asked);
  let changed = 0; for (const w of a) if (!b.has(w)) changed++; for (const w of b) if (!a.has(w)) changed++;
  if (changed < RC_NEW) return;
  const wait = RC.at + RC_GAP - Date.now();
  if (wait > 0){ RC.timer = setTimeout(rcPause, wait); return; }
  RC.at = Date.now(); RC.asked = text;
  const gen = ++RC.gen; let r;
  try { r = await api("/recall", {method:"POST", body:{ text, note_id:Ed.noteId, seen:[...RC.seen], showing:RC.note?.id }}); }
  catch(e){ return; }                                  // no server, or an older one: there is just no line
  if (gen !== RC.gen || !Ed.open) return;
  if (Date.now() - RC.key < 500) RC.next = r;          // writing again: it can wait for the next pause
  else rcShow(r.note);
}
function rcShow(n){
  if (n && RC.note && n.id === RC.note.id) return;     // the same line stays as it is
  if (n && RC.seen.has(n.id)) return;
  rcPaint(n || null);
}
function rcAnswer(what){
  const n = RC.note; if (!n) return null;
  RC.seen.add(n.id);
  if (n.recall_id) api(`/recall/${n.recall_id}/${what}`, {method:"POST"}).catch(()=>{});
  rcPaint(null);
  return n;
}
async function rcOpen(){
  const ta = $("edText"); RC.sel = [ta.selectionStart, ta.selectionEnd];
  const n = RC.note; if (!n) return;
  let full; try { full = await api("/notes/" + n.id); }
  catch(e){ toast("That note couldn't be opened", "err"); return; }
  if (!Ed.open) return;
  rcAnswer("opened"); RC.peek = n; ta.blur();
  $("pkDate").textContent = "Older note, " + rcDate(n.at);
  $("pkBody").innerHTML = `<h2 class="pk-t">${esc(n.title)}</h2>
    ${n.passage ? `<div class="pk-part"><div class="pk-lbl">The part that fits</div>${mdLite(n.passage)}</div>` : ""}
    <div class="ntext">${mdLite(full.body || "", full.attachments)}</div>`;
  $("pkBody").scrollTop = 0; $("peekSheet").classList.add("on");
}
function rcClosePeek(){
  $("peekSheet").classList.remove("on"); RC.peek = null;
  if (!Ed.open) return;
  const ta = $("edText"); ta.focus({preventScroll:true});
  if (RC.sel) try { ta.setSelectionRange(...RC.sel); } catch(e){}
}
document.addEventListener("input", e=>{ if (e.target.id === "edText") rcTyped(); });
// A tap on the line must not take the keyboard down before we know where the cursor was.
document.addEventListener("pointerdown", e=>{ if (e.target.closest && e.target.closest("#recall")) e.preventDefault(); });
document.addEventListener("mousedown", e=>{ if (e.target.closest && e.target.closest("#recall")) e.preventDefault(); });
document.addEventListener("click", async e=>{
  const t = e.target; if (!t.closest) return;
  if (t.closest("#rcX")){ rcAnswer("dismissed"); return; }
  if (t.closest("#rcGo")){ rcOpen(); return; }
  if (t.closest("#pkBack") || t.closest("#pkDone")){ rcClosePeek(); return; }
  if (t.closest("#pkOpen")){
    const id = RC.peek && RC.peek.id; if (!id) return;
    $("peekSheet").classList.remove("on"); RC.peek = null;
    await closeEditor();                               // saves what you wrote; stays open if it couldn't
    if (!Ed.open) await openDetail(id);
  }
});

/* Settings: how it has done, and whether it is keeping quiet. */
async function recallStatusSoon(){
  const el = $("recallStatus"); if (!el || (_prefs.recall||"on") !== "on") return;
  let s; try { s = await api("/recall"); } catch(e){ return; }
  const at = $("recallStatus"); if (!at) return;
  if (!s.ready){ at.textContent = "Waiting for the search model that reads Telugu and English."; return; }
  if (s.quiet_until){
    at.innerHTML = `Quiet until ${esc(rcDate(s.quiet_until))}: you closed the last few. <button class="set-mini-b" id="recallAgain">Show them again</button>`;
    return;
  }
  at.textContent = s.shown ? `Last 30 days: ${s.shown} shown, ${s.opened} opened, ${s.dismissed} closed.` : "Nothing shown yet.";
}
document.addEventListener("click", e=>{ if (e.target.id === "recallAgain") saveSetting("recall", "on"); });
