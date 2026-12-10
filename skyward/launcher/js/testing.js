"use strict";
/* Test hooks: a URL hash such as #selftest makes the page drive itself and write a report into
   body[data-...] for tests/selftest.py and headless checks. The server sends this file only to a test run
   (--dry-launch); the real launcher gets an empty script. */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, ms = 20000) {
  for (let t = 0; t < ms; t += 100) {
    const v = fn();
    if (v) return v;
    await sleep(100);
  }
  return null;
}
const report = (key, value) => {
  document.body.dataset[key] = JSON.stringify(value);
};
const overflowing = () => [...$$(".page")].filter((p) => p.scrollWidth > p.clientWidth + 2).map((p) => p.id);
async function checkReport() {
  // fonts, sounds, script errors, what rendered and pages wider than the window
  await document.fonts.ready;
  const fonts = {};
  for (const f of [
    "300 20px 'Skyrim Futura'",
    "500 20px 'Skyrim Futura'",
    "700 20px 'Skyrim Futura'",
    "20px 'Skyrim Books'",
    "20px 'Skyrim Handwritten'",
    "600 20px Cinzel",
  ]) {
    await document.fonts.load(f);
    fonts[f] = document.fonts.check(f);
  }
  const audio = {};
  for (const [n, a] of Object.entries(SFX))
    audio[n] = a.error ? "error " + a.error.code : a.readyState >= 2 ? "ok" : "state " + a.readyState;
  return {
    errors: ERRORS,
    fonts,
    audio,
    theme: {
      paused: theme.paused,
      volume: +theme.volume.toFixed(2),
      error: theme.error ? theme.error.code : null,
      ready: theme.readyState,
    },
    intro: { done: introDone, present: !!$("#intro") },
    smoke: !!document.getElementById("smoke").getContext("webgl"),
    page,
    rendered: {
      skills: $$(".star-sign").length,
      grow: $$(".st.grow").length,
      newStars: $$(".st.new").length,
      checks: $$("#checks li").length,
      holds: $$("#hold-list li").length,
      sessions: $$("#session-list li").length,
      vault: $$("#vault-table tr").length - 1,
    },
    overflowX: overflowing(),
    state: S ? { busy: S.busy, errors: S.errors } : null,
  };
}
async function tipReport() {
  // hover a perk tree: the launcher tooltip shows and no native title is left
  const t = await waitFor(() => $(".star-sign.tree:not(.big)"));
  if (!t) return null;
  const r = t.getBoundingClientRect(),
    z = parseFloat(document.documentElement.style.zoom) || 1;
  const o = { bubbles: true, clientX: r.left + 30, clientY: r.top + 30 };
  t.dispatchEvent(new MouseEvent("mouseover", o));
  await sleep(600);
  t.dispatchEvent(new MouseEvent("mousemove", o));
  const out = {
    shown: TIP.classList.contains("on"),
    text: TIP.textContent,
    titlesLeft: $$("body [title]").length,
    svgTitlesLeft: $$("body svg title").length,
    tipEl: tipEl && String(tipEl.className.baseVal ?? tipEl.className),
    mouse: [o.clientX, o.clientY],
    tipAt: [TIP.getBoundingClientRect().left, TIP.getBoundingClientRect().top],
    z,
  };
  t.dispatchEvent(new MouseEvent("mouseout", o));
  return out;
}
async function settingsReport() {
  // drive the controls the way a player would, then read back what the server stored
  const row = (k) => $(`.set-row[data-k="${k}"]`);
  if (!(await waitFor(() => row("music_volume")))) return null;
  row("music_volume").dispatchEvent(new Event("mouseenter"));
  for (let i = 0; i < 3; i++) document.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
  $('.arw[data-d="1"]', row("backdrop")).click();
  $(".val", row("smoke")).click();
  $('.arw[data-d="-1"]', row("keep_days")).click();
  await sleep(900);
  const stored = (await api("/api/settings")).settings;
  const shown = Object.fromEntries($$(".set-row").map((r) => [r.dataset.k, $(".val", r).textContent]));
  return {
    stored,
    shown,
    noSmoke: document.body.classList.contains("no-smoke"),
    theme: +themeTarget.toFixed(2),
    hint: $("#setting-hint").textContent,
  };
}
async function restoreReport() {
  // Restore on the first vault save (a test run changes no files)
  const b = await waitFor(() => $("#vault-table button"));
  if (!b) return null;
  b.click();
  const title = $("#overlay-title").textContent;
  $("#overlay-actions button.primary").click();
  await sleep(1500);
  return {
    title,
    page,
    overlay: $("#overlay").className,
    buttons: $$("#vault-table button").length,
    mods: $("#home-mods").textContent,
    updates: S.preflight.results.find((r) => r[1] === "updates") || null,
    mo2: !!$("#open-mo2"),
  };
}
function updatesReport() {
  // the mod updates row with made-up updates and a finished job (nothing is pressed, nothing asks Nexus)
  const real = S;
  const mod = (name, v, nv, flags) => ({ name, version: v, new_version: nv, fileid: 1, flags });
  const line = (name, v, nv) => `${name.padEnd(44)} ${v} -> ${nv}  (new file v${nv})`;
  S = {
    ...S,
    mod_updates: [
      mod("Test Mod", "1.0", "1.1", []),
      mod("Other Mod", "2.0", "2.1", []),
      mod("Big Mod", "1.0", "2.0", ["major"]),
    ],
    mod_update_job: { running: false, step: "Done.", mods: [{ name: "Test Mod", status: "done", note: "1.0 -> 1.1" }] },
  };
  const det = [
    line("Test Mod", "1.0", "1.1"),
    line("Other Mod", "2.0", "2.1"),
    line("Big Mod", "1.0", "2.0"),
    line("Gone Mod", "1", "2"),
  ];
  const rows = S.preflight.results.filter((r) => r[1] !== "updates");
  renderPreflight(
    { ...S.preflight, results: [...rows, ["INFO", "updates", "4 mods have a newer version on Nexus", det]] },
    false,
  );
  const out = {
    one: $$("#checks .upd-one").length,
    all: $$("#checks .upd-all").length,
    flags: $$("#checks .upd-flag").length,
    done: $$("#checks .upd-mod.done").length,
  };
  S = real;
  renderPreflight(S.preflight, S.busy);
  return out;
}
const TEST_PAGES = ["continue", "preparations", "progress", "journal", "atlas", "chronicle", "vault", "settings"];
const hook = (name) => location.hash.includes(name);
if (hook("selftest"))
  setTimeout(async () => {
    // everything in one load: each page, then the flows
    const out = { check: await checkReport(), pages: {} };
    for (const p of TEST_PAGES) {
      go(p, true);
      await sleep(400);
      out.pages[p] = overflowing();
    }
    go("progress", true);
    $('#progress-tabs button[data-tab="skills"]')?.click();
    out.tip = await tipReport();
    go("settings", true);
    out.settings = await settingsReport();
    go("vault", true);
    out.updates = updatesReport();
    out.restore = await restoreReport();
    out.errors = ERRORS;
    report("selftest", out);
  }, 6000);
