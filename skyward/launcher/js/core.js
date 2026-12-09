"use strict";
const ERRORS = [];
addEventListener("error", (e) => ERRORS.push(String(e.message || e)));
addEventListener("unhandledrejection", (e) => ERRORS.push("promise: " + String(e.reason)));

/* The layout is designed at 1440 x 880; scale the whole interface to the window so a small window doesn't
   crop it and a large or fullscreen one doesn't leave it small in a corner. */
function fitToWindow() {
  const z = Math.min(innerWidth / 1440, innerHeight / 880);
  document.documentElement.style.zoom = Math.max(0.55, Math.min(2.5, z)).toFixed(3);
}
fitToWindow();
addEventListener("resize", fitToWindow);
/* Skyrim launcher front end: polls /api/state and renders each page. Sounds and fonts come from the
   player's own game files (build_assets.py -> assets/game). */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (t) =>
  String(t ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const hm = (secs) => {
  secs = Math.max(0, Math.round(secs || 0));
  const h = Math.floor(secs / 3600),
    m = Math.floor(secs / 60) % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
};
const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
};
const num = (n) => Number(n || 0).toLocaleString("en-US");
const roman = (n) => ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"][n] || String(n);
const clean = (s) =>
  String(s ?? "")
    .replace(/\s*\((?:<Global=[^>]+>\/?)+\)/g, "")
    .replace(/<Global=[^>]+>/g, "?")
    .replace(/\s*\[[^\]]+\.es[lmp]\]/gi, "");
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const GAIN = (v, fmt = (x) => `+${x}`) => `<span class="gain" title="gained this session">${fmt(v)}</span>`;

async function api(path, body) {
  const opt =
    body === undefined
      ? {}
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  try {
    return await (await fetch(path, opt)).json(); // a failed route answers {ok: false, error} with a 500
  } catch (e) {
    // no answer at all: the service has stopped
    return { ok: false, failed: true, error: "The launcher service did not answer." };
  }
}

let S = null;
const seen = {};
const changed = (key, val) => {
  const j = JSON.stringify(val);
  if (seen[key] === j) return false;
  seen[key] = j;
  return true;
};

/* ------------------------------------------------------------------ sound */
/* Settings live on the server (settings.json); a copy in localStorage lets the first frame use them before
   the server answers (the intro, the smoke, the volumes). */
const CFG = Object.assign(
  {
    music: true,
    music_volume: 30,
    sfx: true,
    sfx_volume: 60,
    intro: true,
    smoke: true,
    backdrop: "changing",
    brightness: 82,
    warn_gate: true,
    close_after_launch: true,
    check_updates: true,
    keep_days: 14,
    watch: true,
    recap: true,
  },
  JSON.parse(localStorage.getItem("settings") || "{}"),
);
let CFG_META = null; // defaults, choices, ranges from the server
const pref = {
  get music() {
    return CFG.music;
  },
  get sfx() {
    return CFG.sfx;
  },
};
const SFX = {};
/* A sound that tries again if it fails to load: a page opened while the launcher is still starting up
   could lose most of its sounds and the music otherwise. */
function loadAudio(src, onBack) {
  const a = new Audio(src);
  let tries = 0;
  a.addEventListener("error", () => {
    if (tries++ >= 6) return;
    setTimeout(() => {
      a.src = src;
      a.load();
      if (onBack) a.addEventListener("canplay", onBack, { once: true });
    }, 800 * tries);
  });
  return a;
}
for (const n of [
  "focus1",
  "focus2",
  "focus3",
  "focus4",
  "ok",
  "cancel",
  "prevnext",
  "book_open",
  "book_close",
  "quest_focus",
  "skills_enter",
  "skills_focus1",
  "skills_focus2",
  "skills_focus3",
  "start",
]) {
  const a = loadAudio(`assets/game/sfx/${n}.ogg`);
  a.preload = "auto";
  SFX[n] = a;
}
function sfx(name, vol = 0.55) {
  if (!pref.sfx) return;
  const pool = Object.keys(SFX).filter((k) => k === name || k.replace(/\d+$/, "") === name);
  const pick = SFX[pool[Math.floor(Math.random() * pool.length)]];
  if (!pick) return;
  const a = pick.cloneNode();
  a.volume = Math.min(1, (vol * CFG.sfx_volume) / 80); // 80: each sound at the level its call gives
  a.play().catch(() => {});
}
let lastFocusSound = 0;
const focusSound = () => {
  const t = performance.now();
  if (t - lastFocusSound > 60) {
    lastFocusSound = t;
    sfx("focus", 0.6);
  }
};
/* A button with the menu's click sound: onClick("#id" or element, fn). Missing elements are skipped. */
function onClick(el, fn) {
  el = typeof el === "string" ? $(el) : el;
  if (el)
    el.onclick = (e) => {
      sfx("ok", 0.4);
      return fn(e);
    };
}
/* A button that opens one of the server's files or folders (/api/open what=...). */
const openOnClick = (el, what) =>
  onClick(el, async () => {
    const r = await api("/api/open", { what });
    if (!r.ok) overlay("Open", esc(r.error || "Could not open it."), [["Close", hideOverlay, true]]);
  });
