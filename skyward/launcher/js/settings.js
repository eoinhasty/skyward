"use strict";
/* ------------------------------------------------------------------ settings */
const SETTINGS_UI = [
  [
    "Sound",
    [
      ["music", "Music", "toggle", "The main theme, playing softly while the launcher is open."],
      ["music_volume", "Music volume", "range", "How loud the theme plays.", "music"],
      ["sfx", "Menu sounds", "toggle", "The game's own menu sounds when you move, select and open books."],
      ["sfx_volume", "Menu sound volume", "range", "How loud the menu sounds play.", "sfx"],
    ],
  ],
  [
    "Look",
    [
      ["intro", "Opening emblem", "toggle", "The emblem and \u201cpress any key\u201d when the launcher opens."],
      ["smoke", "Drifting smoke", "toggle", "Live smoke over the backdrop. Turn it off if the launcher feels slow."],
      ["backdrop", "Backdrop", "choice", "Changing: a different screenshot every 40 seconds. Fixed: stays on one."],
      ["brightness", "Backdrop brightness", "range", "How bright the screenshots behind the menu are."],
    ],
  ],
  [
    "Launching",
    [
      [
        "profile",
        "Mod Organizer profile",
        "choice",
        "The profile you play: the game starts with its mods, and the launcher reads and backs up its saves.",
      ],
      [
        "warn_gate",
        "Ask on warnings",
        "toggle",
        "When a check raises a warning, ask before starting the game. A failed check always stops the launch.",
      ],
      [
        "close_after_launch",
        "Close after launch",
        "toggle",
        "Close the launcher once the game is starting. Off: it stays open behind the game.",
      ],
      [
        "watch",
        "Watch while playing",
        "toggle",
        "Stay in the background while you play: back up each new save within a minute, and look for a crash log when the game closes.",
      ],
      [
        "recap",
        "Summary after playing",
        "toggle",
        "When you quit the game, reopen the launcher with what the session changed, or what went wrong if it crashed.",
        "watch",
      ],
    ],
  ],
  [
    "Checks and vault",
    [
      [
        "check_updates",
        "Look for mod updates",
        "toggle",
        "Ask Nexus once a day which mods have newer versions. Runs in the background; shown in Preparations.",
      ],
      [
        "app_updates",
        "Look for Skyward updates",
        "toggle",
        "Ask GitHub once a day whether a newer Skyward is out, and say so under the menu.",
      ],
      [
        "backup",
        "Back up saves",
        "toggle",
        "Copy every new save to the backup folder (Settings, Folders), so a broken save is never the end of a run. The game itself only keeps a few autosaves and quicksaves.",
      ],
      [
        "keep_days",
        "Keep every save for",
        "choice",
        "Backups from these last days are all kept; older days keep only their last save of the day.",
        "backup",
      ],
    ],
  ],
];
const SETTING_KEYS = SETTINGS_UI.flatMap(([, rows]) => rows.map((r) => r[0]));
let setFocus = SETTING_KEYS[0];

function fmtSetting(k, v) {
  if (k === "keep_days") return `${v} days`;
  if (k === "profile") return v; // a name, shown as MO2 has it
  if (typeof v === "boolean") return v ? "On" : "Off";
  if (typeof v === "string") return v.charAt(0).toUpperCase() + v.slice(1);
  return String(v);
}
function rangeOf(k) {
  return (CFG_META && CFG_META.ranges[k]) || (k === "brightness" ? [40, 120] : [0, 100]);
}
function choicesOf(k) {
  return (
    (CFG_META && CFG_META.choices[k]) ||
    { backdrop: ["changing", "fixed"], keep_days: [7, 14, 30, 60, 90], profile: [CFG.profile] }[k]
  );
}

function applySettings(first) {
  localStorage.setItem("settings", JSON.stringify(CFG));
  themeTarget = CFG.music_volume / 100;
  if (!first) {
    if (CFG.music) {
      if (theme.paused) startTheme();
      else fadeTheme(themeTarget, 300);
    } else if (!theme.paused) fadeTheme(0, 800);
  }
  document.body.classList.toggle("no-smoke", !CFG.smoke);
  document.documentElement.style.setProperty("--bg-bright", (CFG.brightness / 100).toFixed(2));
  renderToggles();
  renderSettings();
}

let saveTimer = null,
  pending = {};
function setSetting(k, v) {
  if (CFG[k] === v) return;
  CFG[k] = v;
  pending[k] = v;
  applySettings();
  clearTimeout(saveTimer); // sliders send many changes; post them together
  saveTimer = setTimeout(async () => {
    const body = pending;
    pending = {};
    const r = await api("/api/settings", body);
    if (r.settings) Object.assign(CFG, r.settings); // else kept locally
  }, 250);
}
function stepSetting(k, dir) {
  const v = CFG[k];
  if (typeof v === "boolean") setSetting(k, !v);
  else if (choicesOf(k)) {
    const c = choicesOf(k);
    setSetting(k, c[(c.indexOf(v) + dir + c.length) % c.length]);
  } else {
    const [lo, hi] = rangeOf(k);
    setSetting(k, Math.max(lo, Math.min(hi, v + dir * 5)));
  }
  sfx(k === "sfx_volume" || k === "sfx" ? "ok" : "focus", 0.5);
}

