"use strict";
/* ------------------------------------------------------------------ skills: constellations */
function hash(s) {
  let h = 2166136261;
  for (const ch of s) {
    h ^= ch.charCodeAt(0);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}
function constellation(name) {
  let seed = hash(name) || 1;
  const rnd = () =>
    ((seed = Math.imul(seed ^ (seed >>> 15), 2246822507) ^ Math.imul(seed ^ (seed >>> 13), 3266489909)) >>> 0) /
    4294967296;
  const n = 7 + Math.floor(rnd() * 4),
    pts = [];
  for (let tries = 0; pts.length < n && tries < 400; tries++) {
    const p = [12 + rnd() * 176, 10 + rnd() * 80];
    if (pts.every((q) => Math.hypot(p[0] - q[0], p[1] - q[1]) > 24)) pts.push(p);
  }
  // minimum spanning tree from the leftmost star: the order stars light up in
  pts.sort((a, b) => a[0] - b[0]);
  const inTree = [0],
    edges = [];
  while (inTree.length < pts.length) {
    let best = null;
    for (const i of inTree)
      for (let j = 0; j < pts.length; j++) {
        if (inTree.includes(j)) continue;
        const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]);
        if (!best || d < best[2]) best = [i, j, d];
      }
    edges.push([best[0], best[1]]);
    inTree.push(best[1]);
  }
  return { pts, edges, order: inTree };
}
/* The skill's real perk tree, laid out as the game's skills menu lays it out (from its AVIF record): your perks
   lit, gold for those taken this session, brighter grey for the ones you could take now. Hover a star for it. */