else {
  if (hook("check")) setTimeout(async () => report("check", await checkReport()), 6000);
  if (hook("tip-test")) tipReport().then((r) => report("tipTest", r));
  if (hook("restore-test")) restoreReport().then((r) => report("restoreTest", r));
  if (hook("settings-test")) setTimeout(async () => report("settingsTest", await settingsReport()), 5000);
}
if (location.hash.includes("styles"))
  document.head.insertAdjacentHTML(
    "beforeend", // final states only, no mid-fade values
    "<style>*, *::before, *::after { animation: none !important; transition: none !important; }</style>",
  );
if (location.hash.includes("styles"))
  setTimeout(() => {
    // test: a fingerprint of every element's computed style
    // (to prove a CSS reshuffle changed nothing; the random backdrop picture and running animations are left out)
    const skip = new Set(["background-image", "animation-delay", "transition-delay"]);
    // sorted: the browser lists custom properties (--ink, --book ...) in a different order on every load
    const props = (el) => {
      const cs = getComputedStyle(el);
      return [...cs]
        .filter((p) => !skip.has(p))
        .sort()
        .map((p) => p + ":" + cs.getPropertyValue(p));
    };
    const fp = (el) => {
      let h = 0;
      for (const ch of props(el).join(";")) h = (Math.imul(h, 31) + ch.charCodeAt(0)) | 0;
      return (h >>> 0).toString(36);
    };
    document.body.dataset.styles = $$("body *")
      .map((el) => (el.id || el.tagName.toLowerCase()) + "=" + fp(el))
      .join(" ");
    document.body.dataset.stylesNav = props($("#nav")).join("\n"); // one element in full, to see what differs
  }, 6000);
