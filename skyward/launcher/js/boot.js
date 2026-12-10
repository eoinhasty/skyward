"use strict";
/* A file the server turned away (busy starting up) leaves the page half-built, stuck on the intro or unstyled:
   load it again, a few times at most. */
{
  const parts = [
    "fitToWindow",
    "renderNoSave",
    "hash",
    "holdIndex",
    "renderChronicle",
    "renderVault",
    "fmtSetting",
    "showRecap",
    "mapXY",
  ];
  const whole =
    parts.every((f) => typeof globalThis[f] === "function") &&
    [...document.querySelectorAll('link[rel="stylesheet"]')].every((l) => l.sheet);
  const tries = +(sessionStorage.getItem("reloads") || 0);
  if (!whole && tries < 5) {
    sessionStorage.setItem("reloads", tries + 1);
    setTimeout(() => location.reload(), 500 * (tries + 1));
    throw new Error("page incomplete; reloading");
  }
  sessionStorage.removeItem("reloads");
}
/* ------------------------------------------------------------------ loop */
async function poll() {
  const r = await api("/api/state");
  if (r.ok === false) {
    $("#status-text").textContent = r.failed ? "The launcher service stopped." : r.error;
    return;
  }
  S = r;
  renderNoSave(!!S.nosave);
  renderAppUpdate(S.app_update);
  renderCharacter(S.character);
  renderPreflight(S.preflight, S.busy);
  renderModUpdates();
  renderNotices();
  // the app's close button (titlebar.js) says what it does: /api/hide hides while the game is watched, else quits
  const x = $("#tb-close");
  if (x) x.dataset.tip = x.ariaLabel = S.watching ? "Hide to the tray" : "Close"; // the page's tooltip (core.js)
  renderProgress(S.progress, S.character);
  renderHomeSession(S.progress);
  renderJournal(S.journal);
  renderHomeRoad(S.journal);
  renderChronicle(S.chronicle);
  $("#open-diary").hidden = !S.has_diary; // the written log appears after the first session
  renderVault(S.backups);
  renderModlist(S.modlist);
  const warming = !!(S.prewarm && S.prewarm.state === "running");
  $("#status").classList.toggle("busy", S.busy || warming);
  $("#status-text").textContent = S.errors.length
    ? `${S.errors.length} part(s) failed to load - ${S.errors[0].step}`
    : S.busy
      ? S.stage.charAt(0).toUpperCase() + S.stage.slice(1) + "..."
      : S.watching
        ? "Watching your game" + (CFG.backup ? " · saves backed up as you play" : "")
        : `Ready · ${S.game_running ? "Skyrim is running" : warming ? "you can play, files still warming" : "all loaded"}`;
  renderAtlas(S.atlas);
  renderWarm(S.prewarm);
  if (S.recap && String(S.recap.id) !== localStorage.getItem("recapSeen")) showRecap(S.recap);
}
// Game files being read into Windows' cache (launcher start), so the first launch after a restart is quicker.
const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
function renderWarm(w) {
  const box = $("#warm");
  box.hidden = !w || w.state === "idle" || (w.state === "done" && Date.now() / 1000 - w.finished > 60);
  $("#status").title =
    w && w.state === "done"
      ? `Game files warmed at ${clock(w.finished)} · ${(w.total / 1e9).toFixed(1)} GB in ${Math.round(w.seconds)} s`
      : "";
  if (box.hidden) return;
  const gb = (n) => (n / 1e9).toFixed(1);
  const pct = w.total ? Math.min(100, Math.round((100 * w.done) / w.total)) : 0;
  $("#warm-fill").style.width = (w.state === "done" ? 100 : pct) + "%";
  box.classList.toggle("done", w.state !== "running");
  $("#warm-text").textContent =
    w.state === "running"
      ? `Warming game files · ${pct}% (${gb(w.done)} of ${gb(w.total)} GB)`
      : w.state === "done"
        ? `Game files warmed at ${clock(w.finished)} · ${gb(w.total)} GB in ${Math.round(w.seconds)} s`
        : "Warming game files failed (the game still starts normally)";
}
// Asleep while the window is minimised or hidden (Skyrim in front, say): the animations hold still (base.css),
// the backdrop stays put and the page asks for news less often, catching up as soon as it is shown again.
// The heartbeat keeps its pace, or the server would take the window for closed.
let pollTimer = 0,
  polling = false;
async function loop() {
  if (polling) return;
  polling = true;
  clearTimeout(pollTimer);
  try {
    await poll();
  } finally {
    polling = false;
  }
  const busy = S && (S.busy || (S.prewarm && S.prewarm.state === "running"));
  pollTimer = setTimeout(loop, document.hidden ? 15000 : busy ? 700 : 4000);
}
loop();
document.addEventListener("visibilitychange", () => {
  document.body.classList.toggle("asleep", document.hidden);
  if (!document.hidden) loop();
});
setInterval(() => api("/api/ping", {}).catch(() => {}), 2000);
nextBackground();
setInterval(() => {
  if (CFG.backdrop === "changing" && !document.hidden) nextBackground();
}, 40000);
markFocus();
if (location.hash.length > 1) {
  const [p, tab] = location.hash.slice(1).split("/");
  if (tab && /^s\d+$/.test(tab))
    chronSel = +tab.slice(1); // #chronicle/s2: open that entry (newest = s0)
  else if (tab) $(`#progress-tabs button[data-tab="${tab}"]`)?.click();
  go(p, true);
}
