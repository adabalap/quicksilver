/* ═════════ Ask your notes ═════════
   Enter in the search bar while Ask mode is on posts the question, shows a
   thinking state immediately, then waits for the daemon's answer to arrive
   over the SSE channel (connectSSE's "ask_answered" listener below) — the
   same live-push path enrichment already uses, not a poll from the client. */
/* The answer normally arrives over SSE, but a push can be lost (tunnel buffering,
   a dropped connection, the app backgrounded while the keyboard was up) and the
   agent has ALREADY saved the answer by then. So a pending turn also polls the
   saved request — the SSE push is the fast path, this is the guarantee. */
function applyAskResult(turn, d){
  if (!turn || turn.status !== "pending") return;       // already settled (SSE and poll can both land)
  if (d.status !== "done" && d.status !== "error") return;
  turn.status = d.status; turn.answer = d.answer;
  turn.citedIds = d.cited_note_ids || []; turn.refs = d.refs || null; turn.error = d.error;
  if (d.retrieved && d.retrieved.length) turn.retrieved = d.retrieved;
  renderAskPanel();
}
async function pollAsk(turn){
  if (!turn || !turn.id || turn.status !== "pending") return;
  try { applyAskResult(turn, await api("/ask/"+turn.id)); } catch(e){ /* transient; next tick retries */ }
}
// The backup check slows down while the live channel is up -- the answer will
// almost always be pushed -- from 3 s to at most 15 s. A long write used to be
// checked every 3 s for up to 20 minutes (400 wake-ups); with the channel down
// it still checks every 3 s, and coming back to the app checks at once.
const ASK_GAP_MIN = 3000, ASK_GAP_MAX = 15000;
function askPollGap(prev, live){ return live ? Math.min(ASK_GAP_MAX, Math.round(prev * 1.5)) : ASK_GAP_MIN; }
function watchAsk(turn){
  const t0 = Date.now(); let gap = ASK_GAP_MIN;
  const tick = async ()=>{
    if (S.askActive !== turn || turn.status !== "pending") return;      // answered, superseded or dismissed
    if (!document.hidden) await pollAsk(turn);
    if (turn.status !== "pending") return;
    if (Date.now()-t0 > (turn.kind==="write" ? 1200000 : 180000)){
      turn.status = "error";
      turn.error = "This is taking longer than expected. The agent may be busy or offline — your question is saved; try again in a moment.";
      renderAskPanel(); return; }
    gap = askPollGap(gap, typeof sseLive !== "undefined" && sseLive);
    setTimeout(tick, gap);
  };
  setTimeout(tick, 4000);
}
document.addEventListener("visibilitychange", ()=>{
  if (!document.hidden && S.askActive && S.askActive.status === "pending") pollAsk(S.askActive);
});
async function askQuestion(question, follow, scope, opts){
  opts = opts || {};
  question = (question||"").trim();
  if (!question && !scope) return;
  $("feed").style.display = "none";
  $("homeStrips").style.display = "none";
  $("askPanel").classList.add("on");
  if (!follow) S.askThread = [];
  // The conversation so far (last 2 answered turns) rides along so the server
  // can resolve "and the other one?" and keep the previous answer's notes in play.
  // (kind is read first: a follow-up used to touch it before it existed, and threw.)
  const kind = opts.kind || S.askKind;
  const hist = (follow && kind!=="write") ? S.askThread.filter(t=>t.status==="done" && t.answer).slice(-2)
      .map(t=>({question:t.question, answer:t.answer, cited_note_ids:t.citedIds||[]})) : [];
  const turn = { id:null, question: question || (scope ? "A note from " + scopeWords(scope) : ""), kind, status:"pending",
                 retrieved:[], notes:null, moreOpen:false, notesOpen:false, refs:null, citedIds:[], scope:null,
                 exact:!!opts.exact };
  S.askThread.push(turn);
  if (S.askThread.length > 4) S.askThread.shift();
  S.askActive = turn;
  renderAskPanel();
  if (follow) document.getElementById("askTurn"+(S.askThread.length-1))
      ?.scrollIntoView({block:"start",behavior:"smooth"});
  try {
    const res = await api("/ask", { method:"POST", body: scope ? { question, mode:"write", scope }
                                                         : { question, history:hist, mode:kind,
                                                             exact:!!opts.exact, intent:opts.intent||undefined } });
    if (S.askActive !== turn) return; // superseded / dismissed
    turn.id = res.request_id;
    turn.retrieved = res.retrieved || [];
    turn.window = res.window || null;
    turn.period = res.period || null;
    turn.scope = res.scope || null;
    turn.notes = Array.isArray(res.notes) ? res.notes : null;
    turn.intent = res.intent || null;
    turn.searchedFor = res.searched_for || null;
    if (res.status === "done"){
      turn.status = "done"; turn.answer = res.answer;
      turn.citedIds = res.cited_note_ids || [];
    }
    renderAskPanel();
    if (turn.status === "pending") watchAsk(turn);
  } catch(e){
    if (S.askActive !== turn) return;
    turn.status = "error";
    turn.error = e?.offline
      ? "You're offline — Ask needs the on-device agent running."
      : "Couldn't reach the agent. Is it running?";
    renderAskPanel();
  }
}
/* Search / Ask mode plumbing (one place, so header, switch, clear and send stay in sync). */
function srchGrow(){ const t=$("srchIn"), cap = matchMedia("(min-width:900px)").matches ? 42 : 104;   // desktop: never taller than the 62px header
  t.style.height="auto"; t.style.height=Math.min(t.scrollHeight, cap)+"px"; }
