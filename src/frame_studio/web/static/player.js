"use strict";
// Player: frame index = round(mediaTime * proxy_fps). Proxy frame i = decoded source frame i.

const root = document.querySelector(".player-layout");
const VID = root.dataset.vid;
const video = document.getElementById("video");
const $ = id => document.getElementById(id);
const COLORS = ["#2563eb", "#d97706", "#059669", "#db2777", "#7c3aed", "#0891b2", "#65a30d", "#dc2626"];
const DEFAULTS = { n: 10, seconds: 1, seed: 42, first_s: 2, last_s: 2, edge_nth: 2, middle_nth: 10,
  motion_threshold: 10, scene_threshold: 0.3, min_gap_frames: 5, min_gap_s: 10 };
const PARAM_LABEL = { n: "n", seconds: "seconds", seed: "seed", first_s: "first s", last_s: "last s", edge_nth: "edge: every nth",
  middle_nth: "middle: every nth", motion_threshold: "motion threshold", scene_threshold: "scene threshold", min_gap_frames: "min gap (frames)", min_gap_s: "min gap (s)" };
const RULE_TEXT = {
  all: "Every frame of the section.",
  every_nth: "Every n-th frame from the start frame.",
  every_seconds: "One frame each <seconds> of source time.",
  count: "n frames, evenly spread over the section time.",
  random: "n frames, uniform random (seed salted per video and section).",
  random_spread: "n equal time bins, one random frame in each bin: random, but spread out.",
  edges: "Oversample the edges: every edge-nth frame in the first and last seconds, every middle-nth frame between.",
  sharpest_per_bin: "n equal time bins, the sharpest frame in each bin (decoded at extraction).",
  motion_gated: "Keep a frame when the motion to the last kept frame is ≥ threshold (decoded at extraction).",
  scene_change: "Keep a frame when the histogram distance to the last kept frame is ≥ threshold (decoded at extraction).",
  sharp_colour_spread: "n equal time bins; in each bin a frame from the sharpest 25 %, as different as possible in brightness and redness " +
    "from the frames already selected; min gap between frames. No keyframe artefact frame (GOP head, blockiness, time gap), " +
    "no dead frame, not the first or last 2 s (decoded at extraction).",
};

const S = {
  fps: 25, n: 0, cur: 0, times: null, sels: [], counts: {}, labels: [], rules: {}, decoded: [],
  view: [0, 0], edit: null, range: null, rangePlaying: false, snap: null, saveTimer: null, dragging: false, status: "none",
};

// ------------------------------------------------------------------ load

async function load() {
  const d = await api("GET", `/api/videos/${VID}`);
  const v = d.video;
  $("vref").textContent = v.ref_label || v.origin;
  $("vref").className = "pill " + (v.ref_label ? "ok" : "");
  $("spath").textContent = d.path;
  S.labels = d.labels; S.rules = d.rules; S.decoded = d.decoded;
  S.sels = d.selection_file.selections; S.status = d.status; S.extraction = d.selection_file.extraction;
  buildLabelInput(); buildRuleSelect();
  if (!d.meta) {
    $("noproxy").classList.remove("hidden");
    if (d.proxy_job) followProxy(d.proxy_job.id);
    return;
  }
  const m = d.meta;
  S.fps = m.proxy_fps; S.n = m.n_frames; S.view = [0, S.n - 1];
  S.times = m.source_pts || Array.from({ length: S.n }, (_, i) => i / S.fps);
  if (m.index_check === "mismatch") toast(`Proxy has ${m.n_frames} frames, the catalog records ${m.expected_frames}. Selections are blocked.`, true);
  $("ftotal").textContent = S.n - 1;
  for (const id of ["goto", "pfrom", "pto", "sstart", "send", "fidx"]) $(id).max = S.n - 1;
  for (const id of ["vidwrap", "controls"]) $(id).classList.remove("hidden");
  video.src = `/media/${VID}/proxy.mp4`;
  video.addEventListener("loadedmetadata", () => { seekFrame(0); resize(); }, { once: true });
  refreshCounts();
  if (d.extract_job) followExtract(d.extract_job.id);
  render();
}

