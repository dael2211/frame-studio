"use strict";
const $ = id => document.getElementById(id);
const R = $("review").dataset;
const S = { run: null, sels: {}, excluded: {}, order: [], open: null, current: true };

async function load() {
  if (!R.run) {
    const ex = (await api("GET", `/api/videos/${R.vid}`)).selection_file.extraction;
    if (!ex) { $("groups").innerHTML = `<p class="hint">No run. Press Extract on the video page.</p>`; return; }
    R.run = ex.run;
  }
  const d = await api("GET", `/api/videos/${R.vid}/runs/${R.run}`);
  S.run = d.run; S.current = d.current;
  d.selection_file.selections.forEach(s => S.sels[s.id] = s);
  const prev = d.accepted_here ? Object.fromEntries((d.selection_file.extraction.excluded || []).map(e => [e.frame_index, e.reason])) : null;
  for (const f of S.run.frames) {
    if (prev) { if (f.frame_index in prev) S.excluded[f.frame_index] = prev[f.frame_index]; }
    else if (f.rejected) S.excluded[f.frame_index] = `filter: ${f.rejected}`;
  }
  const c = S.run.counts, fl = S.run.filters;
  $("runinfo").textContent = `Run ${S.run.run_sha256.slice(0, 12)} · ${S.run.created_utc} · ${c.candidates} frames · filters: min sharpness ${fl.min_sharpness}, drop dead ${fl.drop_dead} · rejected: ${c.rejected_blur} blur, ${c.rejected_dead} dead`;
  if (!S.current) { $("state").innerHTML = `<span class="error">The selections changed after this run. Extract again before you accept.</span>`; $("accept").disabled = true; }
  else if (d.accepted_here) $("state").innerHTML = `<span class="pill ok">accepted ${esc(d.selection_file.extraction.accepted_utc)} by ${esc(d.selection_file.extraction.accepted_by)}</span> You can change the review and accept again.`;
  render();
}

function render() {
  const show = $("show").value, size = $("size").value;
  const groups = new Map();
  for (const f of S.run.frames) {
    const sid = f.selections[0];
    if (!groups.has(sid)) groups.set(sid, []);
    groups.get(sid).push(f);
  }
  S.order = [];
  const ids = [...groups.keys()].sort((a, b) => ((S.sels[a]?.start_frame ?? S.sels[a]?.frame_index ?? 0) - (S.sels[b]?.start_frame ?? S.sels[b]?.frame_index ?? 0)));
  $("groups").innerHTML = ids.map(sid => {
    const s = S.sels[sid] || { id: sid, kind: "?" };
    const frames = groups.get(sid).filter(f => show === "all" || (show === "in") === !(f.frame_index in S.excluded));
    frames.forEach(f => S.order.push(f.frame_index));
    const head = s.kind === "section"
      ? `<span class="kind sec">SECTION</span> <b class="mono">${s.id}</b> frames ${s.start_frame}–${s.end_frame}${s.label ? " · " + esc(s.label) : ""} · rule <code>${esc(s.rule.method)}</code> ${esc(JSON.stringify(Object.fromEntries(Object.entries(s.rule).filter(([k]) => k !== "method"))))}`
      : `<span class="kind frm">FRAME</span> <b class="mono">${s.id}</b> frame ${s.frame_index}`;
    const n = groups.get(sid).length, nin = groups.get(sid).filter(f => !(f.frame_index in S.excluded)).length;
    return `<section class="panel"><div class="row between"><div>${head}</div><span class="muted">${nin} of ${n} included</span></div>
      ${s.note ? `<p class="hint">Note: ${esc(s.note)}</p>` : ""}
      <div class="thumbs" style="grid-template-columns:repeat(auto-fill,minmax(${size}px,1fr))">${frames.map(f => {
        const out = f.frame_index in S.excluded;
        const also = f.selections.length > 1 ? ` · also ${f.selections.slice(1).join(", ")}` : "";
        return `<div class="thumb ${out ? "rej" : ""}" data-f="${f.frame_index}">
          <img loading="lazy" src="/runs/${R.vid}/${S.run.run_sha256}/thumbs/${f.file}" alt="frame ${f.frame_index}">
          <div class="cap"><label class="check"><input type="checkbox" data-inc="${f.frame_index}" ${out ? "" : "checked"}> <b>frame ${f.frame_index}</b></label>
          t ${f.t_s} s · sharp ${f.sharpness}${also}${out ? `<br><span class="error">${esc(S.excluded[f.frame_index])}</span>` : ""}</div></div>`;
      }).join("") || `<p class="hint">No frames in this view.</p>`}</div></section>`;
  }).join("");
  const total = S.run.frames.length, nout = Object.keys(S.excluded).length;
  $("accept").textContent = `Accept extraction (${total - nout} frames)`;
}

