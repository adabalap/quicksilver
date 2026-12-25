/* ═════════ Pulse dashboard ═════════ */
// True when the desktop layout is active (menu is a persistent rail, not a
// drawer). Must match the @media(min-width:900px) breakpoint in the CSS.
const _RAIL_MQ = window.matchMedia("(min-width:900px)");
const _isWide = () => _RAIL_MQ.matches;
function closeMenu(){ $("menuLayer").classList.remove("on"); }
async function openDailyNote(){
  closeMenu();
  try {
    const note = await api("/daily",{method:"POST"});
    await refreshAll();
    await openDetail(note.id);
    // Jump straight into editing today's note
    openEditor("edit", note);
  } catch(e){ toast("Couldn't open today's note","err"); }
}
async function openTemplates(){
  closeMenu();
  await renderTemplates();
  closeOverlays(); $("tplSheet").classList.add("on");
}
async function renderTemplates(){
  let tpls = [];
  try { tpls = (await api("/templates")).templates || []; } catch(e){}
  const host = $("tplList");
  if (!tpls.length){
    host.innerHTML = `<div style="text-align:center;padding:30px 16px;color:var(--mut);font-family:var(--fm);font-size:12.5px">
      No templates yet. Create one from a note structure you use often — meeting notes, 1:1s, daily logs.</div>`;
    return;
  }
  host.innerHTML = tpls.map(t=>`<div class="tpl-row">
    <div class="tpl-info" data-tpl-use="${esc(t.id)}">
      <div class="tpl-name">${esc(t.name)}</div>
      <div class="tpl-prev">${esc((t.body||"").replace(/\n/g," ").slice(0,60))}</div></div>
    <button class="tpl-del" data-tpl-del="${esc(t.id)}" aria-label="Delete template">🗑</button>
  </div>`).join("");
}
async function newTemplate(){
  const name = await showPrompt("", {title:"New template",
    value:"", okText:"Next", placeholder:"e.g. Meeting notes"});
  if (!name || !name.trim()) return;
  const body = await showPrompt("Use blank lines and ## headings.",
    {title:"Template body", value:"## Context\n\n## Notes\n\n## Action items\n",
     okText:"Save", multiline:true}) || "";
  try { await api("/templates",{method:"POST",body:{name:name.trim(),body}});
    await renderTemplates(); toast("Template saved","ok"); }
  catch(e){ toast("Couldn't save template","err"); }
}
async function useTemplate(tid){
  let tpls = [];
  try { tpls = (await api("/templates")).templates || []; } catch(e){}
  const t = tpls.find(x=>x.id===tid);
  if (!t) return;
  $("tplSheet").classList.remove("on");
  openEditor("new");
  $("edText").value = t.body || "";
  requestAnimationFrame(()=>{ autoGrow($("edText")); $("edText").focus(); });
}
async function deleteTemplate(tid){
  try { await api("/templates/"+tid,{method:"DELETE"}); await renderTemplates(); }
  catch(e){ toast("Couldn't delete","err"); }
}
let _prefs = null;
let _calEnabled = false;
async function openSettings(){
  closeMenu();
  try { const r = await api("/settings"); _prefs = r.prefs; _calEnabled = !!r.calendar_enabled; }
  catch(e){ _prefs = {}; _calEnabled = false; }
  renderSettings(); loadMediaSummary(); billsStatusSoon(); capturesStatusSoon(); recallStatusSoon();
  closeOverlays(); $("setSheet").classList.add("on");
}
function _setOpt(key, options){
  // options: [{v, label}] → segmented control
  return `<div class="set-seg">${options.map(o=>
    `<button class="set-seg-b${_prefs[key]===o.v?" on":""}" data-setk="${key}" data-setv="${o.v}">${o.label}</button>`
  ).join("")}</div>`;
}
// Apply a theme choice: "system" | "light" | "dark". Also updates the browser
// chrome colour so the status bar matches — a detail that makes the app feel
// native rather than like a page that happens to be dark.
function applyTheme(v){
  const root = document.documentElement;
  if (v === "light" || v === "dark") root.dataset.theme = v;
  else delete root.dataset.theme;        // "system" → let the media query decide
  _applyNtAttr();                        // the phone's own bars follow (theme-color)
  // Card backgrounds are per-note pastels set inline, and the light/dark palettes
  // differ — so re-render the visible list and any open detail to pick up the
  // right palette immediately rather than on next load.
  try { if (typeof loadNotes === "function") loadNotes(); } catch(e){}
  try { if (S.cur && typeof renderDetail === "function") renderDetail(S.cur); } catch(e){}
}
function renderSettings(){
  const p = _prefs;
  const _theme = (()=>{ try{ return localStorage.getItem("hg_theme")||"system"; }
                        catch(e){ return "system"; } })();
  const _noteTheme = getNoteTheme();
  const _connMode = getConnMode();
  const _localPort = getLocalPort();
  $("setBody").innerHTML = `
    <div class="set-group">
      <div class="set-glabel">Appearance</div>
      <div class="set-item">
        <div class="set-t">Light or dark</div>
        <div class="set-seg" id="themeOpts">
          ${["system","light","dark"].map(v=>
            `<button class="set-seg-b${_theme===v?" on":""}" data-theme-set="${v}">${v==="system"?"Auto":v[0].toUpperCase()+v.slice(1)}</button>`).join("")}
        </div>
        ${_theme==="light" ? "" : `<div class="set-row"><div class="set-d">Pure black in dark mode, easier on an OLED battery</div>
          <button type="button" class="sw" role="switch" aria-checked="${getBlack()}" aria-label="Pure black in dark mode" data-look="hg_black" data-v="${getBlack()?"0":"1"}"></button></div>`}
      </div>
      <div class="set-item">
        <div class="set-t">App colour</div>
        <div class="look-s" id="schemeOpts" role="radiogroup" aria-label="App colour">
          ${Object.entries(SCHEMES).map(([k,c])=>`<button type="button" class="look-b${getScheme()===k?" on":""}" role="radio" aria-checked="${getScheme()===k}"
            data-look="hg_scheme" data-v="${k}"><i style="--a:${c[1]};--b:${c[5]}"></i>${c[0]}</button>`).join("")}
        </div>
      </div>
      <div class="set-item">
        <div class="set-t">Note cards</div>
        <div class="set-d">${NOTE_THEMES[_noteTheme]?.d || ""}</div>
        <div class="set-swatches theme-grid" id="noteThemeOpts">
          ${Object.keys(NOTE_THEMES).map(v=>{
            const t = NOTE_THEMES[v];
            const pal = (_isDark() ? t.dark : t.light).slice(0, 4);
            return `<button class="swb theme-card${_noteTheme===v?" on":""}" data-note-theme-set="${v}" title="${esc(t.label)}" aria-label="${esc(t.label)}">
              <span class="theme-cluster">${pal.map(c=>`<span class="theme-dot" style="background:${c}"></span>`).join("")}</span>
              <span class="swb-l">${esc(t.label)}</span>
            </button>`;
          }).join("")}
        </div>
      </div>
      <div class="set-item">
        <div class="set-t">Note font</div>
        <div class="set-d">${esc(NOTE_FONTS[getNoteFont()][1])}</div>
        <div class="look-f" id="noteFontOpts">
          ${Object.entries(NOTE_FONTS).map(([v,[l]])=>
            `<button type="button" class="${getNoteFont()===v?"on":""}" data-note-font-set="${v}"><b>మనసు Mind</b><span>${l}</span></button>`).join("")}
        </div>
      </div>
      <div class="set-item">
        <div class="set-t">Note text size</div>
        <div class="set-seg" id="noteSizeOpts">
          ${[["s","Small"],["m","Normal"],["l","Large"],["xl","Largest"]].map(([v,l])=>
            `<button class="set-seg-b${getNoteSize()===v?" on":""}" data-look="hg_note_size" data-v="${v}">${l}</button>`).join("")}
        </div>
      </div>
    </div>

    ${mediaSettingsHtml()}

    <div class="set-group">
      <div class="set-glabel">Connection</div>
      <div class="set-item">
        <div class="set-t">Server</div>
        <div class="set-d">${_connMode==="local"
          ? "Talking to the agent directly on this device at 127.0.0.1 — skips the tunnel entirely. Only works when the app and the server are on the same phone. If this ever breaks, come back here and switch to Remote."
          : "Remote uses the usual address (works from any device). If the app and the agent are on this same phone, Local skips the tunnel round-trip and talks to it directly."}</div>
        <div class="set-seg" id="connOpts">
          <button class="set-seg-b${_connMode==="remote"?" on":""}" data-conn-set="remote">Remote</button>
          <button class="set-seg-b${_connMode==="local"?" on":""}" data-conn-set="local">Local</button>
        </div>
        ${_connMode==="local" ? `<div class="set-portrow">
          <input type="number" inputmode="numeric" id="localPortIn" value="${esc(_localPort)}" placeholder="5230">
          <button class="set-mini-b" id="localPortApply">Apply</button>
        </div>` : ""}
      </div>
    </div>

    <div class="set-group">
      <div class="set-glabel">The agent</div>

      <div class="set-item">
        <div class="set-t">Only enrich notes longer than</div>
        <div class="set-d">Skip titles, tags &amp; summaries for very short notes — saves battery.</div>
        ${_setOpt("enrich_min_words", [{v:0,label:"Always"},{v:6,label:"6 words"},{v:12,label:"12 words"},{v:20,label:"20 words"}])}
      </div>

      <div class="set-item">
        <div class="set-t">Generate summaries</div>
        <div class="set-d">A one-line gist the agent writes for a note.</div>
        ${_setOpt("summary_mode", [{v:"always",label:"Always"},{v:"long",label:"Long notes"},{v:"never",label:"Never"}])}
      </div>

      <div class="set-item">
        <div class="set-t">Daily thought</div>
        <div class="set-d">Once a day the model reads your last few days of notes and says what connects them, on the dashboard. On demand waits until you ask.</div>
        ${_setOpt("brief_mode", [{v:"ondemand",label:"On demand"},{v:"auto",label:"Automatic"}])}
      </div>

      <div class="set-item">
        <div class="set-t">Task follow-ups</div>
        <div class="set-d">Once a day the agent picks tasks that have sat for a week and suggests one move: plan it, start it, or drop it. Nothing changes until you tap.</div>
        ${_setOpt("followups", [{v:"on",label:"On"},{v:"off",label:"Off"}])}
        ${(_prefs.followups||"on")==="on" ? '<div class="set-portrow"><button class="set-mini-b" id="fuCheck">Check now</button></div>' : ""}
      </div>

      <div class="set-item">
        <div class="set-t">Google Calendar</div>
        <div class="set-status ${_calEnabled?"ok":"off"}">
          <span class="set-dot"></span>
          ${_calEnabled ? "Connected — events sync to your calendar"
            : "Not connected — run <b>calendar-auth</b> in Termux, then set calendar_enabled"}
        </div>
      </div>
    </div>

    <div class="set-group">
      <div class="set-glabel">Notes</div>
      <div class="set-item">
        <div class="set-t">Older notes while you write</div>
        <div class="set-d">When you pause, one line shows an older note about the same thing, or nothing. Close it and that note isn't suggested again. What you write is only compared on this phone.</div>
        ${_setOpt("recall", [{v:"on",label:"On"},{v:"off",label:"Off"}])}
        <div class="set-d" id="recallStatus" aria-live="polite" style="margin-top:8px"></div>
      </div>
      <div class="set-item">
        <div class="set-t">Default new note</div>
        ${_setOpt("default_note_type", [{v:"text",label:"Text"},{v:"checklist",label:"Checklist"}])}
      </div>
      <div class="set-item">
        <div class="set-t">Default highlight colour</div>
        ${_setOpt("highlight_color", [{v:"y",label:"Yellow"},{v:"g",label:"Green"},{v:"p",label:"Pink"},{v:"b",label:"Blue"}])}
      </div>
      <div class="set-item">
        <div class="set-t">Search precision</div>
        <div class="set-d">How closely a note must match your search. Stricter shows fewer, more relevant results; looser finds more loosely-related notes.</div>
        ${_setOpt("search_min_similarity", [{v:0.20,label:"Loose"},{v:0.30,label:"Balanced"},{v:0.40,label:"Strict"}])}
      </div>
      <div class="set-item">
        <div class="set-t">Notifications</div>
        <div class="set-d">${_notifyDesc()}</div>
        ${_notifyControl()}
      </div>
    </div>

    <div class="set-group">
      <div class="set-glabel">Bills</div>
      <div class="set-item">
        <div class="set-t">Bill reminders from messages</div>
        <div class="set-d">Reads bill messages on this phone and sets two reminders for each, two days before and on the day at 9:00. A bill closes itself when its payment message arrives. Each reminder shows the original bill message, with its payment link, until the bill is paid; nothing else is kept.</div>
        ${_setOpt("sms", [{v:"on",label:"On"},{v:"off",label:"Off"}])}
        <div class="set-d" id="billsStatus" aria-live="polite"></div>
        <div class="set-portrow"><button class="set-mini-b" id="billsList">View and add bills</button></div>
        ${_prefs.sms==="on" ? '<div class="set-portrow"><button class="set-mini-b" id="billsScan">Check now</button><button class="set-mini-b" id="billsForget">Forget everything</button></div>' : ""}
      </div>
    </div>

    <div class="set-group">
      <div class="set-glabel">Phone notifications</div>
      <div class="set-item">
        <div class="set-t">Read notifications from Medha</div>
        <div class="set-d">Medha can see the notifications your phone shows — including a work calendar that lives inside Outlook or Teams and never reaches Android's own calendar. With this on, Quicksilver reads that stream and keeps what looks like an observation about your life for a few weeks (the status line below says exactly how long). One-time passcodes are never included, and neither is device chatter like charging or screenshots.</div>
        <div class="set-d"><strong>Nothing here is added to your brief.</strong> It is used the other way round: a notification saying a meeting was cancelled, or a bill was paid, settles a line that was going to be on your brief anyway.</div>
        ${_setOpt("captures", [{v:"on",label:"On"},{v:"off",label:"Off"}])}
        <div class="set-d" id="capturesStatus" aria-live="polite"></div>
        ${_prefs.captures==="on" ? '<div class="set-portrow"><button class="set-mini-b" id="capturesScan">Check now</button><button class="set-mini-b" id="capturesSample">See what was kept</button><button class="set-mini-b" id="capturesForget">Forget everything</button></div>' : ""}
      </div>
    </div>

    <div class="set-group">
      <div class="set-glabel">Help</div>
      <div class="set-item">
        <div class="set-t">Quick tour</div>
        <div class="set-d">Four short screens on capturing, the agent, Ask and follow-ups.</div>
        <div class="set-portrow"><button class="set-mini-b" id="tourBtn">Replay tour</button></div>
      </div>
    </div>

    <div class="set-note">Changes apply to new activity. Notes already enriched aren't reprocessed.</div>`;
}
async function saveSetting(key, val){
  if (key==="enrich_min_words" || key==="summary_min_words") val = parseInt(val);
  else if (key==="search_min_similarity") val = parseFloat(val);
  else if (key==="notify_muted") val = parseInt(val) ? 1 : 0;
  _prefs[key] = val;
  renderSettings(); billsStatusSoon(); capturesStatusSoon(); recallStatusSoon();
  try { await api("/settings",{method:"POST",body:{[key]:val}}); toast("Saved","ok"); if (key==="recall") recallStatusSoon(); }
  catch(e){ toast("Couldn\'t save setting","err"); }
}
function openQuickEvent(){
  const now = new Date();
  $("evTitle").value = "";
  $("evDate").value = localDay(now);
  $("evTime").value = "";
  $("evNotes").value = "";
  $("eventModal").classList.add("on");
  requestAnimationFrame(()=>$("evTitle").focus());
}
async function saveQuickEvent(){
  const title = $("evTitle").value.trim();
  if (!title){ $("evTitle").focus(); return; }
  const date = $("evDate").value;      // YYYY-MM-DD
  const time = $("evTime").value;      // HH:MM or ""
  const notes = $("evNotes").value.trim();
  // Compose a natural-language note the agent recognises as an event. Include
  // an explicit ISO datetime so extraction is reliable.
  let when = "";
  if (date){
    const d = new Date(date + (time?("T"+time):"T09:00"));
    if (!isNaN(d.getTime())){
      when = d.toLocaleString("en-IN", {weekday:"long", year:"numeric", month:"long",
        day:"numeric", ...(time?{hour:"2-digit", minute:"2-digit"}:{})});
    }
  }
  const body = `📅 ${title}` + (when?`\n\nWhen: ${when}`:"") +
    (date?`\n(${date}${time?" "+time:""})`:"") + (notes?`\n\n${notes}`:"");
  // Build a deterministic reminder so the calendar event doesn't depend on the
  // model re-parsing the date. datetime_hint uses ISO the resolver understands.
  const reminder = date ? {
    title: title,
    datetime_hint: date + (time ? ("T"+time) : ""),
    datetime_resolved: date + (time ? (" "+time) : ""),
    description: notes || ""
  } : null;
  $("eventModal").classList.remove("on");
  const id = nano();
  const payload = {id, body};
  if (reminder) payload.reminder = reminder;
  try { await api("/notes",{method:"POST",body:payload});
    toast("Event saved — agent will add it to your calendar 📅","ok"); }
  catch(e){ if(!e.offline){ toast("Couldn\'t save event","err"); return; }
    idb.queue({kind:"create",id,body,...(reminder?{reminder}:{}),iso:new Date().toISOString()});
    toast(PERSIST_OK ? "Event saved offline ⚡" : "Event saved in this tab ⚡","ok"); }
  await refreshAll();
}
async function openHighlights(){
  closeMenu();
  const host = $("hlList");
  host.innerHTML = `<div style="text-align:center;padding:24px;color:var(--mut);font-family:var(--fm);font-size:12px">Loading…</div>`;
  closeOverlays(); $("hlSheet").classList.add("on");
  let hls = [];
  try { hls = (await api("/highlights")).highlights || []; } catch(e){}
  if (!hls.length){
    host.innerHTML = `<div style="text-align:center;padding:36px 18px;color:var(--mut);font-family:var(--fm);font-size:12.5px;line-height:1.7">
      No highlights yet.<br/>Select any text in a note and pick a colour to highlight it.</div>`;
    return;
  }
  const cname = {y:"hl-y",g:"hl-g",p:"hl-p",b:"hl-b"};
  // group by note
  const byNote = {};
  hls.forEach(h=>{ (byNote[h.note_id] = byNote[h.note_id] || {title:h.note_title, items:[]}).items.push(h); });
  host.innerHTML = Object.entries(byNote).map(([nid,grp])=>`
    <div class="hl-group">
      <div class="hl-group-t" data-hl-note="${esc(nid)}">${esc(grp.title)}
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg></div>
      ${grp.items.map(h=>`<div class="hl-item" data-hl-note="${esc(nid)}">
        <mark class="hl ${cname[h.color]||"hl-y"}">${esc(h.text)}</mark></div>`).join("")}
    </div>`).join("");
}
async function openPulse(silent){
  silent = silent === true;               // true = quiet in-place refresh of a dashboard that's already open
  if (!silent){
    $("menuLayer").classList.remove("on");
    closeOverlays(); $("pulseSheet").classList.add("on");
    $("pulseBody").innerHTML = '<div class="skel" aria-hidden="true"><i style="height:44px;width:55%"></i><i style="height:92px"></i><i style="height:120px"></i><i style="height:150px"></i></div>';
  }
  let p;
  try { p = await api("/pulse?tz="+(-new Date().getTimezoneOffset())); }
  catch(e){ if (silent) return; $("pulseBody").innerHTML = emptyHtml({icon:"offline", title:"Dashboard needs a connection", body:"Agent status and your weekly digest appear when the server is reachable."}); return; }
  if (silent && !$("pulseSheet").classList.contains("on")) return;
  const d = p.digest||{}, jb = p.jobs||{}, ix = p.index, tdy = p.today||{};
  const alive = p.agent_alive, tel = p.telemetry||{};
  // Vitals are the agent's last report. When it's offline they're history, not status, so
  // we show "last seen" instead of a stale "46°C".
  const t = alive ? tel : {};
  const inflight = (jb.queued||0)+(jb.running||0);
  const hr = new Date().getHours();
  const greet = hr<5?"Late night":hr<12?"Good morning":hr<17?"Good afternoon":"Good evening";
  // 1 ─ the day, the model's one thought, and what is coming up (async slots).
  let h = `<header class="db-hi dsec"><h2>${greet}</h2><p>${esc(new Date().toLocaleDateString("en-IN",{weekday:"long",day:"numeric",month:"long"}))}</p></header>
    <div id="briefSlot" class="dsec"></div>
    <div id="upSlot" class="dsec"></div>`;
  // 2 ─ what needs you. Decisions first, then anything stuck. Quiet when nothing does.
  const needs = [];
  // First: these are things the person pressed Save on, so they are the
  // likeliest of anything here to be wanted right now.
  if (d.saved_waiting) needs.push(dRow("note","Arrived", d.saved_waiting, "", "saved:"));
  else if (d.arrived_done) needs.push(dRow("note","Done for you", d.arrived_done, "", "saved:"));
  if (d.pending_review) needs.push(dRow("eye","Notes waiting for review", d.pending_review, "", "filter:pending"));
  if (d.errors_current) needs.push(dRow("alert","Couldn't be processed", d.errors_current, "warn", "errors:"));
  if (jb.dead) needs.push(`<div class="drow"><div class="drow-i warn">${svgIcon("stop",17)}</div>
      <div class="drow-t">Failed every retry</div><div class="drow-v warn">${jb.dead}</div>
      <button class="ghost" data-pact="retry-jobs" style="padding:6px 12px;margin-left:6px">Retry</button></div>`);
  // An old task the decision card already asks about is not listed a second time.
  const aging = Math.max(0, (d.actions_aging||0) - ((S.stats||{}).followups||0));
  if (aging) needs.push(dRow("clock","Tasks over a week old", aging, "warn", "view:vActs?aging=1"));
  h += `<div id="fuSlot" class="dsec"></div><div id="chgSlot" class="dsec"></div>`;
  if (needs.length) h += `<div class="db-h">Needs you</div><div class="db-c dsec" style="padding:4px 16px">${needs.join("")}</div>`;
  else if (!((S.stats||{}).followups)) h += `<div class="db-c dsec dclear" style="padding:16px;margin-top:14px">${svgIcon("tick",18)}<span>You're all caught up. Nothing needs you right now.</span></div>`;
  // 3 ─ the week, with the numbers on the bars
  const cap = p.capture||[], capMax = Math.max(1, ...cap.map(c=>c.n)), capTot = cap.reduce((x,c)=>x+c.n,0);
  const dn = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
  const dName = c => dn[new Date(c.d+"T12:00:00").getDay()];
  const doneN = d.done_this_week||0;
  h += `<div class="db-h">Last 7 days</div>
    <div class="db-c db-wk dsec">
      <div class="dchart" role="img" aria-label="Notes captured per day: ${cap.map(c=>dName(c)+" "+c.n).join(", ")}">
        ${cap.map((c,i)=>`<div class="dbar${i===cap.length-1?" now":""}">
          <span class="dbar-n">${c.n||""}</span>
          <div class="dbar-b"><i style="height:${c.n?Math.max(8,Math.round(100*c.n/capMax)):3}%"></i></div>
          <span class="dbar-d">${dName(c)}</span></div>`).join("")}
      </div>
      <div class="db-nums"><button type="button" data-pulse-nav="view:vNotes"><b>${capTot}</b><span>note${capTot===1?"":"s"} captured</span></button>
        <button type="button" data-pulse-nav="view:vActs?done=1"><b>${doneN}</b><span>task${doneN===1?"":"s"} done</span></button></div>
    </div>
    <div id="consolCard"></div>`;
  if ((p.top_tags_week||[]).length){
    h += `<div class="tags dsec" style="margin:12px 2px 0">`
       + p.top_tags_week.map(t=>`<span class="tag" data-tag="${esc(t.tag)}" style="cursor:pointer">#${esc(t.tag)} <span style="opacity:.6">${t.c}</span></span>`).join("")
       + `</div>`;
  }
  // 4 ─ the agent: one line; what it did today, its vitals and its search index are a tap away
  h += agentCard(p, {alive, t, tel, inflight, jb, ix, tdy});
  if (silent){
    // Swap only what we own; keep the brief / calendar / consolidation cards the
    // user is already looking at, and their scroll position.
    // morph(): only the sections whose content changed are touched, so the screen doesn't flash and
    // the scroll position stays put. The async slots keep what they already show.
    const keep = ["briefSlot","upSlot","fuSlot","chgSlot","consolCard"];
    const _od = [...$("pulseBody").querySelectorAll("details")];
    morph($("pulseBody"), h, {pre: frag=>{ [...frag.querySelectorAll("details")].forEach((d,i)=>{ if (_od[i] && _od[i].open) d.setAttribute("open",""); });
      keep.forEach(id=>{
      const o = $(id), n = frag.getElementById ? frag.getElementById(id) : frag.querySelector("#"+id);
      if (o && n) n.innerHTML = o.innerHTML; }); }});
    loadFollowups(); loadComingUp(); loadChanges();
    return;
  }
  $("pulseBody").innerHTML = h; $("pulseBody")._mh = null;
  loadBrief();
  loadComingUp();
  loadFollowups();
  loadChanges();
  loadConsolidation();
}
/* The model behind search by meaning, in words: MiniLM only knows English, so with it a
   Telugu note is found by its words and not by what it means. It stands in until the
   multilingual one is downloaded. */