function tvSky(name, W, H) {
  let seed = hash(name + "sky") || 1;
  const rnd = () =>
    ((seed = Math.imul(seed ^ (seed >>> 15), 2246822507) ^ Math.imul(seed ^ (seed >>> 13), 3266489909)) >>> 0) /
    4294967296;
  let out = `<g class="tv-bg">`;
  for (let i = 0; i < 170; i++) {
    const r = rnd() < 0.08 ? 1.3 + rnd() : 0.35 + rnd() * 0.6;
    out += `<circle cx="${(rnd() * W * 1.3 - W * 0.15).toFixed(0)}" cy="${(rnd() * H * 1.2 - H * 0.1).toFixed(0)}" r="${r.toFixed(2)}" style="animation-duration:${(2.5 + rnd() * 4).toFixed(1)}s;animation-delay:-${(rnd() * 6).toFixed(1)}s"/>`;
  }
  return out + "</g>";
}
function perkTree(k, big = false) {
  const t = k.tree,
    S_ = t.stars,
    W = big ? 960 : 200,
    H = big ? 600 : 120,
    pad = big ? 60 : 9;
  const xs = S_.map((s) => s.x),
    ys = S_.map((s) => s.y);
  const x0 = Math.min(...xs),
    x1 = Math.max(...xs),
    y0 = Math.min(...ys),
    y1 = Math.max(...ys);
  // big view: rows spaced out as in the game menu, by as much as fills the frame (0.8-1.8x, so the shape stays true)
  const fy = !big
    ? 1
    : Math.max(
        0.8,
        Math.min(1.8, (((H - 2 * pad) / (W - 2 * pad)) * Math.max(0.01, x1 - x0)) / Math.max(0.01, y1 - y0)),
      );
  const sc = Math.min(
    (W - 2 * pad) / Math.max(0.01, x1 - x0),
    (H - 2 * pad) / Math.max(0.01, (y1 - y0) * fy),
    big ? 190 : 40,
  );
  // the game's grid runs right to left (column 0 on the right) and bottom to top
  const P = (s) => [W / 2 - (s.x - (x0 + x1) / 2) * sc, H / 2 - (s.y - (y0 + y1) / 2) * sc * fy];
  const parents = S_.map(() => []);
  t.links.forEach(([a, b]) => parents[b].push(a));
  const state = S_.map((s, i) =>
    s.have
      ? s.new
        ? "new"
        : "on"
      : k.value >= (s.levels[0] || 0) && (s.entry || parents[i].some((p) => S_[p].have))
        ? "can"
        : "",
  );
  const lines = t.links
    .map(([a, b], li) => {
      const [ax, ay] = P(S_[a]),
        [bx, by] = P(S_[b]);
      const c = S_[a].have && S_[b].have ? (state[b] === "new" && S_[b].have === 1 ? "new" : "on") : "";
      const xy = `x1="${ax.toFixed(1)}" y1="${ay.toFixed(1)}" x2="${bx.toFixed(1)}" y2="${by.toFixed(1)}"`;
      const d = big ? ` pathLength="1" style="animation-delay:${250 + 45 * li}ms"` : "";
      return (c ? `<line class="ln-glow ${c}" ${xy}${d}/>` : "") + `<line class="ln ${c}" ${xy}${d}/>`;
    })
    .join("");
  const boxes = []; // big view: label boxes placed so far; a name that would overlap one goes above its star
  const stars = S_.map((s, i) => {
    const [x, y] = P(s),
      n = s.levels.length,
      st = state[i];
    const need = s.levels[s.have] || 0;
    const tip = [
      n > 1 ? (s.have ? `${s.name}, rank ${s.have} of ${n}` : `${s.name} (${n} ranks)`) : s.name,
      s.have >= n
        ? s.new
          ? "taken this session"
          : "taken"
        : need
          ? `${s.have ? "next rank" : "needs"} ${k.name} ${need}`
          : "",
      s.new && s.have < n ? "rank taken this session" : "",
    ]
      .filter(Boolean)
      .join(" · ");
    const r =
      (st === "on" || st === "new" ? (n > 1 ? 2.6 + (0.9 * s.have) / n : 3) : st === "can" ? 2.1 : 1.6) * (big ? 2 : 1);
    // the big view names every star (rank as 2/5), with the skill needed underneath when not yet taken
    let label = "";
    if (big) {
      const text = s.name + (n > 1 ? ` ${s.have}/${n}` : ""),
        w = text.length * 6.6 + 8,
        showNeed = !(st === "on" || st === "new" || !need);
      const hit = (b) => boxes.some((o) => b[0] < o[2] && o[0] < b[2] && b[1] < o[3] && o[1] < b[3]);
      const below = [x - w / 2, y + r + 3, x + w / 2, y + r + 33],
        above = [x - w / 2, y - r - 33, x + w / 2, y - r - 3];
      const up = hit(below) && !hit(above);
      boxes.push(up ? above : below);
      const ty = up ? y - r - (showNeed ? 19 : 6) : y + r + 15;
      label =
        `<text class="pl ${st}" x="${x.toFixed(1)}" y="${ty.toFixed(1)}">${esc(text)}</text>` +
        (showNeed ? `<text class="pn" x="${x.toFixed(1)}" y="${(ty + 14).toFixed(1)}">${need}</text>` : "");
    }
    const cx = x.toFixed(1),
      cy = y.toFixed(1),
      lit = st === "on" || st === "new";
    // halo, and a sparkle on taken perks (the small trees skip the halo on the dim ones, to keep them clean)
    const deco =
      (big || st ? `<circle class="halo ${st}" cx="${cx}" cy="${cy}" r="${(r * (lit ? 7 : 5)).toFixed(1)}"/>` : "") +
      (lit
        ? `<path class="spark ${st}" d="M${(x - r * 5).toFixed(1)} ${cy}H${(x + r * 5).toFixed(1)}M${cx} ${(y - r * 5).toFixed(1)}V${(y + r * 5).toFixed(1)}"/>`
        : "");
    return (
      `<g class="pk"${big ? ` style="animation-delay:${80 + 50 * i}ms"` : ""}><title>${esc(tip)}</title>${deco}<circle class="hit" cx="${cx}" cy="${cy}" r="${big ? 14 : 8}"/>` +
      `<circle class="st ${st}" cx="${cx}" cy="${cy}" r="${r.toFixed(1)}"/>${label}</g>`
    );
  }).join("");
  const taken = S_.filter((s) => s.have).length;
  if (big)
    return `<div class="tv-head"><div class="tv-name">${esc(k.name)}</div><div class="tv-lv">${k.value}${k.session > 0 ? GAIN(k.session) : ""}</div>
    <div class="tv-sub">${taken} of ${S_.length} perks · <span class="tv-key on"></span>taken · <span class="tv-key new"></span>this session · <span class="tv-key can"></span>can take now · numbers = skill needed</div></div>
    <svg viewBox="0 0 ${W} ${H}">${tvSky(k.name, W, H)}${lines}${stars}</svg><div class="tv-hint">Click anywhere or press Esc to close</div>`;
  return `<div class="star-sign tree" data-skill="${esc(k.name)}" title="${esc(k.name)} ${k.value}${k.session > 0 ? ` (+${k.session} this session)` : ""} · ${taken} of ${S_.length} perks">
    <svg viewBox="0 0 ${W} ${H}">${lines}${stars}</svg>
    <div class="nm">${esc(k.name)}</div><div class="lv">${k.value}${k.session > 0 ? GAIN(k.session) : ""}</div></div>`;
}
function starSign(k) {
  if (k.tree && k.tree.stars && k.tree.stars.length) return perkTree(k);
  const { pts, edges, order } = constellation(k.name);
  // stars lit = value/100 of the sign. Gains too small to light a whole star still show: the star being worked
  // toward ("grow") turns gold, lit as far as the skill has got towards it, with a dashed gold line leading there.
  const now = (pts.length * Math.min(100, k.value)) / 100;
  const before = (pts.length * Math.min(100, k.value - Math.max(0, k.session))) / 100;
  const lit = Math.floor(now),
    litBefore = Math.floor(before),
    frac = now - lit;
  const rank = new Map(order.map((idx, r) => [idx, r]));
  const state = (idx) => {
    const r = rank.get(idx);
    if (r < litBefore) return "on";
    if (r < lit) return "new";
    if (r === lit && k.session > 0) return "grow";
    return "";
  };
  const lines = edges
    .map(([a, b]) => {
      const sa = state(a),
        sb = state(b);
      const s = !sa || !sb ? "" : sa === "grow" || sb === "grow" ? "grow" : sa === "new" || sb === "new" ? "new" : "on";
      return `<line class="ln ${s}" x1="${pts[a][0].toFixed(1)}" y1="${pts[a][1].toFixed(1)}" x2="${pts[b][0].toFixed(1)}" y2="${pts[b][1].toFixed(1)}"/>`;
    })
    .join("");
  const stars = pts
    .map((p, idx) => {
      const s = state(idx);
      const r = s === "grow" ? 1.8 + 1.4 * frac : s ? 3 : 1.7;
      const op = s === "grow" ? ` style="opacity:${(0.45 + 0.55 * frac).toFixed(2)}"` : "";
      return `<circle class="st ${s}" cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${r.toFixed(1)}"${op}/>`;
    })
    .join("");
  return `<div class="star-sign" title="${esc(k.name)} ${k.value}${k.session > 0 ? ` (+${k.session} this session)` : ""}">
    <svg viewBox="0 0 200 100">${lines}${stars}</svg>
    <div class="nm">${esc(k.name)}</div><div class="lv">${k.value}${k.session > 0 ? GAIN(k.session) : ""}</div></div>`;
}