$("groups").addEventListener("change", e => {
  const f = e.target.dataset.inc; if (f === undefined) return;
  if (e.target.checked) delete S.excluded[f];
  else S.excluded[f] = prompt(`Reason to exclude frame ${f}`, "") || "excluded in review";
  render();
});
$("groups").addEventListener("click", e => {
  if (e.target.closest("label")) return;
  const t = e.target.closest(".thumb"); if (t) openBox(Number(t.dataset.f));
});
$("show").onchange = render;
$("size").oninput = render;

// ------------------------------------------------------------------ lightbox

function frameOf(i) { return S.run.frames.find(f => f.frame_index === i); }
function openBox(i) {
  S.open = i;
  const f = frameOf(i), out = i in S.excluded;
  $("lightbox").classList.remove("hidden");
  $("lbimg").src = `/runs/${R.vid}/${S.run.run_sha256}/full/${f.file}`;
  $("lbtitle").textContent = `frame ${i} · t ${f.t_s} s · ${f.selections.join(", ")} · sharpness ${f.sharpness}${f.rejected ? " · filter: " + f.rejected : ""}`;
  $("lbtoggle").textContent = out ? "Include (X)" : "Exclude (X)";
  $("lbtoggle").className = out ? "primary" : "danger";
  $("lbreason").value = out ? S.excluded[i] : "";
}
function closeBox() { S.open = null; $("lightbox").classList.add("hidden"); render(); }
function move(k) {
  const pos = S.order.indexOf(S.open);
  if (pos < 0) return;
  openBox(S.order[Math.max(0, Math.min(S.order.length - 1, pos + k))]);
}
function toggle() {
  const i = S.open;
  if (i in S.excluded) delete S.excluded[i];
  else S.excluded[i] = $("lbreason").value.trim() || "excluded in review";
  openBox(i);
}
$("lbtoggle").onclick = toggle;
$("lbprev").onclick = () => move(-1);
$("lbnext").onclick = () => move(1);
$("lbclose").onclick = closeBox;
$("lbreason").addEventListener("change", () => { if (S.open in S.excluded) S.excluded[S.open] = $("lbreason").value.trim() || "excluded in review"; });
document.addEventListener("keydown", e => {
  if (S.open === null) return;
  if (e.target.tagName === "INPUT") {
    if (e.key === "Enter") { e.target.blur(); if (!(S.open in S.excluded)) toggle(); }
    else if (e.key === "Escape") { e.target.blur(); closeBox(); }
    return;
  }
  if (e.key === "Escape") closeBox();
  else if (e.key === "ArrowLeft") move(-1);
  else if (e.key === "ArrowRight") move(1);
  else if (e.key === "x" || e.key === "X") toggle();
});

// ------------------------------------------------------------------ accept

$("accept").onclick = async () => {
  const n = S.run.frames.length - Object.keys(S.excluded).length;
  if (!confirm(`Accept ${n} frames for this video?\n\nThe accepted frame list, the excluded frames with the reason, your name and the time go into the selection file. A dataset version takes them into the evidence chain.`)) return;
  try {
    const r = await api("POST", `/api/videos/${R.vid}/accept`, { run: S.run.run_sha256, excluded: S.excluded });
    $("state").innerHTML = `<span class="pill ok">accepted</span> Written to <code>${esc(r.path)}</code>.
      <a href="/dataset?vid=${R.vid}">Build a dataset version →</a> · <a href="/video/${R.vid}">back to the video</a>`;
    toast("Extraction accepted");
  } catch (e) { toast(e.message, true); }
};

load().catch(e => toast(e.message, true));