let themeWanted = false; // startTheme was called: a theme that loads late starts by itself
const theme = loadAudio("assets/game/sfx/theme.ogg", () => {
  if (themeWanted && theme.paused) startTheme();
});
theme.loop = true;
theme.volume = 0;
let themeTarget = CFG.music_volume / 100; // theme is loudness-normalized to -23 LUFS at build time
function fadeTheme(to, ms = 2500) {
  // a timer, not requestAnimationFrame: frames stop while the window is minimised or hidden, and the music
  // would then stay silent until it was looked at
  clearInterval(fadeTheme.timer);
  const from = theme.volume,
    t0 = Date.now();
  fadeTheme.timer = setInterval(() => {
    const k = Math.min(1, (Date.now() - t0) / ms);
    theme.volume = Math.max(0, Math.min(1, from + (to - from) * k));
    if (k >= 1) {
      clearInterval(fadeTheme.timer);
      if (to === 0) theme.pause();
    }
  }, 50);
}
function startTheme() {
  if (!pref.music) return;
  themeWanted = true;
  theme
    .play()
    .then(() => fadeTheme(themeTarget, 4000))
    .catch(() => {
      const once = () => {
        document.removeEventListener("pointerdown", once);
        document.removeEventListener("keydown", once);
        startTheme();
      };
      document.addEventListener("pointerdown", once);
      document.addEventListener("keydown", once);
    });
}
function renderToggles() {
  $("#toggle-music").classList.toggle("off", !pref.music);
  $("#toggle-sfx").classList.toggle("off", !pref.sfx);
}
$("#toggle-music").onclick = () => setSetting("music", !CFG.music);
$("#toggle-sfx").onclick = () => {
  setSetting("sfx", !CFG.sfx);
  sfx("ok");
};
renderToggles();

/* ------------------------------------------------------------------ intro */
let introDone = false;
function endIntro() {
  if (introDone) return;
  introDone = true;
  $("#intro").classList.add("gone");
  $("#intro-emblem").classList.add("gone");
  document.body.classList.remove("intro-on");
  setTimeout(() => {
    $("#intro").remove();
    $("#intro-emblem").remove();
  }, 1600);
}
startTheme();
setTimeout(endIntro, location.hash || !CFG.intro ? 0 : 3400);
$("#intro").addEventListener("click", endIntro);

/* ------------------------------------------------------------------ backdrop */
const BGS = ["bg0", "bg3", "bg4", "bg13", "bg16", "bg39", "bg270", "bg271"].sort(() => Math.random() - 0.5);
let bgi = 0;
function nextBackground() {
  const layers = $$(".bg-layer");
  const show = layers[bgi % 2],
    hide = layers[(bgi + 1) % 2];
  show.style.backgroundImage = `url(assets/bg/${BGS[bgi % BGS.length]}.jpg)`;
  show.classList.remove("show");
  void show.offsetWidth;
  show.classList.add("show");
  hide.classList.remove("show");
  bgi++;
}
function drawStars() {
  const c = $("#stars"),
    dpr = window.devicePixelRatio || 1;
  c.width = innerWidth * dpr;
  c.height = innerHeight * dpr;
  const g = c.getContext("2d");
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  // spread over the screen, not the window, so resizing shows more or less sky instead of moving every star
  const w = Math.max(innerWidth, screen.availWidth || 0) * dpr,
    h = Math.max(innerHeight, screen.availHeight || 0) * dpr;
  const n = Math.round((900 * w * h) / (1440 * 880 * dpr * dpr)); // as many as before in a 1440 x 880 window
  for (let i = 0; i < n; i++) {
    const x = rnd() * w,
      y = rnd() * h,
      r = Math.pow(rnd(), 3) * 1.6 * dpr + 0.3;
    g.fillStyle = `rgba(${200 + rnd() * 55},${210 + rnd() * 45},255,${0.25 + rnd() * 0.6})`;
    g.beginPath();
    g.arc(x, y, r, 0, Math.PI * 2);
    g.fill();
  }
}
drawStars();
addEventListener("resize", drawStars);

/* ------------------------------------------------------------------ navigation */
const PAGES = ["continue", "preparations", "progress", "journal", "atlas", "chronicle", "vault", "settings", "quit"];
const BOOKS = new Set(["journal", "chronicle"]);
let page = "continue",
  navFocus = 0,
  progressTab = "skills";
