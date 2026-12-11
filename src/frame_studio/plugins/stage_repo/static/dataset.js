"use strict";
const $ = id => document.getElementById(id);
const pre = new URLSearchParams(location.search).get("vid");
let videos = [];

async function loadVideos() {
  videos = (await api("GET", "/api/videos")).videos.filter(v => v.sections || v.frames || v.status !== "none");
  $("vids").querySelector("tbody").innerHTML = videos.map(v => {
    const ok = v.status === "accepted" && v.ref;
    const why = !v.ref ? "not in a campaign" : v.status === "stale" ? "selections changed: extract and accept again" : v.status === "none" ? "not accepted" : v.status;
    return `<tr class="${ok && v.vid === pre ? "sel" : ""}"><td><input type="checkbox" data-vid="${v.vid}" ${ok ? "" : "disabled"} ${ok && (v.vid === pre || !pre) ? "checked" : ""}></td>
      <td><a href="/video/${v.vid}">${esc(shortName(v.name, 60))}</a></td>
      <td>${v.ref ? `${esc(v.ref.campaign)} · ${esc(v.ref.session_id)} · ${v.ref.file_index}` : ""}</td>
      <td class="num">${v.sections}</td><td class="num">${v.frames}</td>
      <td>${ok ? `<span class="pill ok">accepted ${esc(v.accepted_utc)}</span> <a href="/video/${v.vid}/review">review</a>` : `<span class="pill warn">${why}</span>`}</td>
      <td class="num">${ok ? v.accepted : ""}</td></tr>`;
  }).join("") || `<tr><td colspan="7" class="hint">No video has selections. Open a video, add sections or frames, extract, review, accept.</td></tr>`;
  sum();
}
function chosen() { return [...document.querySelectorAll("#vids input[data-vid]:checked")].map(e => e.dataset.vid); }
function sum() {
  const ids = chosen();
  const n = videos.filter(v => ids.includes(v.vid)).reduce((a, v) => a + (v.accepted || 0), 0);
  $("sum").textContent = ids.length ? `${ids.length} video(s) · ${n} accepted frames` : "No video selected.";
}
$("vids").addEventListener("change", sum);

async function checkReg() {
  const name = $("dname").value.trim(), v = $("dversion").value.trim();
  if (!name || !v) { $("regstate").textContent = "ID not checked"; $("allocate").classList.add("hidden"); return false; }
  try {
    const r = await api("GET", `/api/register/${encodeURIComponent(name)}/${encodeURIComponent(v)}`);
    $("regstate").textContent = r.registered ? `registered: ${r.urn}` : `not in the register: ${r.urn}`;
    $("regstate").className = "pill " + (r.registered ? "ok" : "warn");
    $("allocate").classList.toggle("hidden", r.registered);
    return r.registered;
  } catch (e) { $("regstate").textContent = e.message; return false; }
}
$("dname").addEventListener("change", checkReg);
$("dversion").addEventListener("change", checkReg);
$("allocate").onclick = async () => {
  const name = $("dname").value.trim(), version = $("dversion").value.trim();
  if (!confirm(`Allocate dataset ${name} ${version} in the ai-evidence register?\n\nThis appends the ID (append-only), syncs the register caches, commits on branch register/…, and pushes the branch. You merge the PR.`)) return;
  try {
    const job = await api("POST", "/api/allocate", { name, version });
    toast("Allocation job started. See Dataset versions & jobs for the log.");
    const st = await watchJob(job.id);
    toast(st.state === "done" ? "ID allocated and register branch pushed" : `Allocation ${st.state}: ${st.error || ""}`, st.state !== "done");
    checkReg();
  } catch (e) { toast(e.message, true); }
};

$("write").onclick = async () => {
  $("werr").textContent = "";
  const ids = ["intended_use", "representativeness_note", "split_rationale", "test_sealed_by", "notes",
    "fraction_train", "fraction_val", "fraction_test", "hamming_threshold", "far_pairs", "dedup_seed"];
  const form = { name: $("dname").value.trim(), version: $("dversion").value.trim() };
  ids.forEach(id => form[id] = $(id).value);
  try {
    const v = await api("POST", "/api/versions", { videos: chosen(), form });
    toast(`Written: ${v.written.dir}. Decision note: ${v.note}`);
    location.href = "/versions";
  } catch (e) { $("werr").textContent = e.message; }
};

loadVideos().catch(e => toast(e.message, true));