if (location.hash.includes("tree-test")) {
  const w = setInterval(() => {
    const t = $$(".star-sign.tree:not(.big)")[+(location.hash.match(/tree-test(\d+)/) || [0, 0])[1]];
    if (t) {
      clearInterval(w);
      t.click();
    }
  }, 500);
} // test: open a big perk tree (#...tree-test3 = the 4th)
if (location.hash.includes("about-test")) setTimeout(() => $("#settings-about").click(), 3000); // test: open About
if (location.hash.includes("update-test"))
  // test: a made-up newer version, its notice and what it opens
  setTimeout(() => {
    const real = renderAppUpdate,
      fake = { version: "9.9.9", url: "https://github.com/" };
    renderAppUpdate = () => real(fake); // the polls would hide it again
    renderAppUpdate();
    $("#app-update").click();
  }, 3000);
if (location.hash.includes("notice-test")) {
  // test: the app's notice strip with a made-up newer version (and whatever the checks found)
  const real = renderNotices;
  renderNotices = () => {
    S.app_update = { version: "9.9.9", url: "https://github.com/" }; // the polls would take it away again
    real();
  };
}
if (location.hash.includes("update-check-test"))
  // test: About's "Check for updates" (a test run answers that this version is the newest)
  setTimeout(() => {
    $("#settings-about").click();
    [...$$("#overlay-actions button")].find((b) => b.textContent === "Check for updates").click();
  }, 3000);
if (location.hash.includes("lb-test")) setTimeout(() => $(".snaps img")?.click(), 4000); // test: open the picture viewer
{
  const t = decodeURIComponent(location.hash).match(/atlas\/(hold|f)=([^/]+)/); // test: #atlas/hold=The Rift, #atlas/f=open
  if (t) setTimeout(() => (t[1] === "hold" ? atlasHold(t[2]) : atlasFilter(t[2])), 3000);
}
if (location.hash.includes("atlas-drag")) {
  const w = setInterval(() => {
    // test: drag from a pin far off to the top left; the land must stay in view
    if (!$("#atlas-pins .pin")) return;
    clearInterval(w);
    const box = $("#atlas"),
      pin = $("#atlas-pins .pin"),
      r = pin.getBoundingClientRect(),
      ev = (t, x, y, el) =>
        el.dispatchEvent(new PointerEvent(t, { bubbles: true, clientX: x, clientY: y, pointerId: 1 }));
    ev("pointerdown", r.left + 2, r.top + 2, pin);
    for (let i = 1; i <= 10; i++) ev("pointermove", r.left - 400 * i, r.top - 300 * i, box);
    ev("pointerup", r.left - 4000, r.top - 3000, box);
    document.body.dataset.atlasDrag = JSON.stringify({ x: AT.x, y: AT.y, k: AT.k });
  }, 500);
}
if (location.hash.includes("atlas-you"))
  setTimeout(() => {
    $("#atlas-you").click();
    $("#atlas-layer").style.transition = "none";
  }, 3000); // test: zoom to the player
if (location.hash.includes("launch-test")) {
  const wait = setInterval(() => {
    if (S && S.preflight.counts && !S.busy) {
      clearInterval(wait);
      play(true);
    }
  }, 300);
}