function srchSync(){
  document.body.classList.toggle("asking", !!S.askMode);
  const open = $("srchWrap").classList.contains("on");
  document.querySelector(".hdr").classList.toggle("searching", open);
  $("srchModes").classList.toggle("on", open);
  const has = !!$("srchIn").value;
  $("srchClr").hidden = !has;
  $("askGo").hidden = !(S.askMode && has);
  $("srchWrap").classList.toggle("ask", !!S.askMode);
  $("srchModes").querySelectorAll("button").forEach(b=>b.classList.toggle("on", (b.dataset.mode==="ask")===!!S.askMode));
  $("srchIn").enterKeyHint = S.askMode ? "send" : "search";
  srchGrow();
}
function setSearchOpen(open){
  $("srchWrap").classList.toggle("on", open);
  if (open) $("srchIn").focus();
  else { S.q=""; $("srchIn").value=""; exitAskMode(); loadNotes(); $("srchIn").blur(); }
  srchSync();
}
function setAskMode(on){
  S.askMode = !!on;
  $("askToggle").classList.toggle("on", S.askMode);
  if (S.askMode){
    $("srchIn").placeholder = ASK_KIND_INFO[S.askKind].ph;
    $("srchWrap").classList.add("on");
    showAskHint();
    $("srchIn").focus();
  } else exitAskMode();
  srchSync();
}
const ASK_EXAMPLES = {
  notes: ["When is my next appointment?", "What did I note about travel plans?", "Summarise my notes from last week"],
  chat:  ["Explain how DNF differs from RPM", "Give me 5 ideas for a weekend project", "Help me word a polite reminder email"],
  write: ["Write a one-page summary of my notes from this month", "Draft a blog post from my notes on ", "Write a guide from my notes on "]
};
/* Examples name the person's own subjects (their most used tags), not somebody else's:
   the screen suggested "cloud costs" and "travel" to people with neither. */