function searchModelWords(m){
  if (/^medha:/.test(m||"")) return "By meaning, with Medha's model (Telugu and English)";
  if (/multilingual-e5/i.test(m||"")) return "By meaning, in Telugu and English";
  if (/minilm-l6/i.test(m||"")) return "By meaning in English; Telugu notes by their words";
  return "By meaning, with " + (m||"").split("/").pop();
}
function agentCard(p, o){
  const {alive, t, tel, inflight, jb, ix, tdy} = o;
  const medhaOff = alive && tel.medha_ok === false, thermal = t.thermal_state||"cool";
  const seen = p.agent_last_seen ? "Last seen "+relTime(p.agent_last_seen)+(relTime(p.agent_last_seen)==="now"?"":" ago") : "Never seen";
  const title = !alive ? "Agent is off" : medhaOff ? "Agent is on, Medha is off" : "Agent is on";
  const sub = !alive ? seen : inflight ? `Working on ${inflight} thing${inflight===1?"":"s"}`
    : medhaOff ? "Using the slower built-in model" : tel.medha_ok ? "Running on Medha" : "Nothing in the queue";
  const pl = (n,w)=>`${n} ${w}${n===1?"":"s"}`, bits = [];
  if (tdy.organised) bits.push("organised "+pl(tdy.organised,"note"));
  if (tdy.tasks) bits.push("found "+pl(tdy.tasks,"task"));
  if (tdy.reminders) bits.push("set "+pl(tdy.reminders,"reminder"));
  if (tdy.planned) bits.push("planned "+pl(tdy.planned,"follow-up"));
  const act = p.activity||[];
  const kindIc = {organised:"sparkle", task:"check", reminder:"bell"}, kindVb = {organised:"Organised", task:"Found task", reminder:"Found reminder"};
  return `<details class="db-c db-ag dsec ${!alive?"off":medhaOff?"warn":""}">
    <summary><i></i><div><b>${title}</b><span>${esc(sub)}</span></div>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
    <div class="db-ag-b">
      <p class="db-ag-n">${medhaOff ? "Open Medha and start it to speed things up. Until then your notes are still organised, but search words and comparing new notes with old ones wait for it."
        : bits.length ? "Today it "+bits.slice(0,-1).join(", ")+(bits.length>1?" and ":"")+bits[bits.length-1]+"." : "Nothing yet today. It works as you write."}</p>
      ${ix?`<div class="drow" style="flex-direction:column;align-items:stretch;gap:7px">
        <div style="display:flex;align-items:center;gap:12px"><div class="drow-i">${svgIcon("search",17)}</div>
        <div class="drow-t">Search index</div><div class="drow-v">${ix.done}/${ix.total}</div></div>
        ${ix.done<ix.total?`<div class="dprog" role="progressbar" aria-valuemin="0" aria-valuemax="${ix.total}" aria-valuenow="${ix.done}" aria-label="Search index"><i style="width:${ix.total?Math.round(100*ix.done/ix.total):100}%"></i></div>`:""}
        <div class="dmeta">${esc(searchModelWords(ix.model))}${ix.done<ix.total?" · indexing in the background":""}</div>
        ${(ix.waiting||[]).length?`<div class="dmeta">Still waiting: ${ix.waiting.map(w=>`<a href="#" data-pact="open" data-id="${esc(w.id)}">${esc(w.title)}</a>`).join(" · ")}</div>`:""}</div>`:""}
      ${alive&&t.avg_latency_s!=null?dRow("clock","Average per note", t.avg_latency_s+"s", "", ""):""}
      ${alive?dRow(thermal==="hot"?"flame":thermal==="warm"?"thermo":"snow","Temperature", t.soc_temp_c!=null?t.soc_temp_c+"°C · "+thermal:thermal, thermal==="hot"?"warn":"", ""):""}
      ${jb.retrying?dRow("retry","Waiting to retry", jb.retrying, "warn", ""):""}
      ${act.length?`<details class="dmore"><summary>Recent activity</summary>`+act.map(a=>`<div class="drow" data-pact="open" data-id="${esc(a.id)}" style="cursor:pointer">
        <div class="drow-i">${svgIcon(kindIc[a.kind]||"note",17)}</div>
        <div class="drow-t" style="min-width:0"><div class="dtrunc">${esc(a.title||"Untitled note")}</div>
          <div class="dmeta">${kindVb[a.kind]||""} · ${esc(relTime(a.t))}</div></div></div>`).join("")+`</details>`:""}
    </div></details>`;
}
/* Coming up: bills and dated reminders in one list, from the data (server/today.py), so a
   date or an amount here is never the model's wording. */