/* click a perk tree to see it large, every star named (Esc or a click closes it) */
let SKILL_BY_NAME = {};
function openTree(name) {
  const k = SKILL_BY_NAME[name];
  if (!k) return;
  $("#tree-box").innerHTML = perkTree(k, true);
  sfx("skills_enter", 0.5);
  $("#tree-view").classList.remove("hidden");
}
function closeTree() {
  sfx("cancel");
  $("#tree-view").classList.add("hidden");
}
$("#tree-view").addEventListener("click", closeTree);

function renderProgress(p, c) {
  if (!p || !c || !changed("progress", [p, c])) return;
  $("#progress-sub").innerHTML =
    `${GAIN("Gold", (x) => x)} = gained this session, since ${esc(p.session.from)} (${hm(p.session.played)} of play ago) · ${plural(p.session.count, "session")} on record`;
  $("#skills").innerHTML =
    `<svg width="0" height="0" style="position:absolute"><filter id="glow" x="-200%" y="-200%" width="500%" height="500%">
      <feGaussianBlur stdDeviation="2.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
      <radialGradient id="tv-halo-w"><stop offset="0" stop-color="#cfe0ff" stop-opacity=".55"/><stop offset=".35" stop-color="#9db8ff" stop-opacity=".18"/><stop offset="1" stop-color="#9db8ff" stop-opacity="0"/></radialGradient>
      <radialGradient id="tv-halo-g"><stop offset="0" stop-color="#ffe3a3" stop-opacity=".6"/><stop offset=".35" stop-color="#f0c060" stop-opacity=".2"/><stop offset="1" stop-color="#f0c060" stop-opacity="0"/></radialGradient></svg>` +
    p.groups
      .map((g) => `<div class="sky-row-label">The ${esc(g.name)}</div>${g.skills.map(starSign).join("")}`)
      .join("");
  $$(".star-sign").forEach((el) => el.addEventListener("mouseenter", () => sfx("skills_focus", 0.45)));
  SKILL_BY_NAME = Object.fromEntries(p.groups.flatMap((g) => g.skills).map((k) => [k.name, k]));
  $$(".star-sign.tree").forEach((el) => el.addEventListener("click", () => openTree(el.dataset.skill)));
  $("#level-num").textContent = c.level;
  $("#level-meta").innerHTML =
    `${Math.round(c.xp)} / ${Math.round(c.xp_needed)} to level ${c.level + 1}<br>${p.perks.length} perks taken<br>${hm(c.playtime)} played`;
  $("#chart").innerHTML = chart(p.timeline);
  $("#collection").innerHTML =
    p.sets
      .map(
        (s) => `<div class="coll-row"><div class="coll-head"><span class="coll-title">${esc(s.title)}</span>
      <span class="coll-count">${s.have} <small>/ ${s.total}</small></span></div>
      <div class="pips">${Array.from({ length: s.total }, (_, i) => `<span class="pip ${i < s.have ? (i >= s.have - s.new.length ? "new" : "on") : ""}"></span>`).join("")}</div>
      <div class="coll-names">${s.names.map((n) => `<span class="${s.new.includes(n) ? "new" : ""}">${esc(n)}</span>`).join(" · ") || "none yet"}</div></div>`,
      )
      .join("") +
    p.counters
      .map(
        (k) => `<div class="coll-row"><div class="coll-head"><span class="coll-title">${esc(k.label)}</span>
      <span class="coll-count">${num(k.value)}${k.total ? ` <small>/ ${k.total}</small>` : ""}${k.session > 0 ? ` <small>${GAIN(k.session)}</small>` : ""}</span></div>
      ${k.total ? `<div class="meter"><i style="width:${Math.min(100, (100 * k.value) / k.total)}%"></i></div>` : ""}</div>`,
      )
      .join("");
  $("#stats").innerHTML = p.stats
    .map(
      (s) =>
        `<div class="stat"><span>${esc(s.label)}</span><span>${num(s.value)}${s.session > 0 ? ` ${GAIN(s.session, (x) => "+" + num(x))}` : ""}</span></div>`,
    )
    .join("");
  $("#perk-count").textContent = `${p.perks.length} taken`;
  $("#perks").innerHTML = p.perks
    .map(
      ([n, r]) =>
        `<span class="chip ${p.new_perks.includes(n) ? "new" : ""}">${esc(n)}${r > 1 ? ` ${roman(r)}` : ""}</span>`,
    )
    .join("");
}