S.topTags = S.topTags || [];
async function loadTopTags(){
  try { S.tagList = ((await api("/tags")).tags || []); } catch(e){ S.tagList = S.tagList || []; }
  S.topTags = S.tagList.filter(t=>t.count >= 3).map(t=>t.tag);
  return S.topTags;
}
function askExamples(kind){
  const tt = S.topTags, ex = ASK_EXAMPLES[kind].slice();
  if (kind === "write"){
    if (tt.length < 2) return [ex[0]];
    return [ex[1] + tt[0], ex[2] + tt[1], ex[0]];
  }
  if (kind === "notes" && tt.length) ex[1] = "What did I note about " + tt[0] + "?";
  return ex;
}
const ASK_KIND_INFO = {
  notes: {ph:"Ask anything about your notes…", h:"Ask your notes", p:"Answers come from your own notes, on this phone, with the sources shown."},
  chat:  {ph:"Ask the model anything…", h:"Chat with the model", p:"A plain prompt to the on-device model. Your notes are not used."},
  write: {ph:"What should I write from your notes?", h:"Write from your notes", p:"Describe a blog post, white paper, guide or summary. It is written only from your matching notes, section by section, so it can take a few minutes."}
};
function askKindsHtml(){
  return `<div class="ask-kinds" role="tablist">${[["notes","Notes"],["chat","Chat"],["write","Write"]].map(([k,l])=>
    `<button type="button" data-kind="${k}" class="${S.askKind===k?"on":""}">${l}</button>`).join("")}</div>`;
}
function setAskKind(k){
  if (!ASK_KIND_INFO[k] || S.askKind===k) return;
  S.askKind = k; S.askActive = null; S.askThread = [];
  $("srchIn").placeholder = ASK_KIND_INFO[k].ph;
  showAskHint();
}
function showAskHint(){
  if (S.askThread && S.askThread.length) return;
  const p = $("askPanel");
  p.classList.add("on");
  $("feed").style.display = "none"; $("homeStrips").style.display = "none";
  const ki = ASK_KIND_INFO[S.askKind];
  p.innerHTML = `${askKindsHtml()}<div class="ask-empty"><h4>${ki.h}</h4>
    <p>${ki.p}</p>
    <div class="eg">${askExamples(S.askKind).map(q=>`<button type="button" data-eg="${esc(q)}">${esc(q)}</button>`).join("")}</div>
    ${S.askKind==="write" ? scopePickHtml() : ""}</div>`;
  if (S.askKind==="write") scopePreview();
  if (!S.tagList && NET.online) loadTopTags().then(()=>{      // first time: the examples follow in a moment
    const eg = p.querySelector(".ask-empty .eg");
    if (eg && !(S.askThread && S.askThread.length)) eg.innerHTML = askExamples(S.askKind).map(q=>`<button type="button" data-eg="${esc(q)}">${esc(q)}</button>`).join("");
  });
}

/* Write from tags: pick notes by tag rather than by search. A term matches every
   tag containing it ("work" → #work, #work-travel); Any or All of the terms.
   What to write is the text in the box above; empty, it drafts a note that
   brings the notes together. */
S.askScope = S.askScope || { tags: [], match: "any" };
function scopeWords(sc){
  const ts = (sc.terms || sc.tags || []).map(t=>"#"+t);
  return (ts.length > 1 ? "tags containing " : "a tag containing ") + ts.join(sc.match==="all" ? " and " : " or ");
}
function scopePickHtml(){
  const sc = S.askScope;
  return `<section class="asp" aria-label="Write from tags">
    <h5>Or write from tags</h5>
    <label class="asp-in"><span>#</span><input id="aspIn" type="text" inputmode="text" autocomplete="off"
      placeholder="${esc(S.topTags.slice(0,2).join(", ") || "work, home")}" value="${esc(sc.tags.join(", "))}" aria-label="Tags to write from"/></label>
    <div class="asp-mode" role="radiogroup" aria-label="Which notes">
      <button type="button" role="radio" data-asp-match="any" aria-checked="${sc.match!=="all"}" class="${sc.match!=="all"?"on":""}">Any of these</button>
      <button type="button" role="radio" data-asp-match="all" aria-checked="${sc.match==="all"}" class="${sc.match==="all"?"on":""}">All of these</button>
    </div>
    <div class="asp-prev" id="aspPrev" aria-live="polite"></div>
    <button type="button" class="asp-go" id="aspGo" disabled>Draft a note</button>
  </section>`;
}
/* "nagaram hc, work" → ["nagaram hc", "work"]. A tag can have spaces in it, so a space only
   separates when the words together are not (the start of) one of the person's tags. */