async function loadComingUp(){
  const host = $("upSlot"); if (!host) return;
  let r; try { r = await api("/today"); } catch(e){ return; }
  const items = r.items||[], show = items.slice(0,4), more = items.length - show.length + (r.more||0);
  const row = x=>{
    const d = new Date(x.date+"T12:00:00"), wd = d.toLocaleDateString("en-IN",{weekday:"long"});
    const when = x.days < 0 ? `${-x.days} day${x.days===-1?"":"s"} late` : x.days===0 ? "Today" : x.days===1 ? "Tomorrow"
               : x.days < 7 ? wd : `${wd}, in ${x.days} days`;
    const tm = x.time ? " at " + new Date(x.date+"T"+x.time).toLocaleTimeString("en-IN",{hour:"numeric",minute:"2-digit"}) : "";
    return `<button type="button" class="db-up ${x.days<0?"late":x.days<=1?"soon":""}" ${x.bill_id?`data-up-bill="${x.bill_id}"`:`data-pact="open" data-id="${esc(x.note_id)}"`}>
      <span class="db-day"><b>${d.getDate()}</b><i>${d.toLocaleDateString("en-IN",{month:"short"})}</i></span>
      <span class="db-up-m"><b>${esc(x.kind==="bill" ? x.title+" bill" : x.title)}</b><span>${when}${tm}</span></span>
      <span class="db-up-a">${x.amount?esc(inrFmt(x.amount)):""}</span></button>`; };
  morph(host, `<div class="db-h">Coming up</div><div class="db-c">${items.length
    ? show.map(row).join("") + (more>0?`<button type="button" class="db-more" data-pulse-nav="view:vReminders">${more} more</button>`:"")
    : `<p class="db-none">Nothing dated in the next two weeks.</p>`}</div>`);
}
/* A newer note that changes an earlier one (agent evolve.py). Asked once, answered with a tap. */
async function loadChanges(){
  const host = $("chgSlot"); if (!host) return;
  let r; try { r = await api("/changes"); } catch(e){ return; }
  const x = (r.items||[])[0];                      // one at a time: it is a question, not a list
  if (!x){ morph(host, ""); return; }
  morph(host, `<div class="db-h">Changed your mind?${r.count>1?`<span>${r.count}</span>`:""}</div>
    <div class="fu" data-chg-card="${x.id}"><div class="fu-i">
      ${x.topic?`<div class="chg-top">${esc(x.topic)}</div>`:""}
      <p class="chg-why">Does the newer note replace the older one? If it does, Ask will use the newer one.</p>
      <div class="chg-p">
        <button type="button" class="chg-r was" data-pact="open" data-id="${esc(x.old_id)}"><i>${esc(askDate(x.old_at))}</i><b>${esc(x.before)}</b></button>
        <button type="button" class="chg-r now" data-pact="open" data-id="${esc(x.new_id)}"><i>${esc(askDate(x.new_at))}</i><b>${esc(x.after)}</b></button>
      </div>
      <div class="fu-row"><button type="button" class="fu-go" data-chg-act="ok" data-chg-id="${x.id}">Yes</button>
        <button type="button" class="db-btn txt" data-chg-act="dismiss" data-chg-id="${x.id}">Not a change</button></div>
    </div></div>`);
}
async function chgAct(act, id){
  try { await api(`/changes/${id}/${act}`, {method:"POST"}); }
  catch(e){ toast("Couldn't save that","err"); return; }
  toast(act==="ok" ? "Ask will go with the newer note" : "Okay, both notes stand", "ok",
    {label:"Undo", fn: async ()=>{ await api(`/changes/${id}/undo`,{method:"POST"}).catch(()=>null); loadChanges(); }});
  loadChanges();
  if (S.cur && $("dSheet").classList.contains("on") && typeof refreshDetail === "function") refreshDetail();
}
// Keep an open dashboard honest: refresh when the agent reports something, and
// on a slow timer while it's on screen (queue depth, temperature and "alive"
// all change without any user action).
let _pulseT = 0;
function pulseSoon(){
  if (!$("pulseSheet").classList.contains("on")) return;
  clearTimeout(_pulseT); _pulseT = setTimeout(()=>openPulse(true), 700);
}
setInterval(()=>{ if (document.visibilityState==="visible") pulseSoon(); }, 15000);
document.addEventListener("visibilitychange", ()=>{ if (document.visibilityState==="visible") pulseSoon(); });
// ── Task follow-through: stale tasks the agent wants a decision on ──────────────
const _FU_OFF = {drop:"dropping tasks", reschedule:"moving tasks to another day",
                 today:"doing tasks today", first_step:"first-step suggestions"};