function go(p, quiet) {
  if (p === "quit") return confirmQuit();
  if (p !== page && !quiet) {
    if (BOOKS.has(p)) sfx("book_open", 0.6);
    else if (BOOKS.has(page)) sfx("book_close", 0.6);
    else if (p === "progress" && progressTab === "skills") sfx("skills_enter", 0.5);
    else sfx("ok", 0.45);
  }
  page = p;
  if (p === "atlas") requestAnimationFrame(atlasShown);
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.page === p));
  $$(".page").forEach((s) => s.classList.toggle("active", s.id === "page-" + p));
  document.body.classList.toggle("deep", p !== "continue");
  document.body.classList.toggle("sky", p === "progress" && progressTab === "skills");
  navFocus = PAGES.indexOf(p);
  markFocus();
}
function markFocus() {
  $$("#nav button").forEach((b, i) => b.classList.toggle("focus", i === navFocus));
}
$$("#nav button").forEach((b, i) => {
  b.addEventListener("click", () => go(b.dataset.page));
  b.addEventListener("mouseenter", () => {
    if (navFocus !== i) {
      navFocus = i;
      markFocus();
      focusSound();
    }
  });
});
$$("#progress-tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    progressTab = b.dataset.tab;
    $$("#progress-tabs button").forEach((x) => x.classList.toggle("active", x === b));
    $$("#page-progress .subpage").forEach((s) => s.classList.toggle("active", s.id === "sub-" + progressTab));
    document.body.classList.toggle("sky", progressTab === "skills");
    sfx(progressTab === "skills" ? "skills_enter" : "prevnext", 0.5);
  }),
);
document.addEventListener("keydown", (e) => {
  if (!introDone) {
    endIntro();
    return;
  }
  if (!$("#lightbox").classList.contains("hidden")) {
    if (e.key === "Escape") closeLightbox();
    else if (e.key === "ArrowRight") stepLightbox(1);
    else if (e.key === "ArrowLeft") stepLightbox(-1);
    e.preventDefault();
    return;
  }
  if (!$("#tree-view").classList.contains("hidden")) {
    if (e.key === "Escape" || e.key === "Enter") closeTree();
    e.preventDefault();
    return;
  }
  if (!$("#recap").classList.contains("hidden")) {
    if (e.key === "Escape" || e.key === "Enter") closeRecap();
    return;
  }
  if (!$("#overlay").classList.contains("hidden")) {
    if (e.key === "Escape") {
      sfx("cancel");
      hideOverlay();
    }
    if (e.key === "Enter") {
      const b = $("#overlay-actions .primary");
      if (b) b.click();
    }
    return;
  }
  if (page === "settings" && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
    stepSetting(setFocus, e.key === "ArrowRight" ? 1 : -1);
    e.preventDefault();
    return;
  }
  if (e.key === "ArrowDown") {
    navFocus = (navFocus + 1) % PAGES.length;
    markFocus();
    focusSound();
    e.preventDefault();
  } else if (e.key === "ArrowUp") {
    navFocus = (navFocus + PAGES.length - 1) % PAGES.length;
    markFocus();
    focusSound();
    e.preventDefault();
  } else if (e.key === "Enter") {
    if (PAGES[navFocus] === page && page === "continue") $("#play").click();
    else go(PAGES[navFocus]);
  } else if (e.key === "Escape") {
    if (page === "continue") confirmQuit();
    else {
      sfx("cancel");
      go("continue", true);
    }
  }
});

/* ------------------------------------------------------------------ overlay */
function overlay(title, text, actions = [], cls = "") {
  $("#overlay").className = "overlay " + cls;
  $("#overlay-title").textContent = title;
  $("#overlay-text").innerHTML = text;
  const box = $("#overlay-actions");
  box.innerHTML = "";
  actions.forEach(([label, fn, primary]) => {
    const b = document.createElement("button");
    b.className = "ghost" + (primary ? " primary" : "");
    b.textContent = label;
    b.onclick = fn;
    b.onmouseenter = focusSound;
    box.appendChild(b);
  });
}
function hideOverlay() {
  $("#overlay").className = "overlay hidden";
}
function quitNow() {
  fadeTheme(0, 600);
  $("#blackout").classList.add("on");
  api("/api/quit", {});
  setTimeout(() => window.close(), 700);
}
function confirmQuit() {
  sfx("ok", 0.4);
  overlay("Quit", "Close the launcher?" + (CFG.backup ? " Your saves are already backed up." : ""), [
    ["Yes", quitNow, true],
    [
      "No",
      () => {
        sfx("cancel");
        hideOverlay();
      },
    ],
  ]);
}

