"use strict";
/* ------------------------------------------------------------------ atlas */
const AT = { meta: null, k: 1, x: 0, y: 0, minK: 0.1, fitted: false, data: null };
let LAND = [0, 0, 1, 1]; // the map image (already cropped to Skyrim's bounds), set from tamriel.json
fetch("assets/game/map/tamriel.json")
  .then((r) => {
    if (!r.ok) throw new Error("no map"); // not built: the game's terrain LOD couldn't be read (build_assets.world_map)
    return r.json();
  })
  .then((m) => {
    AT.meta = m;
    LAND = [m.width * 0.03, m.height * 0.03, m.width * 0.97, m.height * 0.97];
    $("#atlas-map").style.width = m.width + "px";
    $("#atlas-map").style.height = m.height + "px";
    if (AT.data) renderAtlas(AT.data, true);
    if (page === "atlas" && !AT.moved) atlasFit(false); // the page opened before the map's size was known
  })
  .catch(() => $("#page-atlas").classList.add("no-map"));
// The marker icons are built from SkyUI's map art; without it, a plain diamond stands in for every kind.
const PLAIN_MARKER =
  "data:image/svg+xml," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="M10 2 18 10 10 18 2 10Z" fill="#e9e5da" stroke="#000" stroke-width="1.5"/></svg>',
  );
fetch("assets/game/map/markers/11.svg", { method: "HEAD" })
  .then((r) => (AT.plainMarkers = !r.ok))
  .catch(() => (AT.plainMarkers = true))
  .then(() => AT.plainMarkers && AT.data && renderAtlas(AT.data, true));
const markerSrc = (m) =>
  AT.plainMarkers ? PLAIN_MARKER : `assets/game/map/markers/${m.type <= 59 ? m.type : 11}${m.found ? "" : "u"}.svg`;