function fuDay(iso){
  if (!iso) return "";
  const now = new Date(), t = localDay(now); now.setDate(now.getDate()+1);
  if (iso === t) return "today";
  if (iso === localDay(now)) return "tomorrow";
  return new Date(iso+"T12:00:00").toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"});
}
function fuLabel(f){
  const day = fuDay(f.move_date);
  if (f.move==="drop") return "Drop it";
  if (f.move==="today") return day==="today" ? "Do it today" : "Do it "+day;
  if (f.move==="first_step") return "Plan it for "+day;
  return "Move to "+day;
}
async function loadFollowups(){
  const host = $("fuSlot"); if (!host) return;
  let r; try { r = await api("/followups"); } catch(e){ return; }   // keep whatever is already showing
  const items = r.items||[], L = r.learning||{};
  const until = L.paused_until ? new Date(L.paused_until) : null;
  if (!items.length){
    morph(host, until && until > new Date()
      ? `<div class="fu-note">Task follow-ups are paused until ${esc(until.toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"}))} — you've said "not now" a few times in a row.</div>` : "");
    return;
  }
  const off = (L.disabled||[]).map(m=>_FU_OFF[m]).filter(Boolean);
  morph(host, `<div class="db-h">Needs a decision${items.length>1?`<span>${items.length}</span>`:""}</div><div class="fu">
    ${items.map(f=>`<div class="fu-i" data-fu-id="${f.id}" data-fu-move="${esc(f.move)}">
      <div class="fu-t" data-pact="open" data-id="${esc(f.note_id)}">${esc(f.text)}</div>
      <div class="fu-s">${esc((f.reason||"").replace(" — ", ", "))}${f.note_title?`<br/>From “${esc(f.note_title)}”`:""}</div>
      ${f.step?`<div class="fu-step">Start with: <b>${esc(f.step)}</b></div>`:""}
      <div class="fu-row">
        ${/* A suggestion to drop is still a suggestion to DELETE work, so it
             never gets the filled button: the most inviting control on the
             card must not be the one that throws something away. It is
             outlined, and the day picker stays beside it, so "keep it, but
             later" is one tap rather than a trip into the note. */""}
        <button class="fu-go${f.move==="drop"?" quiet":""}" data-fu-act="accept" data-fu-id="${f.id}">${esc(fuLabel(f))}</button>
        <label class="fu-when" title="${f.move==="drop"?"Keep it — pick a day":"Pick another day"}">${svgIcon("calendar",19)}<input
          type="date" data-fu-date="${f.id}" min="${localDay(new Date())}"
          aria-label="${f.move==="drop"?"Keep it and move it to a day you pick":"Move this to a day you pick"}"></label>
      </div>
      <div class="fu-sec">
        <button data-fu-act="done" data-fu-id="${f.id}">Already done</button>
        ${f.move!=="drop"?`<button data-fu-act="drop" data-fu-id="${f.id}">Drop</button>`:""}
        <button data-fu-act="dismiss" data-fu-id="${f.id}">Not now</button>
      </div></div>`).join("")}
    ${off.length?`<div class="fu-note">Not suggesting ${esc(off.join(" or "))} for now — you usually say no to those.</div>`:""}
  </div>`);
}
async function fuAct(act, id, date){
  document.querySelector(`.fu-i[data-fu-id="${id}"]`)?.classList.add("busy");
  let r;
  try { r = await api("/followups/"+id+"/"+act,
                      date ? {method:"POST", body:{date}} : {method:"POST"}); }
  catch(e){
    toast(e && e.status===409 ? "That task is already finished" : e && e.offline ? "You're offline — try again when connected" : "Couldn't save that",
          e && e.status===409 ? "ok" : "err");
    await loadFollowups(); loadStats(); return; }
  const msg = act==="accept" ? (r.move==="drop" ? "Dropped" : "Planned for "+fuDay(r.date))
            : act==="done" ? "Marked done" : act==="drop" ? "Dropped" : "Okay — I'll ask again later";
  toast(msg, "ok", {label:"Undo", fn: async ()=>{
    await api("/followups/"+id+"/undo",{method:"POST"}).catch(()=>null);
    await loadFollowups(); loadStats(); try { loadActions(); } catch(_){} }});
  await loadFollowups(); loadStats();
  if (act!=="dismiss") { try { loadActions(); } catch(_){} }
}
async function loadConsolidation(){
  let offer = null;
  try { offer = (await api("/consolidation")).offer; } catch(e){}
  const host = $("consolCard");
  if (!host) return;
  if (!offer || !offer.tag || (offer.note_count||0) < 4){ host.innerHTML = ""; return; }
  host.innerHTML = `<div class="db-c db-offer"><p>You wrote <b>${offer.note_count}</b> notes on <b>#${esc(offer.tag)}</b> this week.
      Bring them together in one?</p>
      <button type="button" class="db-btn" id="consolYes" data-tag="${esc(offer.tag)}">${svgIcon("sparkle",16)} Write it up</button>
      <button type="button" class="db-btn txt" id="consolNo">Not now</button></div>`;
}
/* Write it up: the same Write from tags the person can use themselves, so the draft reads
   the notes within the model's limits, shows its sources and can be saved. */