function scopeTerms(text){
  const known = (S.tagList||[]).map(t=>t.tag.toLowerCase()), out = [];
  (text||"").split(/[,#\n]+/).forEach(part=>{
    const p = part.replace(/\s+/g," ").trim().toLowerCase(); if (!p) return;
    if (!p.includes(" ") || known.some(k=>k.includes(p))) out.push(p);
    else out.push(...p.split(" "));
  });
  return [...new Set(out)].slice(0, 8);
}
let _aspT = 0, _aspSeq = 0;
async function scopePreview(){
  const prev = $("aspPrev"), go = $("aspGo");
  if (!prev) return;
  const sc = S.askScope, seq = ++_aspSeq;
  if (!sc.tags.length){
    // Nothing typed yet: offer the most used tags to start from.
    try {
      await loadTopTags(); const top = (S.tagList || []).slice(0, 10);
      if (seq !== _aspSeq) return;
      prev.innerHTML = top.length ? `<div class="asp-tags">${top.map(t=>
        `<button type="button" data-asp-add="${esc(t.tag)}">#${esc(t.tag)} <span>${t.count}</span></button>`).join("")}</div>` : "";
    } catch(e){ prev.innerHTML = ""; }
    go.disabled = true; go.textContent = "Draft a note";
    return;
  }
  try {
    const q = sc.tags.map(t=>"t="+encodeURIComponent(t)).join("&");
    const r = await api(`/tags/scope?${q}&match=${sc.match}`);
    if (seq !== _aspSeq) return;
    prev.innerHTML = r.notes
      ? `<p>${r.notes} note${r.notes>1?"s":""}${r.notes > r.reads ? ` (the newest ${r.reads} are read)` : ""}</p>
         <div class="asp-tags">${r.tags.map(t=>`<span>#${esc(t.tag)} <span>${t.count}</span></span>`).join("")}</div>`
      : `<p>No notes have ${esc(scopeWords(r))}.</p>`;
    go.disabled = !r.notes;
    go.textContent = r.notes ? `Draft a note from ${r.notes} note${r.notes>1?"s":""}` : "Draft a note";
  } catch(e){
    if (seq !== _aspSeq) return;
    prev.innerHTML = `<p>Couldn't reach the app to count notes.</p>`; go.disabled = true;
  }
}
document.addEventListener("input", e=>{
  if (e.target.id !== "aspIn") return;
  S.askScope.tags = scopeTerms(e.target.value);
  clearTimeout(_aspT); _aspT = setTimeout(scopePreview, 250);
});
document.addEventListener("click", e=>{
  const m = e.target.closest("[data-asp-match]");
  if (m){ S.askScope.match = m.dataset.aspMatch;
    document.querySelectorAll("[data-asp-match]").forEach(b=>{ const on = b===m; b.classList.toggle("on", on); b.setAttribute("aria-checked", on); });
    scopePreview(); return; }
  const a = e.target.closest("[data-asp-add]");
  if (a){ const t = a.dataset.aspAdd; if (!S.askScope.tags.includes(t)) S.askScope.tags.push(t);
    $("aspIn").value = S.askScope.tags.join(", "); scopePreview(); return; }
  if (e.target.closest("#askItem")){ closeMenu(); closeOverlays(); switchView("vNotes"); setAskKind("notes"); setAskMode(true); return; }
  // The menu's "Write from tags": straight to Write, at the tag box.
  if (e.target.closest("#draftTagsItem")){
    closeMenu(); setAskMode(true); setAskKind("write"); showAskHint();
    setTimeout(()=>{ const i = $("aspIn"); if (i){ i.scrollIntoView({block:"center"}); i.focus(); } }, 60);
    return;
  }
  if (e.target.closest("#aspGo") && !$("aspGo").disabled){
    askQuestion($("srchIn").value, false, { tags: S.askScope.tags.slice(), match: S.askScope.match });
  }
});
function exitAskMode(){
  S.askMode = false; S.askActive = null; S.askThread = [];
  $("homeStrips").style.display = "";
  $("askToggle").classList.remove("on");
  $("askPanel").classList.remove("on"); $("askPanel").innerHTML = "";
  $("feed").style.display = "";
  $("srchIn").placeholder = "Search…";
  srchSync();
}
/* Reference cards for an Ask answer. The server sends `refs` (snippet, matched
   terms, support level); if it didn't (older payload / offline refetch) build a
   plain equivalent from what we already hold so cited notes always show. */
