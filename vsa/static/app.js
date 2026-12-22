// SceneSift dashboard. No build step, no external libraries.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const VEHICLES = new Set(["car", "truck", "bus", "motorcycle", "bicycle"]);

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.detail || body || r.statusText);
  return body;
}
const postJSON = (url, data) => api(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(data) });

function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), err ? 7000 : 3500);
}

function fmtDur(s) {
  if (s == null || isNaN(s)) return "";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(sec).padStart(2, "0");
}
const fmtWall = (t) => (t ? new Date(t * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "medium" }) : "");
const fmtClock = (t) => new Date(t * 1000).toLocaleTimeString();

function category(ev) {
  if (ev.type === "object") return VEHICLES.has(ev.label) ? "vehicle" : "person";
  return ev.type; // motion | plate | face | text
}
function eventTitle(ev) {
  if (ev.type === "plate") return "Plate";
  if (ev.type === "face") return ev.label;
  if (ev.type === "text") return "Text";
  return ev.label;
}
function eventTime(ev) {
  if (ev.source_kind === "camera") return fmtWall(ev.t_start);
  const span = ev.t_end > ev.t_start + 0.5 ? `${fmtDur(ev.t_start)}–${fmtDur(ev.t_end)}` : fmtDur(ev.t_start);
  return span;
}
function eventBody(ev) {
  let html = "";
  if (ev.type === "plate" || (ev.type === "object" && ev.text)) html += ` <span class="plate-text">${esc(ev.text)}</span>`;
  if (ev.type === "text") html += ` <span class="mono">${esc(ev.text)}</span>`;
  if (ev.type === "face") html += ` <span class="small muted">match ${Math.round((ev.confidence || 0) * 100)}%</span>`;
  let desc = ev.description ? esc(ev.description) : "";
  if (!desc && ev.desc_status === "pending") desc = "<i>Description pending…</i>";
  return { inline: html, desc };
}

// ---------------------------------------------------------------- status bar
async function refreshStatus() {
  try {
    const s = await api("/api/status");
    const pills = [`<span class="pill ok">${esc(s.device.toUpperCase())}</span>`];
    if (s.describe.enabled) pills.push(`<span class="pill ${s.describe.available ? "ok" : "warn"}" title="${esc(s.describe.message)}">Descriptions ${s.describe.available ? "on" : "paused"}${s.pending_descriptions ? " · " + s.pending_descriptions + " queued" : ""}</span>`);
    pills.push(`<span class="pill ${s.faces ? "ok" : ""}">Faces ${s.faces ? "on" : "off"}</span>`);
    const L = s.licence;
    pills.push(`<a class="pill ${L.licensed ? (L.banner ? "warn" : "ok") : "warn"}" href="/licence" title="Licence details">${esc(L.edition)}</a>`);
    $("#status").innerHTML = pills.join("");
    const banner = $("#banner");
    const parts = [];
    if (s.describe.enabled && !s.describe.available) {
      parts.push(`<div class="banner">${esc(s.describe.message).replace(/(ollama [a-z]+[^ ]*( [\w.:-]+)?)$/i, "<code>$1</code>")}. Everything else keeps working; descriptions are filled in once it's available.</div>`);
    }
    if (L.banner && document.body.dataset.page !== "licence") parts.push(`<div class="banner">${esc(L.banner)} <a href="/licence">Licence details</a></div>`);
    banner.innerHTML = parts.join("");
  } catch (e) { /* server restarting */ }
}

