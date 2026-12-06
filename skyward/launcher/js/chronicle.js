"use strict";
/* ------------------------------------------------------------------ chronicle */
let chronSel = 0;
function renderChronicle(ch, force) {
  if (!ch || (!changed("chron", [ch, chronSel]) && !force)) return;
  $("#session-list").innerHTML = ch
    .map(
      (e, i) =>
        `<li data-i="${i}" class="${i === chronSel ? "active" : ""}"><span>Session ${e.n}<span class="sub">${esc(when(e.started))}</span></span><span class="n">${e.first ? "" : hm(e.played)}</span></li>`,
    )
    .join("");
  $$("#session-list li").forEach((li) => {
    li.onmouseenter = () => sfx("quest_focus", 0.45);
    li.onclick = () => {
      chronSel = +li.dataset.i;
      sfx("prevnext", 0.5);
      renderChronicle(ch, true);
    };
  });
  const e = ch[chronSel];
  if (!e) {
    $("#chronicle-right").innerHTML = "";
    return;
  }
  let html = `<h3>Session ${e.n}</h3><div class="entry-meta">${esc(when(e.started))} — ended at ${esc(e.save)} in ${esc(e.location)}</div>`;
  if (e.first) {
    html += `<p>The oldest save on record: level ${e.level}, ${hm(e.played)} into the journey, in ${esc(e.location)}.</p>`;
  } else {
    html += `<div class="entry-kv">${(e.summary || []).map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v).replace(/-&gt;/g, "→")}</div>`).join("")}</div>`;
    html += snapsHtml(e.shots, "Pictures");
    for (const sec of e.sections || []) {
      const items = sec.title.startsWith("ITEMS");
      html +=
        `<div class="entry-sec"><h4>${esc(
          sec.title
            .replace(/^ITEMS GAINED/, "Gained")
            .toLowerCase()
            .replace(/^\w/, (x) => x.toUpperCase()),
        )}</h4>` +
        (items
          ? `<div class="entry-items">${sec.rows.map(([, t]) => `<div>${esc(t)}</div>`).join("")}</div>`
          : sec.rows
              .map(
                ([d, t]) =>
                  `<div class="r${Math.min(3, d)}${/:$/.test(t) ? " sub" : ""}">${esc(clean(t)).replace(/-&gt;/g, "→")}</div>`,
              )
              .join("")) +
        `</div>`;
    }
  }
  if (e.first) html += snapsHtml(e.shots, "Pictures");
  $("#chronicle-right").innerHTML = html + `<div class="ink-flourish">◇ ◇ ◇</div>`;
  bindSnaps($("#chronicle-right"), e.shots);
}
openOnClick("#open-diary", "diary");

/* ------------------------------------------------------------------ pictures (chronicle + recap) */
function snapsHtml(shots, title) {
  if (!shots || !shots.length) return "";
  const tilt = (i) => ((hash(shots[i]) % 7) - 3) * 0.6;
  return `<div class="entry-sec"><h4>${esc(title)} <span class="h2-note">${shots.length}</span></h4><div class="snaps">${shots
    .map(
      (n, i) =>
        `<img loading="lazy" style="--r:${tilt(i)}deg" src="/api/shot?n=${encodeURIComponent(n)}&w=360" data-i="${i}" alt="">`,
    )
    .join("")}</div></div>`;
}
function bindSnaps(root, shots) {
  $$(".snaps img", root).forEach((im) => {
    im.onclick = () => openLightbox(shots, +im.dataset.i);
  });
}
let LB = { list: [], i: 0 };
function shotTime(n) {
  const m = /CS_(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)/.exec(n);
  return m ? when(`${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}`) : n;
}
function openLightbox(list, i) {
  LB = { list, i };
  sfx("book_open", 0.4);
  showLightbox();
  $("#lightbox").classList.remove("hidden");
}
function showLightbox() {
  const n = LB.list[LB.i];
  $("#lightbox-img").src = `/api/shot?n=${encodeURIComponent(n)}&w=1600`;
  $("#lightbox-cap").textContent = `${shotTime(n)}   ·   ${LB.i + 1} of ${LB.list.length}`;
}
function stepLightbox(d) {
  LB.i = (LB.i + d + LB.list.length) % LB.list.length;
  sfx("prevnext", 0.45);
  showLightbox();
}
function closeLightbox() {
  sfx("book_close", 0.4);
  $("#lightbox").classList.add("hidden");
}
$("#lightbox").addEventListener("click", (e) => {
  if (e.target.id === "lightbox") closeLightbox();
});
$("#lightbox-prev").onclick = () => stepLightbox(-1);
$("#lightbox-next").onclick = () => stepLightbox(1);
