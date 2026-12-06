"use strict";
/* ------------------------------------------------------------------ recap after playing */
const KIND = { dll: "SKSE plugin", plugin: "plugin", file: "file", overlay: "overlay", game: "base game" };
function showRecap(r) {
  const c = r.crash,
    e = r.session;
  const t = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "");
  let html = `<div class="recap-title${c ? " crash" : ""}">${c ? "The game crashed" : "Welcome back"}</div>
    <div class="recap-sub">Played ${t(r.since)} – ${t(r.ended)}${r.backups ? ` · ${plural(r.backups, "save")} backed up while you played` : ""}</div>`;
  if (c) {
    html += `<h2>What went wrong</h2><div class="crash-sum">${esc(c.summary)}</div>`;
    if (c.suspects && c.suspects.length)
      html += `<ul class="suspects">${c.suspects
        .map(
          (s) => `<li><span class="kind">${esc(KIND[s.kind] || s.kind)}</span>
      <span>${esc(s.mod || s.name)}${s.mod ? ` <span class="why">(${esc(s.name)})</span>` : ""}<br><span class="why">${esc(s.why)}</span></span></li>`,
        )
        .join("")}</ul>`;
    html += `<p class="muted small">A first look from the crash log, not a verdict. One crash on its own is often a fluke; the same name twice is a pattern.</p>`;
  }
  if (e) {
    html += `<h2>This session</h2><div class="kv">${(e.summary || []).map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v).replace(/-&gt;/g, "→")}</div>`).join("")}</div>`;
    html += snapsHtml(e.shots, "Pictures");
  } else if (!c) {
    html += `<p class="muted" style="text-align:center">No new saves this time.</p>`;
  }
  html += `<div class="recap-actions"><button class="ghost primary" id="recap-ok">Continue</button>
    ${e ? `<button class="ghost" id="recap-chron">Read it in the Chronicle</button>` : ""}
    ${c ? `<button class="ghost" id="recap-log">Open the crash log</button><button class="ghost" id="recap-online">Second opinion online</button>` : ""}</div>
    ${c ? `<p class="muted small" style="text-align:center">Opening the crash log also copies it, ready to paste into the online analyser.</p>` : ""}`;
  $("#recap-box").innerHTML = html;
  $("#recap").dataset.id = r.id;
  if (e) bindSnaps($("#recap-box"), e.shots);
  $("#recap-ok").onclick = closeRecap;
  if ($("#recap-chron"))
    $("#recap-chron").onclick = () => {
      closeRecap();
      chronSel = 0;
      renderChronicle(S.chronicle, true);
      go("chronicle");
    };
  openOnClick("#recap-log", "crashlog");
  openOnClick("#recap-online", "analyzer");
  $$("#recap-box .ghost").forEach((b) => b.addEventListener("mouseenter", focusSound));
  if ($("#recap").classList.contains("hidden")) {
    sfx(c ? "cancel" : "skills_enter", 0.5);
    $("#recap").classList.remove("hidden");
  }
}
function closeRecap() {
  localStorage.setItem("recapSeen", $("#recap").dataset.id || "");
  api("/api/recap-seen", {});
  sfx("ok", 0.4);
  $("#recap").classList.add("hidden");
}