function mapXY(x, y) {
  const m = AT.meta,
    s = m.width / m.cells_x;
  return [(x / 4096 - m.cell_left) * s, (m.cell_top - y / 4096) * s];
}
function atlasApply(anim) {
  const l = $("#atlas-layer"),
    box = $("#atlas");
  // keep the land under the middle of the view, so the map can't be dragged away (left 260 px = the panel)
  if (box.clientWidth) {
    const cx = 260 + (box.clientWidth - 260) / 2,
      cy = box.clientHeight / 2,
      [x0, y0, x1, y1] = LAND;
    AT.x = Math.min(cx - x0 * AT.k, Math.max(cx - x1 * AT.k, AT.x));
    AT.y = Math.min(cy - y0 * AT.k, Math.max(cy - y1 * AT.k, AT.y));
  }
  l.style.transition = anim ? "transform .7s cubic-bezier(.2,.7,.2,1)" : "none";
  l.style.transform = `translate(${AT.x}px, ${AT.y}px) scale(${AT.k})`;
  l.style.setProperty("--k", AT.k);
  // markers keep their screen size, growing a little as you zoom in (like the game's map)
  const fit = AT.minK / 0.85;
  l.style.setProperty("--ik", ((1 / AT.k) * Math.sqrt(Math.max(1, Math.min(3, AT.k / fit)))).toFixed(4));
}
function atlasFit(anim) {
  const box = $("#atlas"),
    W = box.clientWidth,
    H = box.clientHeight;
  if (!W || !H || !AT.meta) return;
  const [x0, y0, x1, y1] = LAND,
    left = 260; // keep the land clear of the panel on the left
  AT.k = Math.min((W - left) / (x1 - x0), H / (y1 - y0));
  AT.minK = AT.k * 0.85;
  AT.x = left + (W - left - (x1 - x0) * AT.k) / 2 - x0 * AT.k;
  AT.y = (H - (y1 - y0) * AT.k) / 2 - y0 * AT.k;
  AT.fitted = true;
  atlasApply(anim);
}
function atlasShown() {
  const map = $("#atlas-map");
  if (!map.getAttribute("src")) map.src = map.dataset.src; // over a megabyte: loaded the first time the Atlas opens
  if (!AT.fitted) atlasFit(false);
}
function atlasLocal(e) {
  const box = $("#atlas"),
    r = box.getBoundingClientRect();
  return [((e.clientX - r.left) * box.clientWidth) / r.width, ((e.clientY - r.top) * box.clientHeight) / r.height];
}
function atlasZoom(px, py, f, anim) {
  AT.moved = true;
  const nk = Math.max(AT.minK, Math.min(2.6, AT.k * f));
  AT.x = px - ((px - AT.x) * nk) / AT.k;
  AT.y = py - ((py - AT.y) * nk) / AT.k;
  AT.k = nk;
  atlasApply(anim);
}
function atlasCenter(mx, my, k) {
  const box = $("#atlas"),
    left = 260;
  AT.moved = true;
  AT.k = k;
  AT.x = left + (box.clientWidth - left) / 2 - mx * k;
  AT.y = box.clientHeight / 2 - my * k;
  atlasApply(true);
}
(function atlasInput() {
  const box = $("#atlas");
  box.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const [px, py] = atlasLocal(e);
      atlasZoom(px, py, e.deltaY < 0 ? 1.18 : 1 / 1.18);
    },
    { passive: false },
  );
  let drag = null;
  box.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    drag = { p: atlasLocal(e), x: AT.x, y: AT.y };
    box.setPointerCapture(e.pointerId);
    box.classList.add("drag");
  });
  box.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const [px, py] = atlasLocal(e);
    AT.moved = true;
    AT.x = drag.x + px - drag.p[0];
    AT.y = drag.y + py - drag.p[1];
    atlasApply(false);
  });
  const end = () => {
    drag = null;
    box.classList.remove("drag");
  };
  box.addEventListener("pointerup", end);
  box.addEventListener("pointercancel", end);
  box.addEventListener("dblclick", (e) => {
    const [px, py] = atlasLocal(e);
    atlasZoom(px, py, 1.8, true);
  });
  addEventListener("resize", () => {
    if (AT.moved) return;
    if (page === "atlas") atlasFit(false);
    else AT.fitted = false;
  });
})();
onClick("#atlas-fit", () => {
  AT.moved = false;
  atlasFit(true);
});
AT.filter = "all";
function atlasFilter(f) {
  AT.filter = f;
  const box = $("#atlas");
  box.classList.remove("f-new", "f-open", "f-heard");
  if (f !== "all") box.classList.add("f-" + f);
  $$("#atlas-filters button").forEach((b) => b.classList.toggle("on", b.dataset.f === f));
}
function atlasHold(h) {
  // light one hold: its land tinted (from the game's own map cells), the other holds' places dimmed
  const a = AT.data,
    cv = $("#atlas-hold"),
    g = a && a.grid;
  $("#atlas").classList.toggle("f-hold", !!h);
  $$("#atlas-pins .pin").forEach((p) => p.classList.toggle("lit", !!h && p.dataset.h === h));
  $$("#atlas-labels .hold-label").forEach((l) => l.classList.toggle("lit", l.dataset.h === h));
  const i = g && h ? g.holds.indexOf(h) : -1;
  cv.classList.toggle("on", i >= 0);
  if (i < 0 || !AT.meta) return;
  const rows = g.rows,
    W = rows[0].length,
    H = rows.length,
    ch = String.fromCharCode(65 + i);
  if (cv.width !== W || cv.height !== H) {
    cv.width = W;
    cv.height = H;
  }
  const ctx = cv.getContext("2d"),
    img = ctx.createImageData(W, H);
  rows.forEach((row, r) => {
    for (let c = 0; c < W; c++) if (row[c] === ch) img.data.set([214, 185, 124, 255], (r * W + c) * 4);
  });
  ctx.putImageData(img, 0, 0);
  const [x, y] = mapXY(g.x0 * 4096, (g.y1 + 1) * 4096),
    s = AT.meta.width / AT.meta.cells_x;
  Object.assign(cv.style, { left: x + "px", top: y + "px", width: W * s + "px", height: H * s + "px" });
}