function buildLabelInput() {
  const slot = $("labelslot");
  if (S.labels.length) {
    slot.innerHTML = `<select id="slabel"><option value="">(none)</option>${S.labels.map(l => `<option>${esc(l)}</option>`).join("")}</select>`;
    if (S.labels.length === 1) $("slabel").value = S.labels[0];
  } else {
    const used = [...new Set(S.sels.map(s => s.label).filter(Boolean))];
    slot.innerHTML = `<input id="slabel" list="labellist" placeholder="optional event label"><datalist id="labellist">${used.map(l => `<option value="${esc(l)}">`).join("")}</datalist>`;
  }
}

function buildRuleSelect() {
  $("rule").innerHTML = Object.keys(S.rules).map(m => `<option value="${m}">${m}</option>`).join("");
  $("rule").value = "every_nth";
  buildRuleParams();
}
function buildRuleParams(values) {
  const m = $("rule").value;
  $("ruleparams").innerHTML = S.rules[m].map(k => `<label>${PARAM_LABEL[k]}<input data-p="${k}" type="number" step="any" min="0"
    value="${values && values[k] !== undefined ? values[k] : DEFAULTS[k]}" style="width:110px"></label>`).join("");
  $("ruledesc").textContent = RULE_TEXT[m];
}
$("rule").onchange = () => buildRuleParams();

function ruleFromForm() {
  const r = { method: $("rule").value };
  document.querySelectorAll("#ruleparams [data-p]").forEach(el => r[el.dataset.p] = Number(el.value));
  return r;
}

async function followProxy(id) {
  $("buildproxy").disabled = true;
  const st = await watchJob(id, s => setProgress($("proxyprog"), s));
  if (st.state === "done") location.reload();
  else { toast(`Proxy job ${st.state}: ${st.error || ""}`, true); $("buildproxy").disabled = false; }
}
$("buildproxy").onclick = async () => {
  try { const job = await api("POST", `/api/videos/${VID}/proxy`); followProxy(job.id); }
  catch (e) { toast(e.message, true); }
};

// ------------------------------------------------------------------ frame clock

function clamp(i) { return Math.max(0, Math.min(S.n - 1, i)); }
function tOf(i) { return S.times ? S.times[clamp(i)] : 0; }

function seekFrame(i) {
  S.cur = clamp(Math.round(i));
  video.currentTime = (S.cur + 0.5) / S.fps;
  follow();
  render();
}

function rangeGuard() {
  if (!S.rangePlaying || !S.range || video.paused) return;
  if (S.cur >= S.range.to) {
    if ($("loop").checked) { video.currentTime = (S.range.from + 0.5) / S.fps; S.cur = S.range.from; }
    else { S.rangePlaying = false; S.snap = S.range.to; video.pause(); }
  }
}