async function consolWrite(tag){
  api("/consolidation/accept",{method:"POST"}).catch(()=>{});
  closeOverlays(); setReturn(false); switchView("vNotes");
  S.askScope = {tags:[tag], match:"any"};
  setAskKind("write"); setAskMode(true);
  await askQuestion("", false, {tags:[tag], match:"any"});
}
async function showErrors(){
  let sheet = $("errSheet");
  if (!sheet){
    sheet = document.createElement("div");
    sheet.className = "sheet"; sheet.id = "errSheet";
    sheet.innerHTML = `<div class="sh-hd">
      <button class="ibtn" id="errBack" aria-label="Back">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>
      </button><span class="sh-t">Agent errors</span></div>
      <div class="sh-sc" id="errBody"><div class="spinner"></div></div>`;
    document.body.appendChild(sheet);
  }
  sheet.classList.add("on");
  const body = $("errBody"); body.innerHTML = '<div class="spinner"></div>';
  try {
    const errs = (await api("/errors")).errors;
    if (!errs.length){
      body.innerHTML = `<div class="empty"><div class="empty-i">✅</div>
        <div class="empty-t">No failures right now</div>
        <div class="empty-b">Notes the agent couldn't process would show here with a retry.</div></div>`;
      return;
    }
    // Retry was the only action, so a note that will never enrich could not
    // leave this list. Every row now also offers Dismiss, and the header
    // offers to clear the lot — after a model outage they all failed together
    // and they are all the same decision.
    body.innerHTML = `<div style="display:flex;align-items:flex-start;gap:12px;margin-bottom:14px">
      <div style="flex:1;font-family:var(--fb);font-size:13.5px;color:var(--ink2);line-height:1.6">These
      notes couldn't be enriched — usually a transient model hiccup. Retry to re-queue,
      or dismiss to stop tracking it.</div>
      <button class="ghost" id="errClearAll" style="flex-shrink:0;padding:7px 12px;white-space:nowrap">Dismiss all</button>
      </div>`
      + errs.map(e=>`<div class="err-item" data-err-note="${esc(e.id)}" style="display:flex;
        align-items:center;gap:10px;padding:13px;border:1px solid var(--line);border-radius:12px;
        margin-bottom:9px;cursor:pointer">
        <span style="font-size:17px">⚠️</span>
        <div style="flex:1;min-width:0">
          <div style="font-family:var(--fb);font-size:14px;font-weight:600;color:var(--ink);
            white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(e.title)}</div>
          <div style="font-family:var(--fm);font-size:12px;color:var(--mut)">${esc(e.reason)}</div>
        </div>
        <button class="ghost" data-retry="${esc(e.id)}" style="flex-shrink:0;padding:7px 13px">Retry</button>
        <button class="ghost" data-err-dismiss="${esc(e.id)}" aria-label="Dismiss this error"
          style="flex-shrink:0;padding:7px 11px;color:var(--mut)">Dismiss</button>
      </div>`).join("");
  } catch(e){
    body.innerHTML = `<div class="empty"><div class="empty-i">📡</div>
      <div class="empty-t">Couldn't load errors</div></div>`;
  }
}