// ---------------------------------------------------------------- sources page
async function sourcesPage() {
  const tbody = $("#sources");
  async function load() {
    const rows = await api("/api/sources");
    $("#no-sources").hidden = rows.length > 0;
    tbody.innerHTML = rows.map((s) => {
      const st = s.status;
      const prog = st === "processing" ? `<span class="progress"><i style="width:${(s.progress * 100).toFixed(1)}%"></i></span>${Math.round(s.progress * 100)}%` : "";
      const thumb = s.kind === "camera"
        ? `<img class="snap" src="/snapshot/${s.id}?t=${Date.now()}" onerror="this.style.visibility='hidden'">`
        : `<span class="badge">file</span>`;
      const actions = [];
      if (s.kind === "file") {
        if (["processing", "queued"].includes(st)) actions.push(`<button class="ghost sm" data-act="stop" data-id="${s.id}">Stop</button>`);
        else actions.push(`<button class="ghost sm" data-act="reprocess" data-id="${s.id}">Re-run</button>`);
      } else {
        actions.push(s.enabled ? `<button class="ghost sm" data-act="stop" data-id="${s.id}">Stop</button>` : `<button class="ghost sm" data-act="start" data-id="${s.id}">Start</button>`);
      }
      actions.push(`<button class="danger sm" data-act="delete" data-id="${s.id}">Remove</button>`);
      return `<tr>
        <td>${thumb}</td>
        <td><a href="/source/${s.id}">${esc(s.name)}</a><div class="small muted mono" title="${esc(s.location)}">${esc(s.kind === "camera" ? s.location.replace(/\/\/[^@/]*@/, "//•••@") : s.location).slice(0, 70)}</div></td>
        <td><span class="badge ${esc(st)}">${esc(st)}</span> ${prog}${s.error ? `<div class="small" style="color:var(--bad)">${esc(s.error)}</div>` : ""}</td>
        <td class="num">${s.kind === "file" ? fmtDur(s.duration) : "live"}</td>
        <td class="num">${s.n_people}</td><td class="num">${s.n_vehicles}</td><td class="num">${s.n_plates}</td><td class="num">${s.n_events}</td>
        <td class="num"><span class="row" style="justify-content:flex-end">${actions.join("")}</span></td></tr>`;
    }).join("");
  }
  tbody.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const { act, id } = b.dataset;
    try {
      if (act === "delete") {
        if (!confirm("Remove this source and all of its events and thumbnails? The original video file is not deleted.")) return;
        await api(`/api/sources/${id}`, { method: "DELETE" });
      } else await api(`/api/sources/${id}/${act}`, { method: "POST" });
      load();
    } catch (err) { toast(err.message, true); }
  });
  $("#scan-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await postJSON("/api/sources/scan", { path: e.target.path.value });
      toast(r.message || "Added"); load();
    } catch (err) { toast(err.message, true); }
  });
  $("#upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    btn.disabled = true; btn.textContent = "Uploading…";
    try {
      await api("/api/sources/upload", { method: "POST", body: new FormData(e.target) });
      e.target.reset(); toast("Uploaded, analysis queued"); load();
    } catch (err) { toast(err.message, true); }
    btn.disabled = false; btn.textContent = "Upload";
  });
  $("#camera-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await postJSON("/api/sources/camera", { name: e.target.name.value, url: e.target.url.value });
      e.target.reset(); toast("Camera added"); load();
    } catch (err) { toast(err.message, true); }
  });
  await load();
  setInterval(load, 2500);
}