function onFrame(_now, md) {
  if (!video.seeking) {
    S.cur = clamp(Math.round(md.mediaTime * S.fps));
    rangeGuard();
    if (!video.paused) follow();
    render();
  }
  video.requestVideoFrameCallback(onFrame);
}
if ("requestVideoFrameCallback" in HTMLVideoElement.prototype) {
  video.requestVideoFrameCallback(onFrame);
} else {
  const tick = () => { if (!video.paused && !video.seeking) { S.cur = clamp(Math.floor(video.currentTime * S.fps)); rangeGuard(); follow(); render(); } requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
video.addEventListener("play", () => { $("play").textContent = "⏸ Pause"; });
video.addEventListener("pause", () => {
  $("play").textContent = "▶ Play";
  if (S.snap !== null) { S.cur = S.snap; S.snap = null; }
  S.rangePlaying = false;
  seekFrame(S.cur);                     // land on the centre of the frame on screen
});

function togglePlay() { if (video.paused) video.play(); else video.pause(); }
function step(k) { if (!video.paused) video.pause(); seekFrame(S.cur + k); }
function setRate(r) {
  video.playbackRate = r;
  document.querySelectorAll("[data-rate]").forEach(b => b.classList.toggle("on", Number(b.dataset.rate) === r));
}
const RATES = [0.1, 0.25, 0.5, 1, 2, 4];
function rateStep(k) {
  const i = RATES.indexOf(video.playbackRate);
  setRate(RATES[Math.max(0, Math.min(RATES.length - 1, (i < 0 ? 3 : i) + k))]);
}

$("play").onclick = togglePlay;
document.querySelectorAll("[data-step]").forEach(b => b.onclick = () => step(Number(b.dataset.step)));
document.querySelectorAll("[data-rate]").forEach(b => b.onclick = () => setRate(Number(b.dataset.rate)));
$("goto").addEventListener("change", e => { if (e.target.value !== "") step(Number(e.target.value) - S.cur); });

// frame inputs: "⟵ now" buttons and the time hint below each input
document.querySelectorAll("[data-cur]").forEach(b => b.onclick = () => { $(b.dataset.cur).value = S.cur; hints(); render(); });
for (const id of ["pfrom", "pto", "sstart", "send", "fidx"]) $(id).addEventListener("input", () => { hints(); render(); });
function num(id) { const v = $(id).value; return v === "" ? null : clamp(Math.round(Number(v))); }
function hints() {
  for (const id of ["pfrom", "pto", "sstart", "send", "fidx"]) {
    const v = num(id);
    $(id + "_s").textContent = v === null ? "" : `t = ${tOf(v).toFixed(3)} s`;
  }
}

// ------------------------------------------------------------------ play a section

$("playrange").onclick = () => {
  const a = num("pfrom") ?? 0, b = num("pto") ?? S.n - 1;
  if (a > b) return toast("From is after To", true);
  S.range = { from: a, to: b };
  seekFrame(a);
  S.rangePlaying = true;
  video.play();
};
$("clearrange").onclick = () => { S.range = null; S.rangePlaying = false; $("pfrom").value = ""; $("pto").value = ""; hints(); render(); };
$("fromplay").onclick = () => {
  if (num("pfrom") === null || num("pto") === null) return toast("Set From and To of the play section first");
  $("sstart").value = num("pfrom"); $("send").value = num("pto"); hints(); render();
};

// ------------------------------------------------------------------ selections

function nextId(prefix) {
  const all = S.sels.map(x => x.id).filter(id => id[0] === prefix).map(id => Number(id.slice(1)));
  return prefix + String((all.length ? Math.max(...all) : 0) + 1).padStart(3, "0");
}

function addSection() {
  $("secmsg").textContent = "";
  const a = num("sstart"), b = num("send");
  if (a === null || b === null) { $("secmsg").textContent = "Set start and end frame (I / O, or ⟵ now)."; return; }
  if (a > b) { $("secmsg").textContent = "Start is after end."; return; }
  const item = { id: S.edit || nextId("s"), kind: "section", start_frame: a, end_frame: b,
    label: ($("slabel").value || "").trim(), rule: ruleFromForm(), note: $("snote").value.trim() };
  if (S.edit) S.sels[S.sels.findIndex(s => s.id === S.edit)] = { ...S.sels.find(s => s.id === S.edit), ...item };
  else S.sels.push(item);
  endEdit(); $("snote").value = ""; $("sstart").value = ""; $("send").value = ""; hints();
  if (!S.labels.length) { const v = item.label; buildLabelInput(); $("slabel").value = v; }
  changed();
}
function addFrame(at) {
  const f = at ?? num("fidx");
  if (f === null) return toast("Set the frame (P, or ⟵ now)", true);
  if (S.sels.some(s => s.kind === "frame" && s.frame_index === f)) return toast(`Frame ${f} is selected already`);
  S.sels.push({ id: nextId("f"), kind: "frame", frame_index: f, note: at === undefined ? $("fnote").value.trim() : "" });
  if (at === undefined) { $("fnote").value = ""; $("fidx").value = ""; hints(); }
  changed();
}
$("addsection").onclick = addSection;
$("autospread").onclick = () => {
  const n = Math.round(Number($("autospread_n").value));
  if (!(n >= 1)) return toast("n must be 1 or more", true);
  S.sels.push({ id: nextId("s"), kind: "section", start_frame: 0, end_frame: S.n - 1, label: "",
    rule: { method: "sharp_colour_spread", n, min_gap_s: DEFAULTS.min_gap_s },
    note: `Auto-select: ${n} sharp frames over the whole video, spread over time, brightness and colour.` });
  changed();
  toast(`Section added. Click "Extract → review" to see the ${n} frames`);
};
$("addframe").onclick = () => addFrame();

function startEdit(s) {
  S.edit = s.id;
  $("sstart").value = s.start_frame; $("send").value = s.end_frame;
  $("slabel").value = s.label || ""; $("snote").value = s.note || "";
  $("rule").value = s.rule.method; buildRuleParams(s.rule);
  $("secTitle").textContent = `Edit section ${s.id}`;
  $("addsection").textContent = `Update ${s.id}`;
  $("canceledit").classList.remove("hidden");
  hints(); render();
  $("sstart").scrollIntoView({ behavior: "smooth", block: "center" });
}
function endEdit() {
  S.edit = null;
  $("secTitle").textContent = "Add a section"; $("addsection").textContent = "Add section";
  $("canceledit").classList.add("hidden");
}
$("canceledit").onclick = () => { endEdit(); $("sstart").value = ""; $("send").value = ""; $("snote").value = ""; hints(); render(); };

function changed() {
  render();
  $("savestate").textContent = "unsaved"; $("savestate").className = "pill warn";
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(save, 300);
}
async function save() {
  $("savestate").textContent = "saving…";
  try {
    const r = await api("PUT", `/api/videos/${VID}/selections`, { selections: S.sels });
    S.sels = r.selection_file.selections; S.counts = r.counts; S.status = r.status; S.extraction = r.selection_file.extraction;
    $("savestate").textContent = "saved"; $("savestate").className = "pill ok";
    render();
  } catch (e) {
    $("savestate").textContent = "not saved"; $("savestate").className = "pill bad";
    toast(e.message, true);
  }
}
async function refreshCounts() {
  try { S.counts = (await api("GET", `/api/videos/${VID}/plan`)).counts; render(); } catch (e) { /* no proxy yet */ }
}

function colorOf(lbl) {
  const all = [...new Set([...S.labels, ...S.sels.map(s => s.label || "")])];
  return COLORS[Math.max(0, all.indexOf(lbl || "")) % COLORS.length];
}
function ruleText(r) {
  const p = Object.entries(r).filter(([k]) => k !== "method").map(([k, v]) => `${PARAM_LABEL[k]} ${v}`).join(", ");
  return `${r.method}${p ? " · " + p : ""}`;
}

function renderSelections() {
  const list = $("sellist");
  const nS = S.sels.filter(s => s.kind === "section").length, nF = S.sels.length - nS;
  $("selcount").textContent = `(${nS} sections · ${nF} single frames)`;
  const st = { none: ["", "not extracted"], accepted: ["ok", "extraction accepted"], stale: ["warn", "accepted, then changed: extract again"] }[S.status] || ["", S.status];
  $("status").className = "pill " + st[0]; $("status").textContent = st[1];
  if (!S.sels.length) { list.innerHTML = `<p class="hint">No selections. Add a section or a single frame on the left.</p>`; }
  else list.innerHTML = S.sels.map(s => {
    const n = S.counts[s.id];
    const est = n === null ? "frames: at extraction" : n === undefined ? "" : `→ ${n} frame${n === 1 ? "" : "s"}`;
    if (s.kind === "section") {
      const len = s.end_frame - s.start_frame + 1;
      return `<div class="selcard ${S.edit === s.id ? "editing" : ""}" data-id="${s.id}">
        <div class="row between"><span><span class="kind sec" style="border-color:${colorOf(s.label)}">SECTION</span> <b class="mono">${s.id}</b>
          ${s.label ? `<span class="swatch" style="background:${colorOf(s.label)}"></span>${esc(s.label)}` : ""}</span>
          <span class="muted">${est}</span></div>
        <div class="mono small">frames ${s.start_frame}–${s.end_frame} (${len}) · ${tOf(s.start_frame).toFixed(2)}–${tOf(s.end_frame).toFixed(2)} s</div>
        <div class="small">rule: ${esc(ruleText(s.rule))}</div>
        <textarea class="note" rows="2" placeholder="note for this section">${esc(s.note || "")}</textarea>
        <div class="row"><button class="tiny" data-act="go">go</button><button class="tiny" data-act="play">▶ play</button>
          <button class="tiny" data-act="edit">edit</button><button class="tiny danger" data-act="del">delete</button></div></div>`;
    }
    return `<div class="selcard" data-id="${s.id}">
      <div class="row between"><span><span class="kind frm">FRAME</span> <b class="mono">${s.id}</b></span><span class="muted">→ 1 frame</span></div>
      <div class="mono small">frame ${s.frame_index} · ${tOf(s.frame_index).toFixed(3)} s</div>
      <textarea class="note" rows="2" placeholder="note for this frame">${esc(s.note || "")}</textarea>
      <div class="row"><button class="tiny" data-act="go">go</button><button class="tiny danger" data-act="del">delete</button></div></div>`;
  }).join("");
  const known = Object.values(S.counts).filter(v => v !== null && v !== undefined);
  const dec = Object.values(S.counts).some(v => v === null);
  $("total").textContent = S.sels.length ? `≈ ${known.reduce((a, b) => a + b, 0)}${dec ? "+" : ""} frames before filters` : "";
  $("extract").disabled = !S.sels.length;
  const ex = S.extraction;
  $("lastrun").innerHTML = ex ? `Last accepted: ${ex.counts.accepted} frames, ${esc(ex.accepted_utc)} by ${esc(ex.accepted_by)} ·
    <a href="/video/${VID}/review?run=${ex.run}">open review</a>` : "";
}
$("sellist").addEventListener("change", e => {
  if (!e.target.classList.contains("note")) return;
  const s = S.sels.find(x => x.id === e.target.closest(".selcard").dataset.id);
  s.note = e.target.value.trim();
  changed();
});
$("sellist").addEventListener("click", e => {
  const act = e.target.dataset.act; if (!act) return;
  const s = S.sels.find(x => x.id === e.target.closest(".selcard").dataset.id);
  if (act === "go") step((s.start_frame ?? s.frame_index) - S.cur);
  if (act === "play") {
    $("pfrom").value = s.start_frame; $("pto").value = s.end_frame; hints();
    $("playrange").click();
  }
  if (act === "edit") startEdit(s);
  if (act === "del" && confirm(`Delete ${s.id}?`)) { S.sels.splice(S.sels.indexOf(s), 1); if (S.edit === s.id) endEdit(); changed(); }
});

// ------------------------------------------------------------------ extract

async function followExtract(id) {
  $("extract").disabled = true;
  const st = await watchJob(id, s => setProgress($("exprog"), s));
  $("extract").disabled = false;
  if (st.state === "done") location.href = `/video/${VID}/review?run=${st.result.run}`;
  else toast(`Extraction ${st.state}: ${st.error || ""}`, true);
}
$("extract").onclick = async () => {
  clearTimeout(S.saveTimer);
  if ($("savestate").textContent !== "saved" && $("savestate").textContent !== "") await save();
  try {
    const job = await api("POST", `/api/videos/${VID}/extract`, {
      filters: { min_sharpness: Number($("min_sharpness").value), drop_dead: $("drop_dead").checked } });
    followExtract(job.id);
  } catch (e) { toast(e.message, true); }
};

// ------------------------------------------------------------------ timeline

const tl = $("timeline"), ov = $("overview");
function resize() {
  for (const c of [tl, ov]) { const r = c.getBoundingClientRect(); c.width = Math.max(100, Math.round(r.width * devicePixelRatio)); c.height = Math.round(Number(c.getAttribute("height")) * devicePixelRatio); }
  render();
}
window.addEventListener("resize", resize);

function follow() {
  const [a, b] = S.view, span = b - a;
  if (S.cur < a || S.cur > b) { const na = clamp(S.cur - Math.round(span * 0.1)); S.view = [na, Math.min(S.n - 1, na + span)]; }
}
function x2f(c, x, a, b) { return Math.round(a + (x / c.getBoundingClientRect().width) * (b - a)); }

function drawRange(c, a, b, detail) {
  const g = c.getContext("2d"), W = c.width, H = c.height, k = W / Math.max(1, b - a + 1), px = devicePixelRatio;
  const css = getComputedStyle(document.documentElement);
  const fx = f => (f - a) * k;
  g.clearRect(0, 0, W, H);
  if (S.range) {                                      // play section
    g.fillStyle = css.getPropertyValue("--accent"); g.globalAlpha = 0.12;
    g.fillRect(fx(S.range.from), 0, (S.range.to - S.range.from + 1) * k, H); g.globalAlpha = 1;
  }
  for (const s of S.sels) {
    if (s.kind !== "section" || s.end_frame < a || s.start_frame > b) continue;
    g.globalAlpha = S.edit === s.id ? 0.9 : 0.5;
    g.fillStyle = colorOf(s.label);
    g.fillRect(fx(s.start_frame), H * 0.18, Math.max(2, (s.end_frame - s.start_frame + 1) * k), H * 0.5);
  }
  g.globalAlpha = 1;
  g.fillStyle = css.getPropertyValue("--ink");
  for (const s of S.sels) if (s.kind === "frame" && s.frame_index >= a && s.frame_index <= b) g.fillRect(fx(s.frame_index) + k / 2 - px, 0, 2 * px, H);
  const ps = num("sstart"), pe = num("send");             // section in the form
  if (ps !== null || pe !== null) {
    const lo = Math.min(ps ?? pe, pe ?? ps), hi = Math.max(ps ?? pe, pe ?? ps);
    g.strokeStyle = css.getPropertyValue("--warn"); g.lineWidth = 2 * px; g.setLineDash([4 * px, 3 * px]);
    g.strokeRect(fx(lo), px, (hi - lo + 1) * k, H - 2 * px); g.setLineDash([]);
  }
  if (detail && k > 6) {
    g.fillStyle = css.getPropertyValue("--muted");
    for (let f = Math.ceil(a); f <= b; f++) g.fillRect(fx(f), H - 4 * px, 1, 4 * px);
  }
  g.fillStyle = css.getPropertyValue("--tl-head");
  g.fillRect(fx(S.cur) + k / 2 - px, 0, 2 * px, H);
  if (detail) {
    g.font = `${11 * px}px system-ui`; g.fillStyle = css.getPropertyValue("--muted");
    g.fillText(String(a), 3, H - 6 * px);
    const t = String(b); g.fillText(t, W - g.measureText(t).width - 3, H - 6 * px);
  } else {
    g.strokeStyle = css.getPropertyValue("--accent"); g.lineWidth = px;
    g.strokeRect(fx(S.view[0]), 0.5, (S.view[1] - S.view[0] + 1) * k, H - 1);
  }
}

function render() {
  $("fnum").textContent = S.cur;
  $("tsrc").textContent = S.times ? `source t = ${tOf(S.cur).toFixed(3)} s` : "";
  if (S.n) { drawRange(tl, S.view[0], S.view[1], true); drawRange(ov, 0, S.n - 1, false); }
  renderSelections();
}

function scrub(e) { step(x2f(tl, e.offsetX, S.view[0], S.view[1]) - S.cur); }
tl.addEventListener("mousedown", e => { S.dragging = true; scrub(e); });
tl.addEventListener("mousemove", e => { if (S.dragging) scrub(e); });
window.addEventListener("mouseup", () => { S.dragging = false; });
ov.addEventListener("mousedown", e => step(x2f(ov, e.offsetX, 0, S.n - 1) - S.cur));
tl.addEventListener("wheel", e => {
  e.preventDefault();
  const [a, b] = S.view, f = x2f(tl, e.offsetX, a, b);
  const span = Math.max(20, Math.min(S.n - 1, Math.round((b - a) * (e.deltaY > 0 ? 1.25 : 0.8))));
  let na = Math.round(f - (f - a) * span / Math.max(1, b - a));
  na = Math.max(0, Math.min(S.n - 1 - span, na));
  S.view = [na, na + span];
  render();
}, { passive: false });

// ------------------------------------------------------------------ keys

document.addEventListener("keydown", e => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) { if (e.key === "Escape") e.target.blur(); return; }
  if (!S.n) return;
  const k = e.key;
  if (k === " ") { e.preventDefault(); togglePlay(); }
  else if (k === "ArrowLeft") { e.preventDefault(); step(e.shiftKey ? -10 : -1); }
  else if (k === "ArrowRight") { e.preventDefault(); step(e.shiftKey ? 10 : 1); }
  else if (k === "Home") step(-S.cur);
  else if (k === "End") step(S.n - 1 - S.cur);
  else if (k === "[") rateStep(-1);
  else if (k === "]") rateStep(1);
  else if (k === "i" || k === "I") { $("sstart").value = S.cur; hints(); render(); }
  else if (k === "o" || k === "O") { $("send").value = S.cur; hints(); render(); }
  else if (k === "p" || k === "P") addFrame(S.cur);
});

load().catch(e => toast(e.message, true));
