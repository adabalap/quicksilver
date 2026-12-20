/* Share to Quicksilver: the sheet that opens when a link or text is shared in.

   A search bar first: type a word and the notes that match appear as you type
   (the app's own hybrid search). Before you type, a few suggestions from
   server/share_in.py: where links from this site went before, notes that
   already collect links, notes edited lately. Then New note, and a line of your
   own. Save applies it through the Arrived inbox's decide (append or a new
   note), so Undo is the same Undo. Closing without choosing leaves it waiting
   in Arrived. Nothing here goes to the web: the title and text are what the
   sharing app sent. */
const SI = { fp:null, info:null, pick:null, q:"", results:null, gen:0, timer:0 };

async function openShareIn(fp){
  closeOverlays();
  if ($("svSheet")) $("svSheet").classList.remove("on");    // opened from Arrived: that sheet sits above this one
  Object.assign(SI, { fp, info:null, pick:{kind:"note"}, q:"", results:null });
  $("addSheet").classList.add("on");
  $("addBody").innerHTML = `<div class="si-wait">Opening what you shared…</div>`;
  try { SI.info = await api("/share/" + encodeURIComponent(fp)); }
  catch(e){
    $("addSheet").classList.remove("on");
    toast("That share couldn't be opened. It's waiting in Arrived.", "err");
    return;
  }
  if (SI.info.decision){ $("addSheet").classList.remove("on"); toast("Already saved", "ok"); return; }
  renderShareIn(true);
}

function _siRow(n, why, sel){
  return `<button class="si-row${sel?" on":""}" data-si-pick="${esc(n.id)}" data-si-title="${esc(n.title)}">
    <span class="si-ic">${svgIcon(n.links >= 2 ? "weblink" : "note", 16)}</span>
    <span class="si-t">${esc(n.title)}</span>
    ${why ? `<span class="si-why">${esc(why)}</span>` : ""}
    ${sel ? `<span class="si-tick">${svgIcon("tick", 16)}</span>` : ""}
  </button>`;
}

function renderShareIn(first){
  const i = SI.info; if (!i) return;
  const sel = id => SI.pick && SI.pick.kind === "append" && SI.pick.id === id;
  const line = (i.body || "").split("\n")[0];
  let rows;
  if (SI.q && SI.results === null) rows = `<div class="si-wait">Searching…</div>`;
  else if (SI.q) rows = SI.results.length
      ? SI.results.map(n => _siRow(n, n.links >= 2 ? `${n.links} links` : "", sel(n.id))).join("")
      : `<div class="si-wait">No note matches “${esc(SI.q)}”. Save it as a new note, or try another word.</div>`;
  else rows = (i.suggestions || []).map(n => _siRow(n, n.why, sel(n.id))).join("");
  const already = (i.already || []).length ? `<div class="si-dup">${svgIcon("alert", 16)}
      <span>Already in <b>${esc(i.already[0].title)}</b></span>
      <button class="si-open" data-si-open="${esc(i.already[0].id)}">Open</button></div>` : "";
  const html = `
    <div class="si-what">${i.url ? previewHtml(line, 1) : `<span class="si-text">${esc(line)}</span>`}</div>
    ${already}
    <div class="si-srch">${svgIcon("search", 18)}<input id="siQ" type="search" placeholder="Find a note to add it to" autocomplete="off" value="${esc(SI.q)}"/></div>
    ${!SI.q && (i.suggestions || []).length ? `<div class="si-lbl">Suggested</div>` : ""}
    <div class="si-list">${rows}</div>
    <button class="si-row si-new${SI.pick && SI.pick.kind === "note" ? " on" : ""}" data-si-new="1">
      <span class="si-ic">${svgIcon("plus", 16)}</span><span class="si-t">New note</span>
      ${SI.pick && SI.pick.kind === "note" ? `<span class="si-tick">${svgIcon("tick", 16)}</span>` : ""}</button>
    <input id="siExtra" class="si-extra" type="text" placeholder="Add a line of your own (optional)" maxlength="2000"/>`;
  const keepExtra = $("siExtra") ? $("siExtra").value : "";
  const hadFocus = document.activeElement && document.activeElement.id === "siQ";
  $("addBody").innerHTML = html;
  if ($("siExtra")) $("siExtra").value = keepExtra;
  const q = $("siQ");
  if (q && (first || hadFocus)){ q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
  $("addSave").textContent = SI.pick && SI.pick.kind === "append" ? `Add to ${SI.pick.title}` : "Save as a new note";
}

function _siSearch(){
  const q = ($("siQ") ? $("siQ").value : "").trim();
  if (q === SI.q) return;
  SI.q = q; SI.results = null; renderShareIn();
  clearTimeout(SI.timer);
  if (!q) return;
  const gen = ++SI.gen;
  SI.timer = setTimeout(async () => {
    let notes = [];
    try { notes = (await api("/search?q=" + encodeURIComponent(q) + "&limit=8")).notes || []; } catch(e){}
    if (gen !== SI.gen) return;                       // a newer query is on its way
    SI.results = notes.map(n => ({ id:n.id, title:noteTitle(n), links:((n.body || "").match(URL_RE) || []).length }));
    renderShareIn();
  }, 220);
}

async function saveShareIn(){
  if (!SI.fp || !SI.pick) return;
  const extra = ($("siExtra") ? $("siExtra").value : "").trim();
  const body = SI.pick.kind === "append" ? { as:"append", note_id:SI.pick.id, extra } : { as:"note", extra };
  const btn = $("addSave"); btn.disabled = true;
  let res;
  try { res = await api("/saved/" + encodeURIComponent(SI.fp) + "/decide", { method:"POST", body }); }
  catch(e){ btn.disabled = false; toast("Couldn't save it. It's waiting in Arrived.", "err"); return; }
  btn.disabled = false;
  const fp = SI.fp; SI.fp = null;
  $("addSheet").classList.remove("on");
  const msg = res.as === "append" ? `Added to ${res.note_title || SI.pick.title}` : "Saved as a new note";
  toast(msg, "ok", { label:"Undo", fn: async () => {
    try { await api("/saved/" + encodeURIComponent(fp) + "/undo", { method:"POST" }); toast("Undone. It's waiting in Arrived.", "ok"); }
    catch(e){ toast("Couldn't undo", "err"); }
    loadNotes();
  }});
  loadNotes();
}

function closeShareIn(){
  if (!$("addSheet").classList.contains("on")) return;
  $("addSheet").classList.remove("on");
  if (SI.fp) toast("Kept in Arrived for later", "ok");
  SI.fp = null;
}

document.addEventListener("input", e => { if (e.target && e.target.id === "siQ") _siSearch(); });
document.addEventListener("click", e => {
  const t = e.target.closest ? e.target : null; if (!t) return;
  const pick = t.closest("[data-si-pick]");
  if (pick){ SI.pick = { kind:"append", id:pick.dataset.siPick, title:pick.dataset.siTitle }; renderShareIn(); return; }
  if (t.closest("[data-si-new]")){ SI.pick = { kind:"note" }; renderShareIn(); return; }
  const open = t.closest("[data-si-open]");
  if (open){ const id = open.dataset.siOpen; closeShareIn(); openDetail(id).catch(()=>{}); return; }
  if (t.closest("#addSave")){ saveShareIn(); return; }
  if (t.closest("#addBack")){ closeShareIn(); return; }
  const re = t.closest("[data-si-reopen]");          // a share waiting in Arrived: back to the same search sheet
  if (re){ openShareIn(re.dataset.siReopen); return; }
});
