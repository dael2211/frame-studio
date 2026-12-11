"use strict";
const STATUS = { none: ["", "none"], accepted: ["ok", "accepted"], stale: ["warn", "stale: selections changed"], error: ["bad", "file error"] };
async function loadVideos() {
  const tb = document.querySelector("#videos tbody");
  try {
    const { videos } = await api("GET", "/api/videos");
    if (!videos.length) { tb.innerHTML = `<tr><td colspan="9" class="hint">No videos. Add a folder to <code>folders</code> in frame-studio.yaml.</td></tr>`; return; }
    tb.innerHTML = videos.map(v => {
      const ref = v.ref_label ? esc(v.ref_label) : `<span class="muted">none</span>`;
      const px = v.proxy ? `<span class="pill ${v.proxy.index_check === "mismatch" ? "bad" : "ok"}">${v.proxy.index_check}</span>` : `<span class="pill">none</span>`;
      const [cls, txt] = STATUS[v.status] || ["", v.status];
      const ex = `<span class="pill ${cls}" title="${esc(v.error || v.accepted_utc || "")}">${txt}${v.status === "accepted" ? ` · ${v.accepted} frames` : ""}</span>`;
      return `<tr><td title="${esc(v.path)}">${esc(shortName(v.name, 60))}</td><td>${v.origin}</td><td>${ref}</td>
        <td class="num">${v.expected_frames ?? (v.proxy ? v.proxy.n_frames : "")}</td><td class="num">${v.sections}</td><td class="num">${v.frames}</td>
        <td>${ex}</td><td>${px}</td><td><a href="/video/${v.vid}">open</a></td></tr>`;
    }).join("");
  } catch (e) { tb.innerHTML = `<tr><td colspan="9" class="error">${esc(e.message)}</td></tr>`; }
}
document.getElementById("rescan").onclick = loadVideos;
loadVideos();