/* ------------------------------------------------------------------ play */
$("#play").addEventListener("click", () => play(false));
$("#play-menu").addEventListener("click", () => play(false, true));
$("#play").addEventListener("mouseenter", () => {
  if (!$("#play").disabled) focusSound();
});
async function play(force, menu = false) {
  const r = await api("/api/launch", { force, menu });
  if (r.ok) {
    sfx("start", 0.5);
    fadeTheme(0, 3500);
    $("#blackout").classList.add("on");
    overlay("Skyrim", "", [], "launching");
    if (CFG.close_after_launch)
      setTimeout(() => {
        api(r.watch ? "/api/hide" : "/api/quit", {});
        window.close();
      }, 5200);
    else if (r.watch)
      // staying open behind the game: swap the page for a small one until the game closes (resting.html)
      setTimeout(() => location.replace("resting.html"), 5200);
    else
      setTimeout(() => {
        hideOverlay();
        $("#blackout").classList.remove("on");
      }, 5200);
  } else if (r.stale) {
    sfx("ok", 0.4);
    overlay(
      "Preparations",
      "The checks are more than half an hour old. Running them again before you set out...",
      [],
      "",
    );
    const before = S && S.checks_at;
    await api("/api/reload", {});
    // Wait for a fresh preflight verdict. The other pages can keep loading.
    const wait = setInterval(async () => {
      await poll();
      if (S && S.checks_at && S.checks_at !== before) {
        clearInterval(wait);
        hideOverlay();
        play(force, menu);
      }
    }, 800);
  } else if (r.confirm) {
    sfx("ok", 0.4);
    overlay("Warnings", "Some checks raised a warning. You can read them under Preparations.", [
      [
        "Launch anyway",
        () => {
          hideOverlay();
          play(true, menu);
        },
        true,
      ],
      [
        "Show me",
        () => {
          hideOverlay();
          go("preparations");
        },
      ],
    ]);
  } else {
    sfx("cancel");
    overlay("Not yet", esc(r.error || "Something went wrong."), [["Close", hideOverlay, true]]);
  }
}

/* ------------------------------------------------------------------ tooltips
   One launcher-styled tooltip for everything: any title="..." (and SVG <title>) is moved to data-tip as it
   appears, so Edge never shows its own grey box. */
const TIP = document.createElement("div");
TIP.id = "tip";
TIP.className = "tip";
document.body.appendChild(TIP);
function tipAdopt(root) {
  if (root.nodeType !== 1) return;
  const els = root.matches("[title]") ? [root, ...root.querySelectorAll("[title]")] : root.querySelectorAll("[title]");
  for (const el of els) {
    el.dataset.tip = el.getAttribute("title");
    el.removeAttribute("title");
  }
  for (const t of root.tagName === "title" ? [root] : root.querySelectorAll("svg title")) {
    if (t.parentNode) {
      t.parentNode.dataset.tip = t.textContent;
      t.remove();
    }
  }
}
tipAdopt(document.body);
new MutationObserver((ms) => {
  for (const m of ms)
    m.type === "attributes" ? m.target.hasAttribute("title") && tipAdopt(m.target) : m.addedNodes.forEach(tipAdopt);
}).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
let tipEl = null,
  tipTimer = 0;
function tipPlace(e) {
  const z = parseFloat(document.documentElement.style.zoom) || 1,
    W = innerWidth / z,
    H = innerHeight / z;
  let x = e.clientX / z + 16,
    y = e.clientY / z + 20;
  if (x + TIP.offsetWidth > W - 8) x = Math.max(8, e.clientX / z - TIP.offsetWidth - 12);
  if (y + TIP.offsetHeight > H - 8) y = e.clientY / z - TIP.offsetHeight - 12;
  TIP.style.left = x + "px";
  TIP.style.top = y + "px";
}
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest?.("[data-tip]");
  if (el === tipEl) return;
  // the hovered element was redrawn with the same text: keep the tooltip up instead of flickering
  if (el && tipEl && !tipEl.isConnected && TIP.classList.contains("on") && el.dataset.tip === TIP.textContent) {
    tipEl = el;
    return;
  }
  tipEl = el;
  clearTimeout(tipTimer);
  TIP.classList.remove("on");
  if (!el || !el.dataset.tip) return;
  tipTimer = setTimeout(() => {
    TIP.textContent = el.dataset.tip;
    tipPlace(e);
    TIP.classList.add("on");
  }, 250);
});
document.addEventListener("mousemove", (e) => {
  if (tipEl && TIP.classList.contains("on")) {
    if (tipEl.dataset.tip !== TIP.textContent) TIP.textContent = tipEl.dataset.tip;
    tipPlace(e);
  }
});
for (const ev of ["mousedown", "wheel", "keydown"])
  document.addEventListener(
    ev,
    () => {
      clearTimeout(tipTimer);
      TIP.classList.remove("on");
      tipEl = null;
    },
    true,
  );
