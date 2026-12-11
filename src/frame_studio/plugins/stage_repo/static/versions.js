"use strict";
const $ = id => document.getElementById(id);
let logJob = null;

async function loadVersions() {
  const { versions } = await api("GET", "/api/versions");
  $("versions").innerHTML = versions.map(v => {
    const w = v.written;
    const steps = ["prepare", "repro", "publish"].map(s => v.done[s]
      ? `<span class="pill ok" title="${v.done[s]}">✓ ${s}</span>`
      : (s === v.next ? `<button class="primary" data-key="${esc(v.key)}" data-step="${s}">${s}</button>` : `<span class="pill">${s}</span>`)).join(" → ");
    const crit = v.criterion_written ? `<span class="pill ok">criterion written</span>`
      : `<span class="pill warn">write the acceptance criterion in the note before prepare</span>`;
    return `<div class="version"><div class="row between"><b>${esc(w.urn)}</b><span class="muted">${v.created_utc}</span></div>
      <div class="hint">${w.frames} frames · stage <code>${esc(w.stage)}</code> · dir <code>${esc(w.dir)}</code> · stage repo branch now <code>${esc(v.branch)}</code></div>
      <div class="hint">note <code>${esc(v.note)}</code> ${crit}</div>
      <div class="steps">${steps}</div></div>`;
  }).join("") || `<p class="hint">No dataset version from frame-studio. Use the Dataset version page.</p>`;
}
$("versions").addEventListener("click", async e => {
  const b = e.target.closest("button[data-step]"); if (!b) return;
  const msg = { prepare: "Create branch data/<name>-<version> in the stage repo and commit the configs, selection files and note?",
    repro: "Run dvc repro (extract, quality, emit)? This decodes every file of the campaigns.",
    publish: "Commit the outputs with trailers, tag, dvc push, git push (branch and tag) and run publish-check?" }[b.dataset.step];
  if (!confirm(msg)) return;
  try { const job = await api("POST", `/api/versions/${b.dataset.key}/${b.dataset.step}`); showLog(job.id); }
  catch (err) { toast(err.message, true); }
});

async function loadCampaigns() {
  const { campaigns } = await api("GET", "/api/campaigns");
  $("campaigns").innerHTML = campaigns.map(c => c.raw_present
    ? `<span class="pill ok">${esc(c.campaign)}: raw local</span>`
    : `<button class="ghost" data-pull="${esc(c.campaign)}">${esc(c.campaign)}: dvc pull</button>`).join(" ");
}
$("campaigns").addEventListener("click", async e => {
  const c = e.target.dataset.pull; if (!c) return;
  if (!confirm(`dvc pull campaigns/${c}/raw.dvc? Check the free disk space first.`)) return;
  try { const job = await api("POST", `/api/campaigns/${c}/pull`); showLog(job.id); } catch (err) { toast(err.message, true); }
});

async function loadJobs() {
  const { jobs } = await api("GET", "/api/jobs");
  $("jobs").querySelector("tbody").innerHTML = jobs.map(j => {
    const p = j.progress || {};
    const cls = { done: "ok", failed: "bad", cancelled: "warn" }[j.state] || "";
    return `<tr><td class="mono">${j.id}</td><td>${j.kind}</td><td><span class="pill ${cls}" title="${esc(j.error || "")}">${j.state}</span></td>
      <td>${p.total ? `${p.done}/${p.total}` : ""} ${esc(p.text || "")}</td><td class="mono">${esc(JSON.stringify(j.inputs).slice(0, 80))}</td>
      <td><button class="tiny" data-log="${j.id}">log</button>${["queued", "running"].includes(j.state) ? ` <button class="tiny danger" data-cancel="${j.id}">cancel</button>` : ""}</td></tr>`;
  }).join("") || `<tr><td colspan="6" class="hint">No jobs.</td></tr>`;
}
$("jobs").addEventListener("click", async e => {
  if (e.target.dataset.log) showLog(e.target.dataset.log);
  if (e.target.dataset.cancel && confirm("Cancel the job?")) { await api("POST", `/api/jobs/${e.target.dataset.cancel}/cancel`); loadJobs(); }
});

async function showLog(id) {
  logJob = id;
  $("logtitle").classList.remove("hidden"); $("log").classList.remove("hidden");
  $("logtitle").textContent = `Log ${id}`; $("log").textContent = "";
  const st = await watchJob(id, () => loadJobs(), text => { if (logJob === id) { $("log").textContent += text; $("log").scrollTop = 1e9; } });
  if (st.state === "failed") toast(`Job failed: ${st.error}`, true);
  loadVersions(); loadCampaigns(); loadJobs();
}

Promise.all([loadVersions(), loadCampaigns(), loadJobs()]).catch(e => toast(e.message, true));
setInterval(loadJobs, 5000);