function renderSettings() {
  const box = $("#settings");
  if (!box) return;
  const defaults = CFG_META ? CFG_META.defaults : {};
  if (!box.dataset.built) {
    box.dataset.built = "1";
    box.innerHTML = [0, 1]
      .map(
        (col) =>
          `<div class="set-col">${SETTINGS_UI.filter((_, i) => i % 2 === col)
            .map(
              ([title, rows]) =>
                `<div class="set-group"><h2>${esc(title)}</h2>${rows
                  .map(
                    ([k, label, kind]) => `
        <div class="set-row" data-k="${k}" data-kind="${kind}"><div class="lbl">${esc(label)}</div>
          <div class="ctl">${
            kind === "range"
              ? `<span class="arw" data-d="-1">&#9664;</span><div class="slider"><div class="track"></div><div class="fill"></div><div class="knob"></div></div><span class="arw" data-d="1">&#9654;</span><span class="val num"></span>`
              : `<span class="arw" data-d="-1">&#9664;</span><span class="val"></span><span class="arw" data-d="1">&#9654;</span>`
          }</div></div>`,
                  )
                  .join("")}</div>`,
            )
            .join("")}</div>`,
      )
      .join("");
    $$(".set-row", box).forEach((row) => {
      const k = row.dataset.k;
      row.addEventListener("mouseenter", () => {
        if (setFocus !== k) {
          setFocus = k;
          focusSound();
          renderSettings();
        }
      });
      $$(".arw", row).forEach((a) => a.addEventListener("click", () => stepSetting(k, +a.dataset.d)));
      if (row.dataset.kind !== "range") $(".val", row).addEventListener("click", () => stepSetting(k, 1));
      const sl = $(".slider", row);
      if (sl) {
        const fromX = (x) => {
          const r = sl.getBoundingClientRect(),
            [lo, hi] = rangeOf(k);
          return Math.round(lo + (hi - lo) * Math.max(0, Math.min(1, (x - r.left) / r.width)));
        };
        sl.addEventListener("pointerdown", (e) => {
          sl.setPointerCapture(e.pointerId);
          setSetting(k, fromX(e.clientX));
          const move = (ev) => setSetting(k, fromX(ev.clientX));
          const up = () => {
            sl.removeEventListener("pointermove", move);
            sl.removeEventListener("pointerup", up);
            sfx("ok", 0.4);
          };
          sl.addEventListener("pointermove", move);
          sl.addEventListener("pointerup", up);
        });
      }
    });
  }
  const hints = Object.fromEntries(SETTINGS_UI.flatMap(([, rows]) => rows.map((r) => [r[0], r])));
  $$(".set-row", box).forEach((row) => {
    const k = row.dataset.k,
      v = CFG[k],
      dep = hints[k][4];
    row.style.display = CFG_META && (CFG_META.hidden || []).includes(k) ? "none" : "";
    row.classList.toggle("focus", k === setFocus);
    row.classList.toggle("disabled", !!dep && !CFG[dep]);
    const val = $(".val", row);
    val.textContent = fmtSetting(k, v);
    val.classList.toggle("on", v === true);
    val.classList.toggle("off", v === false);
    val.classList.toggle("changed", k in defaults && defaults[k] !== v);
    if (row.dataset.kind === "range") {
      const [lo, hi] = rangeOf(k),
        pct = (((v - lo) / (hi - lo)) * 100).toFixed(1) + "%";
      $(".fill", row).style.width = pct;
      $(".knob", row).style.left = pct;
    }
  });
  const h = hints[setFocus];
  $("#setting-hint").textContent = h ? h[3] : "";
}

$("#settings-reset").onclick = async () => {
  sfx("ok", 0.45);
  const r = await api("/api/settings", { reset: true });
  if (r.settings) {
    Object.assign(CFG, r.settings);
    applySettings();
  }
};
onClick("#settings-about", () => {
  const m = CFG_META || {};
  overlay(
    "Skyward" + (m.version ? " " + m.version : ""),
    `<div class="about">
      <p>A launcher and save companion for Skyrim Special Edition.</p>
      <p>Released under the MIT License. The art, sound and fonts it shows are built on this PC from your own copy
        of the game; none of them come with Skyward. The Cinzel font is used under the SIL Open Font License.</p>
      <p class="small">Skyward is a fan-made tool, not affiliated with or endorsed by Bethesda Softworks or ZeniMax
        Media. The Elder Scrolls, Skyrim and their logos are trademarks of ZeniMax Media Inc.</p>
    </div>`,
    [
      ...(m.project
        ? [
            ["Check for updates", checkForUpdates],
            ["Project page", () => api("/api/open", { what: "project" })],
          ]
        : []),
      ["Close", hideOverlay, true],
    ],
  );
});
$("#settings-folders").onclick = () => {
  sfx("ok", 0.45);
  location.href = "/setup.html"; // the first-run setup page; saving there restarts the launcher
};
applySettings(true);
(async () => {
  try {
    const r = await api("/api/settings");
    if (!r.settings) return; // server not up yet; the local copy stands
    CFG_META = r;
    // carry over the Music / Sounds switches from before Settings existed
    const old = {};
    for (const k of ["music", "sfx"])
      if (localStorage.getItem(k)) {
        old[k] = localStorage.getItem(k) !== "off";
        localStorage.removeItem(k);
      }
    Object.assign(CFG, r.settings, old);
    if (Object.keys(old).length) api("/api/settings", old);
    applySettings(true);
    if (!CFG.music && !theme.paused) fadeTheme(0, 300);
  } catch (e) {
    /* server not up yet; the local copy stands */
  }
})();