function placeLabels(a, onMap) {
  // move each hold's name off the places: of the spots inside the hold, the one nearest its middle that
  // covers the fewest pins at the whole-map zoom (names keep their screen size, so the fit zoom decides)
  const g = a.grid;
  if (!g || !AT.meta) return;
  const box = $("#atlas"),
    [x0, y0, x1, y1] = LAND,
    left = 260;
  const kfit = Math.min(((box.clientWidth || 1920) - left) / (x1 - x0), (box.clientHeight || 960) / (y1 - y0));
  const pins = onMap.map((m) => mapXY(m.x, m.y)),
    s = AT.meta.width / AT.meta.cells_x,
    pad = 12 / kfit;
  $$("#atlas-labels .hold-label").forEach((el) => {
    const h = el.dataset.h,
      i = g.holds.indexOf(h),
      mid = (a.labels || {})[h];
    if (i < 0 || !mid) return;
    const ch = String.fromCharCode(65 + i),
      [cx, cy] = mapXY(mid[0], mid[1]);
    const w = (el.textContent.length * 20.5) / kfit / 2 + pad,
      hh = 13 / kfit + pad,
      span = Math.ceil(w / s);
    let best = null;
    g.rows.forEach((row, r) => {
      for (let c = 0; c < row.length; c++) {
        if (row[c] !== ch || row[c - span] !== ch || row[c + span] !== ch) continue; // the whole name stays inside the hold
        const [x, y] = mapXY((g.x0 + c + 0.5) * 4096, (g.y1 - r + 0.5) * 4096);
        const hits = pins.filter(([px, py]) => Math.abs(px - x) < w && Math.abs(py - y) < hh).length;
        const score = hits * 1e9 + (x - cx) ** 2 + (y - cy) ** 2 * 2;
        if (!best || score < best[0]) best = [score, x, y];
      }
    });
    if (best) {
      el.style.left = best[1].toFixed(0) + "px";
      el.style.top = best[2].toFixed(0) + "px";
    }
  });
}
function renderAtlas(a, force) {
  if (!a) return;
  AT.data = a;
  if (!AT.meta || (!changed("atlas", a) && !force)) return;
  const onMap = a.markers.filter((m) => m.map);
  const fresh = a.markers.filter((m) => m.new).length,
    open = onMap.filter((m) => m.found && m.cleared === false).length;
  const cleared = a.markers.filter((m) => m.found && m.cleared).length;
  $("#atlas-found").textContent = a.found;
  $("#atlas-new").textContent = fresh ? `+${fresh} this session` : "";
  const away = a.markers.filter((m) => m.found && !m.map).length;
  $("#atlas-heard").textContent = [
    a.heard ? `and ${a.heard} more heard of` : "",
    away ? `${away} beyond this map` : "",
    cleared ? `${cleared} cleared` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const filters = [
    ["all", "All", onMap.length],
    ...(a.session_known ? [["new", "This session", fresh]] : []),
    ["open", "Not cleared", open],
    ["heard", "Heard of", onMap.filter((m) => !m.found).length],
  ];
  if (!filters.some((f) => f[0] === AT.filter)) AT.filter = "all";
  $("#atlas-filters").innerHTML = filters
    .map(
      ([f, label, n]) =>
        `<button class="toggle" data-f="${f}"${n || f === "all" ? "" : " disabled"}>${label} <span class="n">${n}</span></button>`,
    )
    .join("");
  $$("#atlas-filters button").forEach((b) => {
    b.onmouseenter = focusSound;
    onClick(b, () => atlasFilter(AT.filter === b.dataset.f ? "all" : b.dataset.f));
  });
  atlasFilter(AT.filter);
  $("#atlas-pins").innerHTML =
    onMap
      .map((m, i) => {
        const [x, y] = mapXY(m.x, m.y);
        const cls = [
          "pin",
          m.found ? "" : "heard",
          m.new ? "new" : "",
          m.found && m.cleared === false ? "open" : "",
          m.cleared ? "cleared" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return `<img class="${cls}" draggable="false" data-i="${i}" data-h="${esc(m.hold || "")}" src="${markerSrc(m)}" style="left:${x.toFixed(1)}px;top:${y.toFixed(1)}px" alt="">`;
      })
      .join("") +
    (a.player && a.player.x !== undefined
      ? (() => {
          const [x, y] = mapXY(a.player.x, a.player.y);
          return `<div class="you" style="left:${x}px;top:${y}px"></div>`;
        })()
      : "");
  $("#atlas-labels").innerHTML = Object.entries(a.labels || {})
    .map(([h, [x, y]]) => {
      const [px, py] = mapXY(x, y);
      return `<div class="hold-label" data-h="${esc(h)}" style="left:${px.toFixed(0)}px;top:${py.toFixed(0)}px">${esc(h.replace(/ Hold$/, ""))}</div>`;
    })
    .join("");
  placeLabels(a, onMap);
  const holds = Object.entries(a.holds).sort((p, q) => q[1] - p[1]);
  const newIn = {};
  a.markers.forEach((m) => {
    if (m.new) newIn[m.hold || "Elsewhere"] = (newIn[m.hold || "Elsewhere"] || 0) + 1;
  });
  $("#atlas-holds").innerHTML = holds
    .map(
      ([h, n]) =>
        `<li data-h="${esc(h)}"><span>${esc(h)}</span><span class="n">${newIn[h] ? `<em>+${newIn[h]}</em>` : ""}${n}</span></li>`,
    )
    .join("");
  $$("#atlas-holds li").forEach((li) => {
    li.onmouseenter = () => {
      focusSound();
      atlasHold(li.dataset.h);
    };
    li.onmouseleave = () => atlasHold(null);
    li.onclick = () => {
      const p = (a.labels || {})[li.dataset.h];
      if (p) {
        sfx("prevnext", 0.45);
        const [x, y] = mapXY(p[0], p[1]);
        atlasCenter(x, y, (AT.minK / 0.85) * 2.1);
      }
    };
  });
  const you = a.player;
  $("#atlas-you").textContent = you && you.place ? `You are ${you.inside ? "in" : "near"} ${you.place}` : "";
  $("#atlas-you").onclick = () => {
    if (you && you.x !== undefined) {
      sfx("prevnext", 0.45);
      const [x, y] = mapXY(you.x, you.y);
      atlasCenter(x, y, (AT.minK / 0.85) * 2.4);
    }
  };
  const tip = $("#atlas-tip");
  $$("#atlas-pins .pin").forEach((pin) => {
    const m = onMap[+pin.dataset.i];
    pin.onmouseenter = () => {
      const notes = [
        m.hold || "",
        !m.found ? "heard of, not yet visited" : m.cleared ? "cleared" : m.cleared === false ? "not yet cleared" : "",
      ]
        .filter(Boolean)
        .join(" · ");
      tip.innerHTML = `${esc(m.name)}<div class="h">${esc(notes)}</div>${m.new ? `<div class="g">found this session</div>` : ""}`;
      const box = $("#atlas"),
        r = box.getBoundingClientRect(),
        pr = pin.getBoundingClientRect(),
        s = box.clientWidth / r.width;
      tip.style.left = (pr.left + pr.width / 2 - r.left) * s + 16 + "px";
      tip.style.top = (pr.top - r.top) * s - 8 + "px";
      tip.classList.add("on");
      focusSound();
    };
    pin.onmouseleave = () => tip.classList.remove("on");
  });
}
