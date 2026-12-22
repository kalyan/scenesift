// Incident review pages. Uses helpers from app.js ($, esc, api, postJSON, toast, fmtDur, fmtWall).
"use strict";

const KIND = { strike: "Possible strike", kick: "Possible kick", on_ground: "On the ground" };
const COMP = [
  ["strikes", "strikes"], ["kicks", "kicks"], ["on_downed", "at person on ground"], ["initiated", "acted first"],
  ["near_down_s", "s near person on ground"], ["violent_presence_s", "s during violence"],
];

async function incidentsPage() {
  async function load() {
    const rows = await api("/api/incidents");
    $("#incidents").innerHTML = rows.map((i) => `<tr>
      <td><a href="/incident/${i.id}">${esc(i.name)}</a>${i.notes ? `<div class="small muted">${esc(i.notes)}</div>` : ""}</td>
      <td><span class="badge ${i.status === "ready" ? "done" : i.status === "analysing" ? "processing" : i.status}">${esc(i.status)}</span>
        ${i.status === "analysing" ? Math.round(i.progress * 100) + "%" : ""}</td>
      <td class="num">${i.n_sources}</td><td class="num">${i.n_people}</td><td class="num">${i.n_confirmed}</td>
      <td class="small muted">${esc(fmtWall(i.created_at))}</td>
      <td class="num"><a class="btn ghost sm" style="padding:3px 9px;font-size:12px" href="/incident/${i.id}">Open</a></td></tr>`).join("")
      || `<tr><td colspan="7" class="muted">No incidents yet.</td></tr>`;
  }
  $("#new-incident").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const source_ids = [...f.querySelectorAll("input[name=source]:checked")].map((c) => +c.value);
    try {
      const r = await postJSON("/api/incidents", { name: f.name.value, notes: f.notes.value, source_ids });
      location.href = `/incident/${r.id}`;
    } catch (err) { toast(err.message, true); }
  });
  await load();
  setInterval(load, 4000);
}