function chart(tl) {
  if (!tl || tl.length < 2) return `<div class="muted">The chart fills in as saves build up.</div>`;
  const W = 900,
    H = 200,
    L = 34,
    R = 50,
    T = 10,
    B = 28;
  const xs = tl.map((t) => t.playtime / 3600),
    x0 = Math.min(...xs),
    x1 = Math.max(...xs);
  const lv = tl.map((t) => t.level),
    l0 = Math.min(...lv) - 1,
    l1 = Math.max(...lv) + 1;
  const sk = tl.map((t) => t.skills),
    s0 = Math.min(...sk) * 0.97,
    s1 = Math.max(...sk) * 1.01;
  const X = (h) => L + ((W - L - R) * (h - x0)) / Math.max(0.01, x1 - x0);
  const YL = (v) => T + (H - T - B) * (1 - (v - l0) / (l1 - l0));
  const YS = (v) => T + (H - T - B) * (1 - (v - s0) / Math.max(1, s1 - s0));
  const path = (Y, key) => tl.map((t, i) => `${i ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(t[key]).toFixed(1)}`).join("");
  let grid = "";
  for (let v = Math.ceil(l0); v <= l1; v += Math.max(1, Math.round((l1 - l0) / 4)))
    grid += `<line x1="${L}" x2="${W - R}" y1="${YL(v)}" y2="${YL(v)}" stroke="rgba(255,255,255,.07)"/><text x="${L - 8}" y="${YL(v) + 5}" text-anchor="end">${v}</text>`;
  const step = Math.max(1, Math.round((x1 - x0) / 6));
  for (let h = Math.ceil(x0 / step) * step; h <= x1; h += step)
    grid += `<text x="${X(h)}" y="${H - 6}" text-anchor="middle">${h}h</text>`;
  const dots = tl
    .map(
      (t, i) =>
        `<g><circle cx="${X(xs[i])}" cy="${YL(t.level)}" r="3.4" fill="#050505" stroke="#efeadf" stroke-width="1.4"/><title>${esc(t.save)} · level ${t.level} · ${hm(t.playtime)} played</title></g>`,
    )
    .join("");
  return `<svg viewBox="0 0 ${W} ${H}" style="font:15px 'Skyrim Futura';fill:#8d877b">${grid}
    <path d="${path(YS, "skills")}" fill="none" stroke="#d6b97c" stroke-width="1.6" stroke-dasharray="4 4" opacity=".85"/>
    <path d="${path(YL, "level")}" fill="none" stroke="#efeadf" stroke-width="2"/>${dots}
    <text x="${W - R + 8}" y="${YS(sk[sk.length - 1]) + 5}" fill="#d6b97c">${sk[sk.length - 1]}</text></svg>`;
}