// ---------------------------------------------------------------- source page
async function sourcePage() {
  const root = $("#source");
  const sid = root.dataset.id, kind = root.dataset.kind;
  let duration = parseFloat(root.dataset.duration) || 0;
  const player = $("#player");
  const cats = ["motion", "person", "vehicle", "plate", "face", "text"];
  const on = new Set(cats);
  let events = [];

  if (player) {
    player.addEventListener("loadedmetadata", () => { if (player.duration) duration = player.duration; drawLanes(); });
    player.addEventListener("error", () => { $("#codec-note").hidden = false; });
    player.addEventListener("timeupdate", movePlayhead);
  } else {
    setInterval(() => { $("#live").src = `/snapshot/${sid}?t=${Date.now()}`; }, 2000);
  }

  function range() {
    if (kind === "file") return [0, duration || Math.max(1, ...events.map((e) => e.t_end))];
    const now = Date.now() / 1000;
    const first = events.length ? Math.min(...events.map((e) => e.t_start)) : now - 3600;
    return [Math.max(first, now - 6 * 3600), now];
  }
  function seek(ev) {
    if (player && kind === "file") { player.currentTime = Math.max(0, ev.t_start - 1); player.play().catch(() => {}); }
  }
  function drawLanes() {
    const [a, b] = range(), span = Math.max(1e-6, b - a);
    const present = cats.filter((c) => events.some((e) => category(e) === c));
    $("#lanes").innerHTML = present.map((c) => {
      const bars = events.filter((e) => category(e) === c && e.t_end >= a).map((e) => {
        const l = ((Math.max(e.t_start, a) - a) / span) * 100, w = ((e.t_end - Math.max(e.t_start, a)) / span) * 100;
        return `<i class="c-${c}" style="left:${l}%;width:${Math.max(w, 0.3)}%" data-id="${e.id}" title="${esc(eventTitle(e))} · ${esc(eventTime(e))}${e.text ? " · " + esc(e.text) : ""}"></i>`;
      }).join("");
      return `<div class="lane"><span class="name">${c}</span><div class="track" data-cat="${c}">${bars}<span class="playhead"></span></div></div>`;
    }).join("") + (kind === "file" ? `<div class="lane"><span></span><div class="row small muted" style="justify-content:space-between"><span>0:00</span><span>${fmtDur(b)}</span></div></div>`
      : `<div class="lane"><span></span><div class="row small muted" style="justify-content:space-between"><span>${fmtClock(a)}</span><span>now</span></div></div>`);
    movePlayhead();
  }
  function movePlayhead() {
    if (!player) { document.querySelectorAll(".playhead").forEach((p) => (p.style.display = "none")); return; }
    const [a, b] = range();
    const pct = ((player.currentTime - a) / Math.max(1e-6, b - a)) * 100;
    document.querySelectorAll(".playhead").forEach((p) => (p.style.left = pct + "%"));
  }
  $("#lanes").addEventListener("click", (e) => {
    const bar = e.target.closest("i[data-id]");
    if (bar) {
      const ev = events.find((x) => String(x.id) === bar.dataset.id);
      if (ev) { seek(ev); document.querySelector(`.ev[data-id="${ev.id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
      return;
    }
    const track = e.target.closest(".track");
    if (track && player) {
      const r = track.getBoundingClientRect(), [a, b] = range();
      player.currentTime = a + ((e.clientX - r.left) / r.width) * (b - a);
    }
  });
  function drawChips() {
    const counts = Object.fromEntries(cats.map((c) => [c, events.filter((e) => category(e) === c).length]));
    $("#chips").innerHTML = cats.filter((c) => counts[c]).map((c) =>
      `<span class="chip ${on.has(c) ? "on" : ""}" data-cat="${c}"><span class="dotc c-${c}"></span> ${c} ${counts[c]}</span>`).join("");
  }
  $("#chips").addEventListener("click", (e) => {
    const c = e.target.closest(".chip");
    if (!c) return;
    on.has(c.dataset.cat) ? on.delete(c.dataset.cat) : on.add(c.dataset.cat);
    drawChips(); drawList();
  });
  function drawList() {
    const shown = events.filter((e) => on.has(category(e)));
    if (kind === "camera") shown.reverse();
    $("#events").innerHTML = shown.length ? shown.map((e) => {
      const b = eventBody(e), c = category(e);
      return `<div class="ev" data-id="${e.id}">
        ${e.thumb ? `<img loading="lazy" src="/thumbs/${esc(e.thumb)}" alt="">` : `<div></div>`}
        <div><div class="head"><span class="dotc c-${c}"></span><span class="lbl">${esc(eventTitle(e))}</span>${b.inline}
          <span class="small muted mono" style="margin-left:auto">${esc(eventTime(e))}</span></div>
          ${b.desc ? `<div class="desc">${b.desc}</div>` : ""}</div></div>`;
    }).join("") : `<div class="empty">No events yet.</div>`;
  }
  $("#events").addEventListener("click", (e) => {
    const card = e.target.closest(".ev");
    const ev = card && events.find((x) => String(x.id) === card.dataset.id);
    if (ev) seek(ev);
  });
  async function load() {
    const prev = events.length;
    events = await api(`/api/events?source_id=${sid}&limit=5000`);
    const src = (await api("/api/sources")).find((s) => String(s.id) === sid);
    if (src) { const b = $("#src-status"); b.textContent = src.status + (src.status === "processing" ? ` ${Math.round(src.progress * 100)}%` : ""); b.className = "badge " + src.status; }
    if (events.length !== prev || events.some((e) => e.desc_status === "pending")) { drawChips(); drawList(); }
    drawLanes();
    return src;
  }
  const src = await load();
  setInterval(load, kind === "camera" || (src && src.status !== "done") ? 3000 : 10000);
}

// ---------------------------------------------------------------- search page
async function searchPage() {
  const form = $("#search-form");
  const params = () => {
    const p = new URLSearchParams();
    for (const [k, v] of new FormData(form)) if (v) p.set(k, v);
    return p;
  };
  async function run() {
    const p = params();
    p.set("order", "desc");
    history.replaceState(null, "", "?" + p.toString());
    $("#exp-csv").href = "/api/export?format=csv&" + p; $("#exp-json").href = "/api/export?format=json&" + p;
    const rows = await api("/api/events?limit=600&" + p);
    $("#result-count").textContent = `${rows.length}${rows.length === 600 ? "+" : ""} result(s)`;
    $("#results").innerHTML = rows.length ? rows.map((e) => {
      const b = eventBody(e), c = category(e);
      return `<a class="card" href="/source/${e.source_id}" style="color:inherit;text-decoration:none">
        ${e.thumb ? `<img loading="lazy" src="/thumbs/${esc(e.thumb)}" alt="">` : ""}
        <div class="body"><div class="row"><span class="dotc c-${c}"></span><b style="text-transform:capitalize">${esc(eventTitle(e))}</b>${b.inline}</div>
          <div class="small muted">${esc(e.source_name)} · ${esc(eventTime(e))} · ${esc(fmtWall(e.wall_start))}</div>
          ${b.desc ? `<div class="desc">${b.desc}</div>` : ""}</div></a>`;
    }).join("") : `<div class="empty">Nothing matches.</div>`;
  }
  const init = new URLSearchParams(location.search);
  for (const [k, v] of init) if (form.elements[k]) form.elements[k].value = v;
  form.addEventListener("submit", (e) => { e.preventDefault(); run().catch((err) => toast(err.message, true)); });
  run();
}

// ---------------------------------------------------------------- summary page
const SERIES = [["person", "var(--person)"], ["car", "var(--vehicle)"], ["truck", "#e07b39"], ["bus", "#d4a017"], ["motorcycle", "#b5651d"], ["bicycle", "#9ccc65"]];
async function summaryPage() {
  const data = await api("/api/summary");
  // stacked bars per hour
  const hours = [...new Set(data.by_hour.map((r) => r.hour))];
  const chart = $("#chart");
  if (!hours.length) chart.innerHTML = `<div class="empty">No people or vehicles detected yet.</div>`;
  else {
    const byH = Object.fromEntries(hours.map((h) => [h, {}]));
    data.by_hour.forEach((r) => (byH[r.hour][r.label] = r.n));
    const totals = hours.map((h) => Object.values(byH[h]).reduce((a, b) => a + b, 0));
    const max = Math.max(...totals), W = 1000, H = 240, pad = 30, slot = (W - pad) / hours.length;
    const bw = Math.min(slot, 56), off = (slot - bw) / 2; // cap bar width when there are few hours
    let bars = "";
    hours.forEach((h, i) => {
      let y = H - 20;
      SERIES.forEach(([lab, col]) => {
        const n = byH[h][lab] || 0;
        if (!n) return;
        const bh = (n / max) * (H - 40);
        y -= bh;
        bars += `<rect x="${pad + i * slot + off + 1}" y="${y}" width="${Math.max(1, bw - 2)}" height="${bh}" fill="${col}"><title>${esc(h)} · ${lab}: ${n}</title></rect>`;
      });
    });
    const step = Math.ceil(hours.length / 10);
    const labels = hours.map((h, i) => (i % step ? "" : `<text x="${pad + i * slot + slot / 2}" y="${H - 4}" fill="#8b97a5" font-size="11" text-anchor="middle">${esc(h.slice(5))}</text>`)).join("");
    chart.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      <text x="0" y="14" fill="#8b97a5" font-size="11">${max}</text><line x1="${pad}" x2="${W}" y1="${H - 20}" y2="${H - 20}" stroke="#27303a"/>${bars}${labels}</svg>
      <div class="legend">${SERIES.filter(([l]) => data.by_hour.some((r) => r.label === l)).map(([l, c]) => `<span><span class="dotc" style="background:${c}"></span> ${l}</span>`).join("")}</div>`;
  }
  // totals table
  const cols = [...new Set(data.by_label.map((r) => (r.type === "object" ? r.label : r.type)))];
  const bySrc = {};
  data.by_label.forEach((r) => {
    const s = (bySrc[r.source_id] ??= { name: r.source_name, id: r.source_id });
    const k = r.type === "object" ? r.label : r.type;
    s[k] = (s[k] || 0) + r.n;
  });
  $("#totals-head").innerHTML = `<tr><th>Source</th>${cols.map((c) => `<th class="num">${esc(c)}</th>`).join("")}</tr>`;
  $("#totals").innerHTML = Object.values(bySrc).map((s) => `<tr><td><a href="/source/${s.id}">${esc(s.name)}</a></td>${cols.map((c) => `<td class="num">${s[c] || 0}</td>`).join("")}</tr>`).join("")
    || `<tr><td class="muted">No data yet</td></tr>`;
}

// ---------------------------------------------------------------- people page
async function peoplePage() {
  async function load() {
    const ids = await api("/api/identities");
    const card = (p) => `<div class="card person" data-id="${p.id}">
      ${p.thumb ? `<img src="/thumbs/${esc(p.thumb)}" alt="">` : `<div style="height:170px;background:#000"></div>`}
      <div class="body"><b>${esc(p.name)}</b>
        <div class="small muted">${p.n_sightings} sighting(s)${p.last_seen ? " · last " + esc(fmtWall(p.last_seen)) : ""}</div>
        ${p.notes ? `<div class="small muted">${esc(p.notes)}</div>` : ""}
        <div class="row" style="margin-top:8px">
          <a class="btn ghost sm" href="/search?type=face&q=${encodeURIComponent(p.name)}" style="padding:3px 9px;font-size:12px">Sightings</a>
          ${p.kind === "known"
            ? `<label class="btn ghost sm" style="padding:3px 9px;font-size:12px">+ Photos<input type="file" accept="image/*" multiple hidden data-act="photos"></label>`
            : `<button class="ghost sm" data-act="name">Name</button>`}
          <button class="danger sm" data-act="delete">Delete</button>
        </div></div></div>`;
    const known = ids.filter((p) => p.kind === "known"), unknown = ids.filter((p) => p.kind === "unknown");
    $("#known").innerHTML = known.map(card).join("") || `<div class="empty">Nobody enrolled yet.</div>`;
    $("#unknown").innerHTML = unknown.map(card).join("") || `<div class="empty">No unknown faces yet.</div>`;
  }
  $("#enrol-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api("/api/identities", { method: "POST", body: new FormData(e.target) });
      toast(`Enrolled with ${r.added} photo(s)` + (r.no_face.length ? `; no face found in ${r.no_face.join(", ")}` : ""));
      e.target.reset(); load();
    } catch (err) { toast(err.message, true); }
  });
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const id = b.closest(".person").dataset.id;
    try {
      if (b.dataset.act === "delete") {
        if (!confirm("Delete this identity, its stored face samples and all of its sightings? This cannot be undone.")) return;
        await api(`/api/identities/${id}`, { method: "DELETE" });
      } else if (b.dataset.act === "name") {
        const name = prompt("Name for this person (an existing name merges them):");
        if (!name) return;
        await postJSON(`/api/identities/${id}/rename`, { name });
      }
      load();
    } catch (err) { toast(err.message, true); }
  });
  document.addEventListener("change", async (e) => {
    if (e.target.dataset.act !== "photos") return;
    const id = e.target.closest(".person").dataset.id, fd = new FormData();
    [...e.target.files].forEach((f) => fd.append("files", f));
    try {
      const r = await api(`/api/identities/${id}/photos`, { method: "POST", body: fd });
      toast(`Added ${r.added} photo(s)` + (r.no_face.length ? `; no face in ${r.no_face.join(", ")}` : ""));
      load();
    } catch (err) { toast(err.message, true); }
  });
  load();
}

// ---------------------------------------------------------------- boot
refreshStatus();
setInterval(refreshStatus, 5000);
// ---------------------------------------------------------------- licence page
async function licencePage() {
  $("#licence-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const r = await api("/api/licence", { method: "POST", body: fd });
      toast(`Licence installed: ${r.edition}` + (r.restart_needed ? ". Restart the app to apply face recognition." : ""));
      setTimeout(() => location.reload(), 1200);
    } catch (err) { toast(err.message, true); }
  });
}

const pageInit = { licence: licencePage, sources: sourcesPage, source: sourcePage, search: searchPage, summary: summaryPage, people: peoplePage }[document.body.dataset.page];
if (pageInit) pageInit().catch((e) => toast(e.message, true));
