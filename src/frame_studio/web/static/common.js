"use strict";
// Shared helpers: JSON API, job events (SSE), toast, escaping.

async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const res = await fetch(url, opt);
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok) {
    const msg = data && data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText;
    throw new Error(msg);
  }
  return data;
}

function toast(msg, bad) {
  const box = document.getElementById("toast");
  const t = document.createElement("div");
  t.className = "t" + (bad ? " bad" : "");
  t.textContent = msg;
  box.appendChild(t);
  setTimeout(() => t.remove(), bad ? 9000 : 3500);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Follow a job. onStatus(status) for each status event; onLog(text) for log text. Resolves with the final status.
function watchJob(id, onStatus, onLog) {
  return new Promise(resolve => {
    const es = new EventSource(`/api/jobs/${id}/events`);
    es.addEventListener("log", e => onLog && onLog(e.data));
    es.addEventListener("status", e => {
      const st = JSON.parse(e.data);
      onStatus && onStatus(st);
      if (!["queued", "running"].includes(st.state)) { es.close(); resolve(st); }
    });
    es.onerror = () => { es.close(); api("GET", `/api/jobs/${id}`).then(st => { onStatus && onStatus(st); resolve(st); }); };
  });
}

function setProgress(el, st) {
  const p = st.progress || {};
  const pct = st.state === "done" ? 100 : p.total ? Math.min(100, 100 * p.done / p.total) : 5;
  el.classList.remove("hidden");
  el.firstElementChild.style.width = pct.toFixed(1) + "%";
  el.title = `${st.state} ${p.done ?? ""}/${p.total ?? "?"} ${p.text ?? ""}`;
}

function shortName(name, n = 38) { return name.length > n ? name.slice(0, n - 1) + "…" : name; }