async function incidentPage() {
  const iid = $("#incident").dataset.id;
  const player = $("#player");
  let data = null, selected = null, current = null; // current = {source_id, t}

  function incTime(sid, t) { const s = data.sources.find((x) => x.id === sid); return t + (s ? s.offset : 0); }
  function play(sid, t, label) {
    const s = data.sources.find((x) => x.id === sid);
    $("#player-label").textContent = (label ? label + " · " : "") + (s ? s.name : "");
    const go = () => { player.currentTime = Math.max(0, t - 1.5); player.play().catch(() => {}); };
    if (!current || current.source_id !== sid) {
      player.src = `/video/${sid}`;
      player.addEventListener("loadedmetadata", go, { once: true });
    } else go();
    current = { source_id: sid, t };
  }
  player.addEventListener("timeupdate", () => {
    if (current) $("#player-time").textContent = `video ${fmtDur(player.currentTime)} · incident ${fmtDur(incTime(current.source_id, player.currentTime))}`;
  });

  // ---- step 1: sync
  function drawSync() {
    const synced = data.sources.filter((s) => s.sync_t != null).length;
    $("#sync-summary").textContent = data.sources.length < 2 ? "(one recording: nothing to line up)"
      : `${synced}/${data.sources.length} recordings have a sync point`;
    $("#sync-grid").innerHTML = data.sources.map((s) => `<div class="card" data-sid="${s.id}">
      <video src="/video/${s.id}" controls preload="metadata" style="max-height:200px"></video>
      <div class="body"><b>${esc(s.name)}</b>
        <div class="small muted">Sync point: ${s.sync_t != null ? fmtDur(s.sync_t) : "not set"} · offset ${s.offset >= 0 ? "+" : ""}${s.offset.toFixed(2)}s</div>
        <div class="row" style="margin-top:6px"><button class="sm" data-act="sync">Set sync point here</button>
          <input type="number" step="0.1" value="${s.offset}" style="width:90px" title="Offset in seconds"><button class="ghost sm" data-act="offset">Set offset</button></div>
      </div></div>`).join("");
  }
  $("#sync-grid").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const card = b.closest(".card"), sid = +card.dataset.sid;
    const body = b.dataset.act === "sync" ? { source_id: sid, sync_t: card.querySelector("video").currentTime }
      : { source_id: sid, offset: parseFloat(card.querySelector("input").value) || 0 };
    try { const r = await postJSON(`/api/incidents/${iid}/sync`, body); data.sources = r.sources; drawSync(); toast("Saved"); }
    catch (err) { toast(err.message, true); }
  });

  // ---- step 2: people
  function why(c) {
    return COMP.filter(([k]) => c[k]).map(([k, txt]) => `<span class="${["strikes", "kicks", "on_downed", "initiated"].includes(k) ? "hot" : ""}">${c[k]} ${txt}</span>`).join("");
  }
  function drawPeople() {
    $("#no-people").hidden = data.people.length > 0;
    $("#people").innerHTML = data.people.map((p, i) => `<tr data-pid="${p.id}" class="${p.id === selected ? "sel" : ""} ${p.status === "dismissed" ? "dismissed" : ""}" style="cursor:pointer">
      <td class="muted">${i + 1}</td>
      <td style="white-space:nowrap">${p.thumbs.slice(0, 3).map((t) => `<img class="mini" src="/thumbs/${esc(t)}">`).join("")}</td>
      <td><b>${esc(p.label)}</b><div class="small muted">${p.n_cameras} camera${p.n_cameras === 1 ? "" : "s"} · first seen ${fmtDur(p.components.first_seen)}</div>
        ${p.was_down ? `<div class="victim">was on the ground (possible victim)</div>` : ""}</td>
      <td class="num"><b>${p.score}</b></td>
      <td><div class="why">${why(p.components) || '<span>present only</span>'}</div></td>
      <td class="small st-${p.status}">${p.status}</td></tr>`).join("");
  }
  $("#people").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-pid]");
    if (tr) showPerson(+tr.dataset.pid);
  });

  async function showPerson(pid) {
    selected = pid;
    drawPeople();
    const r = await api(`/api/incidents/${iid}/people/${pid}`);
    const p = r.person;
    const others = data.people.filter((x) => x.id !== pid);
    $("#detail").innerHTML = `
      <div class="row" style="justify-content:space-between"><h2 style="margin:0">${esc(p.label)}</h2><span class="st-${p.status}">${p.status}</span></div>
      <div class="row" style="margin:8px 0">
        <button class="sm" data-review="confirmed">Confirm after viewing</button>
        <button class="ghost sm" data-review="dismissed">Dismiss</button>
        <button class="ghost sm" data-review="unreviewed">Reset</button>
      </div>
      <textarea id="notes" placeholder="Reviewer notes: what you saw, clothing, anything to check">${esc(p.notes || "")}</textarea>
      <div class="row" style="margin:6px 0 12px"><button class="ghost sm" id="save-notes">Save notes</button>
        <select id="merge-into"><option value="">Same person as…</option>${others.map((o) => `<option value="${o.id}">${esc(o.label)}</option>`).join("")}</select>
        <button class="ghost sm" id="merge">Merge</button></div>
      <h3 style="font-size:13px;margin:6px 0">Seen on</h3>
      ${r.tracks.map((t) => `<div class="actrow" data-sid="${t.source_id}" data-t="${t.t_start}">
          ${t.thumb ? `<img src="/thumbs/${esc(t.thumb)}" style="height:90px;width:auto">` : "<div></div>"}
          <div><b>${esc(t.source_name)}</b><div class="small muted">video ${fmtDur(t.t_start)}–${fmtDur(t.t_end)} · incident ${fmtDur(t.t_start + t.offset)}</div></div></div>`).join("")}
      <h3 style="font-size:13px;margin:12px 0 6px">Flagged moments (${r.actions.length})</h3>
      ${r.actions.map((a) => {
        const target = a.target_person ? data.people.find((x) => x.id === a.target_person) : null;
        return `<div class="actrow" data-sid="${a.source_id}" data-t="${a.t}">
          ${a.frame ? `<img src="/thumbs/${esc(a.frame)}">` : "<div></div>"}
          <div><b>${KIND[a.kind] || a.kind}</b>${target ? ` towards ${esc(target.label)}` : ""}${a.target_down ? " <span class='victim'>(on ground)</span>" : ""}
            <div class="small muted">${esc(a.source_name)} · video ${fmtDur(a.t)} · incident ${fmtDur(a.t + a.offset)}${a.strength ? ` · speed ${a.strength}` : ""}</div></div></div>`;
      }).join("") || `<div class="muted small">No strikes, kicks or falls flagged. Present in the footage only.</div>`}`;
    if (r.actions.length) play(r.actions[0].source_id, r.actions[0].t, p.label);
    else if (r.tracks.length) play(r.tracks[0].source_id, r.tracks[0].t_start, p.label);
  }
  $("#detail").addEventListener("click", async (e) => {
    const row = e.target.closest(".actrow");
    if (row) { play(+row.dataset.sid, +row.dataset.t, data.people.find((x) => x.id === selected)?.label); return; }
    const rb = e.target.closest("button[data-review]");
    try {
      if (rb) {
        await postJSON(`/api/incidents/${iid}/people/${selected}`, { status: rb.dataset.review, notes: $("#notes").value });
      } else if (e.target.id === "save-notes") {
        await postJSON(`/api/incidents/${iid}/people/${selected}`, { notes: $("#notes").value });
        toast("Notes saved");
      } else if (e.target.id === "merge") {
        const into = +$("#merge-into").value;
        if (!into) return;
        if (!confirm("Merge these two labels into one person? Do this only if the footage shows they are the same person.")) return;
        await postJSON(`/api/incidents/${iid}/people/${selected}/merge`, { into });
        selected = into;
      } else return;
      await load();
      showPerson(selected);
    } catch (err) { toast(err.message, true); }
  });

  function drawSegments() {
    $("#segments").innerHTML = data.segments.map((g) => `<div class="ev" data-sid="${g.source_id}" data-t="${g.t_start}">
      ${g.frame ? `<img src="/thumbs/${esc(g.frame)}">` : "<div></div>"}
      <div><div class="head"><span class="dotc" style="background:var(--bad)"></span><b>${esc(g.source_name)}</b>
        <span class="small muted mono" style="margin-left:auto">incident ${fmtDur(g.t_start + g.offset)}–${fmtDur(g.t_end + g.offset)}</span></div>
        <div class="desc">${g.description ? esc(g.description) : `activity score ${g.score}`}</div></div></div>`).join("")
      || `<div class="empty">No violent segments detected${data.incident.status === "ready" ? "" : " yet"}.</div>`;
  }
  $("#segments").addEventListener("click", (e) => {
    const c = e.target.closest(".ev");
    if (c) play(+c.dataset.sid, +c.dataset.t, "Segment");
  });

  // ---- header
  function drawHeader() {
    const i = data.incident, b = $("#inc-status");
    b.textContent = i.status + (i.status === "analysing" ? ` ${Math.round(i.progress * 100)}%` : "");
    b.className = "badge " + (i.status === "ready" ? "done" : i.status === "analysing" ? "processing" : i.status);
    $("#inc-msg").textContent = i.message || (i.analysed_at ? `Analysed ${fmtWall(i.analysed_at)}` : "Not analysed yet.");
    $("#btn-analyse").hidden = i.status === "analysing";
    $("#btn-analyse").textContent = i.analysed_at ? "Re-analyse" : "Analyse";
    $("#btn-stop").hidden = i.status !== "analysing";
  }
  $("#btn-analyse").addEventListener("click", async () => {
    if (data.incident.analysed_at && !confirm("Re-analysing replaces the current persons of interest and reviews. Continue?")) return;
    try { await api(`/api/incidents/${iid}/analyse`, { method: "POST" }); load(); } catch (err) { toast(err.message, true); }
  });
  $("#btn-stop").addEventListener("click", () => api(`/api/incidents/${iid}/stop`, { method: "POST" }).then(load));
  $("#btn-delete").addEventListener("click", async () => {
    if (!confirm("Delete this incident review and its results? The original recordings are not touched.")) return;
    await api(`/api/incidents/${iid}`, { method: "DELETE" });
    location.href = "/incidents";
  });
  $("#btn-export").addEventListener("click", async (e) => {
    const btn = e.target;
    btn.disabled = true; btn.textContent = "Building…";
    try {
      const r = await postJSON(`/api/incidents/${iid}/export`, { reviewer: $("#reviewer").value });
      toast("Evidence pack ready");
      window.open(r.report, "_blank");
      location.href = r.zip;
    } catch (err) { toast(err.message, true); }
    btn.disabled = false; btn.textContent = "Export evidence pack";
  });

  let lastSig = "";
  async function load() {
    data = await api(`/api/incidents/${iid}`);
    drawHeader();
    const sig = JSON.stringify([data.people.map((p) => [p.id, p.status, p.score]), data.segments.length, data.sources.map((s) => s.offset)]);
    if (sig !== lastSig) { lastSig = sig; drawPeople(); drawSegments(); }
  }
  await load();
  drawSync();
  if (!data.incident.analysed_at && data.sources.length > 1) $("#sync-panel").open = true;
  setInterval(() => { if (data.incident.status === "analysing") load(); }, 2000);
}

const incInit = { incidents: incidentsPage, incident: incidentPage }[document.body.dataset.page];
if (incInit) incInit().catch((e) => toast(e.message, true));
