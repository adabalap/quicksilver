// 93-arrived.js — the Arrived inbox (saves from Medha, texts worth keeping).
// Split from 92-pulse.js: it is its own feature, opened from the dashboard.
// Uses fuDay (92-pulse.js), relTime/esc/svgIcon/_localISO (00-util.js).

// ── Arrived: what came in from outside, with a suggestion for each ───────────
// Saves from Medha's brief and texts worth keeping land here. For each one the
// agent has written a proposal -- add these to your Groceries list, remind you
// on Saturday, link this to your Hampi note -- and the card leads with it as
// one button, with the reason under it. The plain choices stay below, so a
// wrong suggestion costs one tap more, never a dead end. What the agent did
// by itself (a train, a delivery) is listed first, with Undo.
function svSuggest(it){ return (it.lines||0) >= 2 ? "checklist" : "note"; }
function svDayWords(d){ return d ? new Date(d+"T12:00:00").toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"}) : ""; }
const SV_WORDS = {
  append: (p) => p.items ? (p.items.length
      ? `Add ${p.items.length} item${p.items.length===1?"":"s"} to ${p.note_title}` : `Already on ${p.note_title}`)
    : `Add to ${p.note_title}`,
  link: (p) => `Save, linked to ${p.note_title}`,
  reminder: (p) => `Remind me ${svDayWords(p.date)}`,
  task: () => "Save as a task",
  checklist: (p, it) => `Save as a checklist${it.lines>=2?` · ${it.lines} items`:""}`,
  note: () => "Save as a note"};
function svPrimary(it){
  const p = it.proposal, words = p && SV_WORDS[p.kind] && SV_WORDS[p.kind](p, it);
  if (!words) return "";
  const fp = esc(it.fp);
  return `<button class="sv-go" data-sv-as="${p.kind}" data-sv-fp="${fp}"
      ${p.note_id?`data-sv-note="${esc(p.note_id)}"`:""} ${p.date?`data-sv-day="${esc(p.date)}"`:""}>${esc(words)}</button>
    ${p.why?`<div class="sv-why">${p.by==="model"?svgIcon("sparkle",13)+" ":""}${esc(p.why)}</div>`:""}`;
}
// The first link Medha found (the row's own tap target first), so a pay link
// or a ticket opens from the card. http(s) only, checked here again because
// this is the line that turns it into something a tap follows.
function svLink(it){
  const m = it.meta || {};
  const u = [m.link, ...(m.links||[])].find(x => typeof x === "string" && /^https?:\/\//i.test(x));
  if (!u) return "";
  let host = ""; try { host = new URL(u).hostname.replace(/^www\./, ""); } catch(_){ return ""; }
  return `<a class="sv-link" href="${esc(u)}" target="_blank" rel="noopener noreferrer">Open ${esc(host)} ↗</a>`;
}
function svFrom(it){
  if (it.source === "share") return "You shared" + (it.origin && it.origin !== "Shared" ? " from " + it.origin : "");
  if (it.source !== "sms") return it.origin || "A notification";
  return "Text from " + (it.origin || (it.meta && it.meta.personal ? "a person" : "a business"));
}
function svCard(it){
  const p = it.proposal, fp = esc(it.fp);
  const sug = p ? "" : svSuggest(it);
  const chip = (as, label) => `<button class="sv-k${as===sug?" sug":""}" data-sv-as="${as}" data-sv-fp="${fp}">${label}</button>`;
  const when = it.posted_at ? relTime(it.posted_at) : "";
  const personal = !!(it.meta && it.meta.personal);
  // The title box holds the proposal's title when there is one: that is what
  // will be saved, and it stays editable. An append keeps the original, since
  // nothing is titled when lines join a list.
  const title = p && p.title && p.kind !== "append" ? p.title : (it.title||"");
  return `<div class="sv-card${personal?" personal":""}" data-sv="${fp}">
    <div class="sv-meta">${esc(svFrom(it))}${when?` · ${esc(when)}`:""}${personal?` <span class="sv-tag">personal</span>`:""}</div>
    <input class="sv-title" value="${esc(title)}" placeholder="Untitled"
      aria-label="Title, which you can change before choosing" maxlength="200">
    ${it.body ? `<div class="sv-body">${esc(it.body)}</div>` : ""}
    ${it.truncated ? `<div class="sv-cut">Medha kept the first part only — the message was longer.</div>` : ""}
    ${svLink(it)}
    ${it.source === "share" ? `<button class="sv-go" data-si-reopen="${fp}">${svgIcon("search", 16)} Add to a note…</button>
      <div class="sv-or">Or save it as</div>` : svPrimary(it)}
    ${p && it.source !== "share" ?`<div class="sv-or">Or save it as</div>`:""}
    <div class="sv-kinds" role="group" aria-label="Save it as">
      ${chip("note","Note")}
      ${chip("checklist", it.lines>=2
          ? `Checklist<span class="sv-k-n">${it.lines} items</span>` : "Checklist")}
      <label class="sv-k sv-when">Reminder<input type="date"
        data-sv-date="${fp}" min="${_localISO(new Date())}" aria-label="Remind me on a day you pick"></label>
      ${chip("task","Task")}
    </div>
    <button class="sv-drop" data-sv-as="discard" data-sv-fp="${fp}">Discard</button>
  </div>`;
}
function svDone(list){
  if (!list || !list.length) return "";
  return `<section class="sv-done" aria-label="Done for you"><div class="sv-done-h">Done for you</div>
    ${list.map(x=>`<div class="sv-done-r">
      <div class="sv-done-t"><div>${esc(x.title||"Reminder")}</div>
        <div class="sv-done-s">${esc(x.why||"")}${x.origin?` · ${esc(x.origin)}`:""}</div></div>
      <button class="sv-undo" data-sv-undo="${esc(x.fp)}" aria-label="Undo: ${esc(x.title||"this")}">Undo</button></div>`).join("")}
    <div class="sv-done-n">Undo one, and texts like it from that sender will wait for you instead.</div></section>`;
}
async function showSaved(){
  let sheet = $("svSheet");
  if (!sheet){
    sheet = document.createElement("div");
    sheet.className = "sheet"; sheet.id = "svSheet";
    sheet.innerHTML = `<div class="sh-hd">
      <button class="ibtn" id="svBack" aria-label="Back">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>
      </button><span class="sh-t">Arrived</span></div>
      <div class="sh-sc" id="svBody"><div class="spinner"></div></div>`;
    document.body.appendChild(sheet);
  }
  sheet.classList.add("on");
  const body = $("svBody");
  let r;
  try { r = await api("/saved"); }
  catch(e){
    body.innerHTML = `<div class="empty"><div class="empty-t">Couldn't load what arrived</div>
      <div class="empty-b">${esc(apiWhy(e, "Try again in a moment"))}</div></div>`;
    return;
  }
  const done = svDone(r.done);
  if (!r.items.length){
    body.innerHTML = done + `<div class="empty"><div class="empty-i">${svgIcon("note",26)}</div>
      <div class="empty-t">Nothing waiting</div>
      <div class="empty-b">Tap Save on a notification in Medha's brief, or switch on texts in Settings.
      Each one arrives exactly as it was sent, with a suggestion for what it becomes.</div></div>`;
    return;
  }
  body.innerHTML = done + r.items.map(svCard).join("");
}
async function svAfter(){
  if ($("svSheet")?.classList.contains("on") && !document.querySelector("#svBody .sv-card")) await showSaved();
  if ($("pulseSheet")?.classList.contains("on")) openPulse(true);
}
async function svUndo(fp){
  try { await api(`/saved/${encodeURIComponent(fp)}/undo`, {method:"POST"}); toast("Undone", "ok"); }
  catch(e){ toast(apiWhy(e, "Couldn't undo that"), "err"); }
  if ($("svSheet")?.classList.contains("on")) await showSaved();
  if ($("pulseSheet")?.classList.contains("on")) openPulse(true);
  if (S.view === "vReminders") loadReminders();
}
async function svDecide(fp, as, date, noteId){
  const card = document.querySelector(`.sv-card[data-sv="${CSS.escape(fp)}"]`);
  const title = card?.querySelector(".sv-title")?.value ?? "";
  card?.classList.add("busy");
  const body = {as, title};
  if (date) body.date = date;
  if (noteId) body.note_id = noteId;
  let r;
  try { r = await api(`/saved/${encodeURIComponent(fp)}/decide`, {method:"POST", body}); }
  catch(e){
    card?.classList.remove("busy");
    toast(apiWhy(e, "Couldn't save that"), "err");
    return;
  }
  // The toast names what was made, in the same words as the button, so the
  // person can tell which choice they just made from the toast alone.
  const said = {note:"Saved as a note", checklist:"Saved as a checklist", task:"Saved as a task",
                reminder:"Reminder set for "+fuDay(r.date), discard:"Discarded",
                append:"Added to "+(r.note_title||"your note"), link:"Saved and linked"}[as];
  toast(said, "ok", {label:"Undo", fn: ()=>svUndo(fp)});
  card?.remove();
  await svAfter();
}