function askRefs(a){
  if (Array.isArray(a.refs) && a.refs.length) return a.refs;
  const cited = a.citedIds || [];
  return (a.retrieved||[]).map((ex,i)=>({n:i+1, id:ex.id, title:ex.title||"Untitled",
      date:ex.date, tags:ex.tags||[], relevance:ex.score,
      snippet:(ex.text||"").slice(0,200), terms:[], level:"partial"}))
    .filter(r=>cited.includes(r.id));
}
function askHl(text, terms){
  const safe = esc(text||"");
  const ts = (terms||[]).filter(t=>t && t.length>=3 && !/^(amp|lt|gt|quot|apos|39)$/i.test(t))
      .sort((x,y)=>y.length-x.length).map(t=>esc(t).replace(/[.*+?^${}()|[\]\\]/g,"\\$&"));
  if (!ts.length) return safe;
  return safe.replace(new RegExp(ts.join("|"),"gi"), m=>`<mark>${m}</mark>`);
}
function askDate(d){
  try { const t = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(d||"") ? d : (d||"").replace(" ","T")+"Z");
    if (isNaN(t)) return "";
    // Older than ~10 months: the year is the point ("24 Oct 2025"), not noise.
    const opt = Date.now()-t > 300*864e5 ? {day:"numeric",month:"short",year:"numeric"} : {day:"numeric",month:"short"};
    return t.toLocaleDateString("en-IN",opt); } catch(e){ return ""; }
}
// How well a source backs the sentence that cites it, in words. The old card
// also showed a "% match" that was a relative retrieval rank (the top sources
// always read 100%), right beside "weak support": two numbers that disagreed.
// No label when the check can't judge (a note in another script than the answer).
const REF_LEVEL = {
  strong: ["rc-ok",   "Backs this",           "Most of the cited sentence's key words are in this note"],
  partial:["rc-part", "Partly backs this",    "Some of the cited sentence's key words are in this note"],
  weak:   ["rc-weak", "Barely mentions this", "Few of the cited sentence's key words are in this note"],
};
function askRefCard(r, t){
  const lv = REF_LEVEL[r.level];
  const sn = (r.snippet||"").toLowerCase();
  const tags = (r.tags||[]).filter(x => !sn.includes("#"+String(x).toLowerCase())).slice(0,3);
  return `<div class="ask-ref-card" id="askRef${t}-${r.n}" data-id="${esc(r.id)}">
    <div class="rc-top"><span class="rc-n">${r.n}</span><span class="rc-t">${esc(r.title||"Untitled")}</span>
      <span class="rc-d">${esc(askDate(r.date))}</span></div>
    ${r.snippet ? `<div class="rc-sn">${askHl(r.snippet, r.terms)}</div>` : ""}
    <div class="rc-meta">${lv?`<span class="${lv[0]}" title="${lv[2]}">${lv[1]}</span>`:""}
      ${tags.map(x=>`<span class="rc-tag">#${esc(x)}</span>`).join("")}</div>
  </div>`;
}
/* What a note's label means, the same on every question: it comes from what
   the note contains, not from where it ranked (the old "100%" was a rank). */
const NOTE_LEVEL = {
  strong:  ["an-strong",  "Strong match", "Has most of what you asked about"],
  related: ["an-related", "Related",      "Has some of what you asked about, or is close in meaning"],
};
// "Notes on this": the notes the answer reads, shown before it arrives. For a
// find they are the answer, with the passage that matched.
function askNotesHtml(a, t, full, head){
  const ns = a.notes || [];
  if (!ns.length) return "";
  const cap = full || a.notesOpen ? ns.length : 3;
  const rows = ns.slice(0, cap).map(n=>{
    const lv = NOTE_LEVEL[n.level];
    const open = (n.open||[]).length ? `<ul class="an-open">${n.open.slice(0,5).map(x=>`<li>${esc(x)}</li>`).join("")}${
      (n.open_total||0) > 5 ? `<li class="more">and ${n.open_total-5} more</li>` : ""}</ul>` : "";
    return `<button type="button" class="ask-note" data-id="${esc(n.id)}">
      <span class="an-top"><span class="an-t">${esc(n.title||"Untitled")}</span>${lv ? `<span class="${lv[0]}" title="${lv[2]}">${lv[1]}</span>` : ""}</span>
      ${full && n.snippet ? `<span class="an-sn">${askHl(n.snippet, n.terms)}</span>` : ""}${open}
      ${n.changed ? `<span class="an-late">Changed on ${esc(askDate(n.changed.at))}: ${esc(n.changed.after)}</span>` : ""}
      <span class="an-d">${esc(askDate(n.date))}</span></button>`;
  }).join("");
  const more = ns.length > cap ? `<button class="ask-more" data-t="${t}" data-act="more-notes">${ns.length-cap} more note${ns.length-cap>1?"s":""}</button>` : "";
  return `<div class="ask-notes">${full ? "" : `<div class="ask-refs-h">${head||"Notes on this"}</div>`}${rows}${more}</div>`;
}
/* One question + its answer card. `t` is the turn's position in the thread, so
   element ids (and the marker → card jump) stay unique across turns. */
function askTurnHtml(a, t){
  let body;
  const notesMode = a.kind!=="write" && a.kind!=="chat";
  // Which dates "two weeks back" was taken to mean, or that it had to look elsewhere.
  const when = a.period && (a.notes||[]).length ? `<div class="ask-fixed ask-when">${a.period.elsewhere
    ? `Nothing on this ${esc(a.period.label)}, so these are from other times` : `Notes ${/^(today|yesterday)$/.test(a.period.label) ? "from " : ""}${esc(a.period.label)}`}</div>` : "";
  const fixed = when + (a.searchedFor && !a.exact
    ? `<div class="ask-fixed">Also searched for <b>${esc(a.searchedFor)}</b>
         <button type="button" class="ask-link" data-ask-exact="${t}">Search only what I typed</button></div>` : "");
  if (a.status === "pending"){
    const strip = notesMode ? askNotesHtml(a, t, false) : "";
    const checklist = !strip ? (a.retrieved||[]).map((ex,i)=>
      `<li style="animation-delay:${i*0.15}s"><span class="tick">✓</span>${esc(ex.title||"Untitled")}</li>`
    ).join("") : "";
    body = strip + (checklist ? `<ul class="ask-check">${checklist}</ul>` : "")
      + `<div class="ask-think"><span class="ask-dot"></span><span class="ask-dot"></span><span class="ask-dot"></span>
         ${a.kind==="write" ? "Writing from your notes — this can take a few minutes…"
           : a.kind==="chat" ? "Thinking…" : ((strip||checklist) ? "Reading these notes…" : "Reading your notes…")}</div>`;
  } else if (a.status === "error"){
    body = `<div class="ask-a err">${esc(a.error||"Something went wrong.")}</div>`;
  } else if (a.intent === "find"){
    const ns = a.notes || [];
    body = `<div class="ask-found">${esc(a.answer||"")}</div>` + askNotesHtml(a, t, true)
      + `<div class="ask-next">${ns.length ? `<button type="button" class="ask-chip-b" data-ask-these="${t}">Ask about these</button>` : ""}
           <button type="button" class="ask-chip-b" data-ask-beyond="${t}">Ask beyond my notes</button></div>`;
  } else {
    const refs = askRefs(a);
    // Number sources 1, 2, 3 in the order the answer cites them (the model's own
    // numbers are positions in what it was given, so an answer could open on "3").
    const order = [];
    (a.answer||"").replace(/\[(\d+(?:\s*[,;]\s*\d+)*)\]/g, (m, g)=>{ g.split(/[,;]/).forEach(x=>{ const n=+x.trim(); if (!order.includes(n)) order.push(n); }); return m; });
    refs.forEach(r=>{ if (!order.includes(r.n)) order.push(r.n); });
    const shownN = {}; order.forEach((n,i)=>{ shownN[n] = i+1; });
    const byN = {}; refs.forEach(r=>{ byN[r.n] = r; });
    const sorted = refs.slice().sort((x,y)=>shownN[x.n]-shownN[y.n]).map(r=>Object.assign({}, r, {n: shownN[r.n]}));
    const rich = a.kind==="write" || a.kind==="chat";
    const ansHtml = (rich ? mdLite(a.answer||"") : esc(a.answer||"")).replace(/(\s*)\[(\d+(?:\s*[,;]\s*\d+)*)\]/g, (m,sp,g)=>
      g.split(/[,;]/).map(x=>+x.trim()).filter(n=>byN[n]).map(n=>
        `<sup><button class="ask-ref" data-t="${t}" data-n="${shownN[n]}" aria-label="Source ${shownN[n]}">${shownN[n]}</button></sup>`).join("") || sp);
    const shown = a.moreOpen ? sorted : sorted.slice(0,3);
    const cards = shown.map(r=>askRefCard(r,t)).join("");
    const more = (sorted.length>3 && !a.moreOpen)
      ? `<button class="ask-more" data-t="${t}" data-act="more-refs">+${sorted.length-3} more source${sorted.length-3>1?"s":""}</button>` : "";
    // The notes it read but didn't cite, by label (no rank-based % any more).
    const citedSet = new Set(refs.map(r=>r.id));
    const rest = notesMode ? (a.notes||[]).filter(n=>!citedSet.has(n.id)) : [];
    const restHtml = rest.length ? askNotesHtml(Object.assign({}, a, {notes: rest}), t, false, a.period && !refs.length ? "The notes it read" : "Also on this") : "";
    const win = a.scope && a.scope.total
      ? `<div class="ask-scope">Written from ${a.scope.total > a.scope.shown ? `the ${a.scope.shown} newest of ${a.scope.total}` : `${a.scope.total}`} note${a.scope.total>1?"s":""} with ${esc(scopeWords(a.scope))}.</div>`
      : a.window && a.window.total > a.window.shown
      ? `<div class="ask-scope">Based on the ${a.window.shown} most recent of ${a.window.total} notes ${a.period ? esc(a.period.label) : "from that period"}.</div>` : "";
    body = `<div class="ask-a${rich?" md":""}">${ansHtml}</div>${win}`
         + (rich ? `<div class="ask-acts"><button type="button" data-ask-save="${t}">Save as note</button>
              <button type="button" data-ask-copy="${t}">Copy</button>
              <button type="button" data-ask-share="${t}">Share</button></div>` : "")
         + (cards ? `<div class="ask-refs-h">Sources</div><div class="ask-refs">${cards}</div>${more}` : "")
         + restHtml
         + (notesMode ? `<div class="ask-next"><button type="button" class="ask-chip-b" data-ask-beyond="${t}">Ask beyond my notes</button></div>` : "");
  }
  return `<div class="ask-turn" id="askTurn${t}"><div class="ask-q">“${esc(a.question)}”</div>${fixed}<div class="ask-card">${body}</div></div>`;
}
function renderAskPanel(){
  const panel = $("askPanel");
  const thread = S.askThread || [];
  if (!S.askActive || !thread.length){ panel.innerHTML = ""; panel.classList.remove("on","docked"); document.body.classList.remove("ask-docked"); return; }
  const keep = $("askFollowIn") ? $("askFollowIn").value : "";       // typed-but-unsent follow-up survives re-renders
  const hadFocus = document.activeElement && document.activeElement.id === "askFollowIn";
  const last = S.askActive;
  const canFollow = last.status === "done" && last.answer && last.kind!=="write";
  const sugg = ["Tell me more", "Summarise that", "Any dates or deadlines?", "What else is related?"];
  const follow = canFollow
    ? `<div class="ask-dock" id="askDock">
         <div class="ask-sugg">${sugg.map(q=>`<button type="button" data-sugg="${esc(q)}">${esc(q)}</button>`).join("")}</div>
         <form class="ask-follow" id="askFollow" autocomplete="off">
           <span class="af-ic" aria-hidden="true">✦</span>
           <input id="askFollowIn" type="text" placeholder="Ask a follow-up…" enterkeyhint="send" maxlength="500">
           <button type="submit" aria-label="Send follow-up">➤</button></form></div>` : "";
  panel.innerHTML = askKindsHtml() + thread.map((a,t)=>askTurnHtml(a,t)).join("") + follow;
  panel.classList.toggle("docked", !!canFollow);
  document.body.classList.toggle("ask-docked", !!canFollow);
  if (canFollow){ const d = $("askDock"); if (d) panel.style.setProperty("--askdock", d.offsetHeight+"px"); }
  if ($("askFollowIn")){ $("askFollowIn").value = keep; if (hadFocus) $("askFollowIn").focus(); }
}

// Fetch the next page and APPEND it — this is what lets the list grow past one
// page. Triggered by scrolling near the bottom. Skipped for search (its results
// are already the full set) and when a page is already in flight or everything
// is loaded. Appends to S.notes and to the DOM without rebuilding the list.
async function loadMore(){
  if (S.loadingMore) return;
  if (S.q) return;                               // search isn't paginated
  if (S.listView && S.listView!=="archived" && S.listView!=="hidden") return;
  if (S.loadedCount >= S.total) return;          // nothing more to load
  S.loadingMore = true;
  const gen = _loadGen;          // a new view or search started meanwhile -> this page belongs to the old list
  const box = $("masonryBox");
  if (box) box.insertAdjacentHTML("afterend",
    `<div id="moreSpin" class="more-spin"><div class="spinner"></div></div>`);
  try {
    const filt = (S.listView ? "&filter="+S.listView : "") + (filOn() ? "&"+filQS() : "");
    const res = await api(`/notes?limit=${PAGE}&offset=${S.loadedCount}${filt}`);
    if (gen !== _loadGen) return;
    const more = res.notes || [];
    S.total = res.total ?? S.total;
    // Guard against duplicates if the list shifted between pages.
    const have = new Set(S.notes.map(n=>n.id));
    const fresh = more.filter(n=>!have.has(n.id));
    S.notes = S.notes.concat(fresh);
    S.loadedCount += more.length;
    if (!S.q && S.listView==="" && !filOn()) S.viewCache[""] = S.notes;   // keep cache in sync
    // Append the new cards to the existing masonry, no full re-render.
    const box2 = $("masonryBox");
    if (box2 && fresh.length)
      box2.insertAdjacentHTML("beforeend",
        fresh.map((n,i)=>_cardHtml(n, S.loadedCount+i, false)).join(""));
  } catch(e){ /* leave it; next scroll retries */ }
  finally {
    $("moreSpin")?.remove();
    S.loadingMore = false;
  }
}
// Cheap equality check: same ids in the same order, same updated_at + status
// (the fields that would change what's rendered). Avoids a full re-render when
// a background fetch returns exactly what we already show.
function _sameNoteList(a, b){
  if (a.length !== b.length) return false;
  for (let i=0;i<a.length;i++){
    if (a[i].id !== b[i].id) return false;
    if (a[i].updated_at !== b[i].updated_at) return false;
    if (a[i].status !== b[i].status) return false;
    if (a[i].pinned !== b[i].pinned) return false;
  }
  return true;
}
async function loadActions(){
  const q = S.actionFilter ? ("?" + S.actionFilter) : "";
  try { S.actions = (await api("/actions" + q)).actions; }
  catch(e){ // offline: derive from mirrored notes, applying the same filter locally
    S.actions = [];
    const wk = Date.now() - 7*24*3600*1000;
    (await localNotes()).forEach(n=>(n.action_items||[]).forEach(a=>{
      const created = new Date(n.created_at||0).getTime();
      if (S.actionFilter==="done=1" && !a.done) return;
      if (S.actionFilter==="done=0" && a.done) return;
      if (S.actionFilter==="aging=1" && (a.done || created >= wk)) return;
      S.actions.push({...a, note_id:n.id, note_title:noteTitle(n),
        tags:(n.tags||[]).join(",")});
    }));
  }
  renderActions();
}
async function loadStats(){
  try { S.stats = await api("/stats?tz="+(-new Date().getTimezoneOffset())); }
  catch(e){ const ns = await localNotes();
    S.stats = { total_notes:ns.length,
      approved:ns.filter(n=>n.status==="approved").length,
      pending:ns.filter(n=>n.status==="pending").length,
      action_pending:ns.reduce((a,n)=>a+(n.action_items||[]).filter(x=>!x.done).length,0),
      agent_alive:false }; }
  renderStats();
  if (!S._verAt || Date.now()-S._verAt > 60000){ S._verAt = Date.now(); loadVersion(); }
}
// Real version info (app release · build stamp · agent) for the drawer footer.
// Cached so the drawer still shows something sensible offline.
const API_NEED = 11;    // keep in step with API_LEVEL (server/system.py); api_level_test asserts it
async function loadVersion(){
  let v = null;
  try { v = await api("/version"); lsSet("hg_version", JSON.stringify(v));
    // The page is served from disk but the server is a running process: after an update the
    // two can be out of step (new page, old server). Say so, instead of features silently failing.
    if ((v.api||0) < API_NEED && !$("skewBar")){
      const b = document.createElement("div"); b.id = "skewBar";
      b.style.cssText = "position:fixed;left:0;right:0;top:0;z-index:9999;background:#b45309;color:#fff;padding:10px 14px;font:600 13px/1.4 system-ui;display:flex;gap:10px;align-items:center";
      // Deliberately does not list which features are missing: that list was
      // written for one release, went stale the next, and the instruction is
      // the same whatever is missing.
      b.innerHTML = '<span style="flex:1">This page is newer than the server, so some actions will fail. Stop and start hg_ui (python3 app.py).</span><button style="background:none;border:1px solid #fff;color:#fff;border-radius:8px;padding:4px 10px" aria-label="Dismiss">✕</button>';
      b.querySelector("button").onclick = ()=>b.remove();
      document.body.appendChild(b);
    } }
  catch(e){ try { v = JSON.parse(localStorage.getItem("hg_version")||"null"); } catch(_){} }
  if (!v) return;
  // One line: the version, and the agent's only when the two differ (an update half done).
  // Build stamp, models and backup commands are in System health.
  const ft = $("verFoot");
  if (ft) ft.textContent = "Version " + v.app + (v.agent && v.agent !== v.app ? ` (agent ${v.agent})` : "")
                         + " · backed up daily";
}
async function refreshAll(){ await Promise.all([loadNotes(), loadStats(), loadHome()]); }