// Say why the brief is empty, because each reason has a different fix. The
// old sentence ("once the agent has notes to reflect on") was shown to people
// with hundreds of notes whose agent was simply not running.
function briefEmptyWords(st){
  if (st && st.agent_alive === false)
    return "The agent is off. Ask now and it will read your recent notes as soon as it's back.";
  if (st && (st.total_notes||0) === 0)
    return "Write a few notes and the model will tell you what connects them.";
  return "The model on this phone can read your last few days of notes and tell you what connects them.";
}
/* Asked for a new thought: look for it every few seconds for up to three minutes, so the
   person who asked sees it arrive instead of being told to come back. */
let _brT = 0;
async function briefWait(){
  const was = ((await api("/brief").catch(()=>({}))).brief||{}).updated_at || "", until = Date.now() + 180000;
  clearInterval(_brT);
  _brT = setInterval(async ()=>{
    const open = $("pulseSheet").classList.contains("on");
    if (Date.now() > until || !open){ clearInterval(_brT); if (open) loadBrief(); return; }
    const b = (await api("/brief").catch(()=>({}))).brief;
    if (b && b.updated_at !== was){ clearInterval(_brT); loadBrief(); }
  }, 4000);
}
async function loadBrief(){
  const slot = $("briefSlot"); if (!slot) return;
  let b; try { b = (await api("/brief")).brief; } catch(e){ slot.innerHTML = ""; return; }
  const v2 = b && b.v === 2;                    // older briefs listed dates and tasks in the model's words; those are facts now, below
  const again = `<button type="button" id="briefGen" class="db-ic brief-refresh" aria-label="Think again" title="Think again">${svgIcon("retry",19)}</button>`;
  if (v2 && b.thought){
    slot.innerHTML = `<section class="db-th" aria-label="A thought from your notes"><p class="db-th-t">${esc(b.thought)}</p>
      ${b.ask?`<button type="button" class="db-th-q" data-brief-ask="${esc(b.ask)}">${svgIcon("sparkle",17)}<span>${esc(b.ask)}</span></button>`:""}
      <div class="db-th-f"><span>From your notes, ${esc(relTime(b.updated_at))==="now"?"just now":esc(relTime(b.updated_at))+" ago"}</span>${again}</div></section>`;
    return;
  }
  const why = v2 && b.why === "quiet" ? "Nothing new in the last few days to think about."
    : v2 && b.why === "unsure" ? "The model's last try didn't match your notes, so it isn't shown."
    : v2 ? "" : briefEmptyWords(S.stats);
  slot.innerHTML = `<section class="db-th quiet"><p>${esc(why)}</p>
    <button type="button" id="briefGen" class="db-btn">${svgIcon("sparkle",16)} ${v2?"Try again":"Think about my notes"}</button></section>`;
}
// Uniform calendar date display. A resolved timestamp → "Jul 11, 2026 · 12:05 PM"
// (or date-only when there's no time). An unresolved hint ("next Monday") →
// shown as-is but capitalized, so the list reads consistently.
// Resolve an event to a real Date when possible — from a stored timestamp OR by
// parsing a relative hint ("today", "tomorrow at 11am", "next Monday", "July 15").
// Mirrors the agent's resolver so the dashboard shows sortable, uniform dates
// even when the DB only kept the fuzzy hint. Returns {date, hasTime} or null.
function resolveEventDate(ev){
  const r = (ev.datetime_resolved||"").trim();
  if (r){
    const iso = r.includes("T") ? r : r.replace(" ", "T");
    const d = new Date(iso);
    if (!isNaN(d)) return {date:d, hasTime:/\d{1,2}:\d{2}/.test(r)};
  }
  const h = (ev.datetime_hint||"").trim().toLowerCase();
  if (!h) return null;
  const now = new Date();
  const base = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const WD = {sunday:0,monday:1,tuesday:2,wednesday:3,thursday:4,friday:5,saturday:6};
  let hh=null, mm=0;
  let tm = h.match(/(\d{1,2}):(\d{2})\s*(am|pm)?/) || h.match(/(\d{1,2})\s*(am|pm)/);
  if (tm){
    hh = parseInt(tm[1],10); mm = tm[2] && /^\d+$/.test(tm[2]) ? parseInt(tm[2],10) : 0;
    const ap = (h.match(/(am|pm)/)||[])[1];
    if (ap==="pm" && hh<12) hh+=12; if (ap==="am" && hh===12) hh=0;
  } else if (/\bevening\b|\btonight\b/.test(h)) hh=19;
  else if (/\bafternoon\b/.test(h)) hh=14;
  else if (/\bmorning\b/.test(h)) hh=9;
  else if (/\bnoon\b/.test(h)) hh=12;
  else if (/\bmidnight\b/.test(h)) hh=0;
  const setT = d => { if (hh!==null){ d.setHours(hh,mm,0,0); return true; } return false; };

  let d = null;
  if (/^today\b|^tonight\b/.test(h)) d = new Date(base);
  else if (/^tomorrow\b/.test(h)){ d=new Date(base); d.setDate(d.getDate()+1); }
  else if (/^yesterday\b/.test(h)){ d=new Date(base); d.setDate(d.getDate()-1); }
  else {
    let m = h.match(/^(next|this)\s+(\w+)/);
    if (m && WD[m[2]]!==undefined){
      let ahead=(WD[m[2]]-base.getDay()+7)%7; if(ahead===0)ahead=7;
      d=new Date(base); d.setDate(d.getDate()+ahead);
    } else {
      const fw=(h.split(/[\s,]/)[0]||"");
      if (WD[fw]!==undefined){ let ahead=(WD[fw]-base.getDay()+7)%7; if(ahead===0)ahead=7; d=new Date(base); d.setDate(d.getDate()+ahead); }
      else {
        const dm = h.match(/([a-z]{3,9})\s+(\d{1,2})/);
        if (dm){
          const parsed = new Date(`${dm[1]} ${dm[2]}, ${now.getFullYear()}`);
          if (!isNaN(parsed)) d=parsed;
        } else {
          const p=new Date(h); if(!isNaN(p)) d=p;
        }
      }
    }
  }
  if (!d) return null;
  const hasTime = setT(d);
  return {date:d, hasTime};
}
function fmtEventDate(ev){
  const res = resolveEventDate(ev);
  if (res){
    const dateStr = res.date.toLocaleDateString(undefined,{month:"short",day:"numeric",year:"numeric"});
    if (res.hasTime){
      const timeStr = res.date.toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit"});
      return `${dateStr} · ${timeStr}`;
    }
    return dateStr;
  }
  const h = (ev.datetime_hint||"").trim();
  return h ? h.charAt(0).toUpperCase()+h.slice(1) : "No date set";
}
function dRow(icon, label, val, flag, nav){
  const tappable = nav ? ` data-pulse-nav="${nav}" role="button" tabindex="0" style="cursor:pointer"` : "";
  const chev = nav ? '<svg class="drow-chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 18l6-6-6-6"/></svg>' : "";
  return `<div class="drow"${tappable}><div class="drow-i${flag?" warn":""}">${svgIcon(icon,17)}</div>
    <div class="drow-t">${label}</div><div class="drow-v${flag?" warn":""}">${val}</div>${chev}</div>`;
}
