"use strict";
/* ------------------------------------------------------------------ journal */
let journalTab = "holds",
  journalHold = null;
function holdIndex(j) {
  const m = new Map();
  for (const q of j.quests)
    for (const o of q.objectives)
      for (const w of o.where) {
        if (!m.has(w.hold)) m.set(w.hold, new Map());
        const qs = m.get(w.hold);
        if (!qs.has(q.name + q.mod)) qs.set(q.name + q.mod, { ...q, objectives: [] });
        qs.get(q.name + q.mod).objectives.push({ text: o.text, places: w.places });
      }
  return [...m.entries()]
    .map(([name, qs]) => ({ name, quests: [...qs.values()] }))
    .sort(
      (a, b) =>
        (a.name === "Beyond the holds") - (b.name === "Beyond the holds") ||
        b.quests.length - a.quests.length ||
        a.name.localeCompare(b.name),
    );
}
function renderJournal(j, force) {
  if (!j || (!changed("journal", [j, journalTab, journalHold]) && !force)) return;
  const holds = holdIndex(j);
  const unplaced = j.quests
    .map((q) => ({ ...q, objectives: q.objectives.filter((o) => !o.where.length) }))
    .filter((q) => q.objectives.length);
  $("#journal-sub").textContent = `${plural(j.quests.length, "open quest")}`;
  $$("#journal-tabs button").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === journalTab);
    b.onclick = () => {
      journalTab = b.dataset.tab;
      sfx("prevnext", 0.5);
      renderJournal(j, true);
    };
  });
  const list = $("#hold-list"),
    right = $("#journal-right");
  const quest = (
    q,
  ) => `<div class="quest"><div><span class="quest-name">${esc(q.name)}</span><span class="quest-cat">${esc(q.category)}</span></div>
    ${q.objectives.map((o) => `<div class="obj">${esc(clean(o.text))}${o.places && o.places.length ? ` <span class="place">— ${o.places.map(esc).join(", ")}</span>` : ""}</div>`).join("")}</div>`;
  if (journalTab === "holds") {
    if (!journalHold || !holds.find((h) => h.name === journalHold)) journalHold = holds.length ? holds[0].name : null;
    list.innerHTML = holds
      .map(
        (h) =>
          `<li data-hold="${esc(h.name)}" class="${h.name === journalHold ? "active" : ""}"><span>${esc(h.name)}</span><span class="n">${h.quests.length}</span></li>`,
      )
      .join("");
    $$("li", list).forEach((li) => {
      li.onmouseenter = () => sfx("quest_focus", 0.45);
      li.onclick = () => {
        journalHold = li.dataset.hold;
        renderJournal(j, true);
      };
    });
    const h = holds.find((x) => x.name === journalHold);
    right.innerHTML = h
      ? `<h3>${esc(h.name)}</h3><div class="lede">${plural(h.quests.length, "quest")} lead${h.quests.length === 1 ? "s" : ""} here.</div>${h.quests.map(quest).join("")}`
      : `<div class="lede">No open quests.</div>`;
  } else if (journalTab === "unplaced") {
    list.innerHTML = `<li class="active"><span>No marker to place</span><span class="n">${unplaced.length}</span></li>`;
    right.innerHTML = `<h3>Unplaced</h3><div class="lede">Their marker sits on a carried item, someone who wanders, or nowhere yet.</div>${unplaced.map(quest).join("")}`;
  } else {
    const groups = new Map();
    for (const s of j.stale) {
      const k = s.or_longer ? "Untouched since the oldest save on record" : `No progress in ${s.sessions} sessions`;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(s);
    }
    list.innerHTML =
      [...groups.entries()]
        .map(
          ([k, v]) =>
            `<li class="active"><span>${esc(k)}<span class="sub">${hm(v[0].played)}${v[0].or_longer ? "+" : ""} played</span></span><span class="n">${v.length}</span></li>`,
        )
        .join("") || `<li><span>Nothing long untouched</span></li>`;
    right.innerHTML =
      j.sessions <= j.stale_min
        ? `<h3>Long untouched</h3><div class="lede">This fills in once ${j.stale_min + 1} sessions are on record.</div>`
        : `<h3>Long untouched</h3><div class="lede">Open quests whose objectives haven't moved for ${j.stale_min} or more sessions.</div>` +
          [...groups.entries()]
            .map(
              ([k, v]) =>
                `<div class="entry-sec"><h4>${esc(k)}</h4><div>${[...new Set(v.map((s) => s.name))].map(esc).join(" · ")}</div></div>`,
            )
            .join("<div class='ink-flourish'>◇ ◇ ◇</div>");
  }
}
