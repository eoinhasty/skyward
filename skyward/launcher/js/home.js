"use strict";
/* ------------------------------------------------------------------ character, hud, home */
// A new game before its first save: Home invites a new game; Progress, Journal, Atlas and Chronicle show their
// .empty-note instead (base.css). Once there is a save, the usual renders fill everything in again.
function renderNoSave(on) {
  if (!changed("nosave", on)) return;
  document.body.classList.toggle("nosave", on);
  $("#save-eyebrow").textContent = on ? "No saves yet" : "Last saved";
  if (!on) return;
  $("#save-location").textContent = "A new journey";
  $("#save-meta").textContent = "Start a new game: Skyward picks up your character from your first save.";
  $("#thumb").removeAttribute("src");
  $("#home-session").textContent = "Your first session appears here once you've played.";
  $("#home-road").textContent = "Your quests appear here once you've saved.";
}

// A newer Skyward on GitHub (app_update.py): a line under the crest that opens its release page.
function renderAppUpdate(u) {
  if (!changed("appUpdate", u)) return;
  const b = $("#app-update");
  b.hidden = !u;
  if (!u) return;
  b.textContent = `Skyward ${u.version} is out`;
  onClick(b, () => showAppUpdate(u));
}
function showAppUpdate(u) {
  overlay(
    `Skyward ${esc(u.version)}`,
    "A newer Skyward is out. Its page has the download and what changed; your settings and backups carry over.",
    [
      ["Open its page", () => (hideOverlay(), api("/api/open", { what: "release" })), true],
      ["Later", hideOverlay],
    ],
  );
}

// The app's notice strip (under the status in its top bar; titlebar.js moves it there): a failed check or else
// the first warning, and a newer Skyward. Each opens what it's about. The browser window has no strip: Home's
// crest line and Preparations say the same.
function renderNotices() {
  const pf = S.preflight || {},
    rows = (pf.counts && pf.results) || [];
  const bad = rows.filter((r) => r[0] === "FAIL"),
    warn = rows.filter((r) => r[0] === "WARN");
  const shown = bad.length ? bad : warn;
  const items = [];
  if (shown.length) {
    const m = shown[0][2];
    const more = shown.length > 1 ? ` · ${shown.length - 1} more` : "";
    items.push([bad.length ? "fail" : "warn", m.charAt(0).toUpperCase() + m.slice(1) + more, () => go("preparations")]);
  }
  const job = S.mod_update_job; // a mod update waiting for the user: first, so it is seen from any page
  if (job && job.running && job.action) items.unshift(["action", job.step, showModUpdates]);
  const ups = updatable().length;
  if (ups) items.push(["news", `${plural(ups, "mod update")} on Nexus`, showModUpdates]);
  if (S.app_update) items.push(["news", `Skyward ${S.app_update.version} is out`, () => showAppUpdate(S.app_update)]);
  if (
    !changed(
      "notices",
      items.map((i) => i.slice(0, 2)),
    )
  )
    return;
  const box = $("#notices");
  box.hidden = !items.length;
  box.replaceChildren(
    ...items.map(([kind, text, fn]) => {
      const b = document.createElement("button");
      b.className = "notice " + kind;
      b.textContent = text;
      b.title = kind === "news" && fn !== showModUpdates ? "See what's new" : "See Preparations";
      onClick(b, fn);
      return b;
    }),
  );
}

// About's "Check for updates": GitHub at once, whatever the daily setting
async function checkForUpdates() {
  overlay("Checking for updates", "Asking GitHub for the newest Skyward...", []);
  const r = await api("/api/app-update", {});
  if (r.update) return showAppUpdate(r.update);
  overlay(
    r.ok ? "Up to date" : "Couldn't check",
    r.ok ? `Skyward ${esc(r.current)} is the newest version.` : esc(r.error || "Something went wrong."),
    [["Close", hideOverlay, true]],
  );
}

function renderCharacter(c) {
  if (!c || !changed("char", c)) return;
  $("#hud-name").textContent = c.name;
  $("#hud-sub").textContent = `${c.race} · ${hm(c.playtime)} played · ${num(c.gold)} gold`;
  $("#hud-level").textContent = c.level;
  $("#hud-xp").style.width = `${Math.min(100, (100 * c.xp) / Math.max(1, c.xp_needed))}%`;
  $("#crest-sub").textContent = `The chronicle of ${c.name.split(" ")[0]}`;
  $("#save-location").textContent = c.location;
  $("#save-meta").innerHTML =
    `<b>${esc(c.save)}</b> &nbsp;·&nbsp; level ${c.level} ${esc(c.race)} &nbsp;·&nbsp; ${hm(c.playtime)} played` +
    `<br>${esc(when(c.saved))}${c.days ? ` &nbsp;·&nbsp; day ${c.days} in Skyrim` : ""}`;
  $("#thumb").src = "/api/thumb.png?" + encodeURIComponent(c.save + c.saved);
  const a = c.attributes;
  $("#attrs").innerHTML = a
    ? ["magicka", "health", "stamina"]
        .map(
          (k) => `<div class="attr ${k}"><span class="lab">${k}</span><span class="num">${a[k]}</span>
      <div class="bar"><i style="width:${((100 * a[k]) / Math.max(1, a.magicka, a.health, a.stamina)).toFixed(1)}%"></i></div></div>`,
        )
        .join("")
    : "";
}

function renderHomeSession(p) {
  if (!p || !changed("homeSession", [p.session, p.groups, p.sets, S.character && S.character.level])) return;
  const s = p.session;
  const gains = p.groups
    .flatMap((g) => g.skills)
    .filter((k) => k.session > 0)
    .sort((a, b) => b.session - a.session);
  const rows = [["Played", `${hm(s.played)} since ${esc(s.from)}`]];
  const lvl = S.character ? S.character.level : null;
  if (lvl && lvl !== s.level_from) rows.push(["Level", `${s.level_from} → ${GAIN(lvl, (x) => x)}`]);
  if (gains.length)
    rows.push([
      "Skills",
      gains
        .slice(0, 4)
        .map((k) => `${esc(k.name)} ${GAIN(k.session)}`)
        .join(", ") + (gains.length > 4 ? ` and ${gains.length - 4} more` : ""),
    ]);
  if (p.new_perks.length) rows.push(["Perks", p.new_perks.map(esc).join(", ")]);
  const found = p.sets.flatMap((x) => x.new);
  if (found.length) rows.push(["Found", found.map(esc).join(", ")]);
  $("#home-session").className = "kv";
  $("#home-session").innerHTML =
    rows.map(([k, v]) => `<div class="k">${k}</div><div>${v}</div>`).join("") +
    (s.played < 60
      ? `<div class="k"></div><div class="muted small">A fresh session - more shows up as you play.</div>`
      : "");
}

function renderHomeRoad(j) {
  const pr = S && S.priorities;
  if (pr && pr.items && pr.items.length) {
    if (!changed("homeRoad", pr)) return;
    $("#home-road").className = "";
    $("#home-road").innerHTML =
      pr.items
        .slice(0, 5)
        .map(
          (q) => `<div class="pick" title="${esc(q.tier)}">
        <div class="pick-name">${esc(q.name)}${q.choice ? ' <span class="choice" title="a choice here locks something out">&#9670;</span>' : ""}</div>
        <div class="pick-note" title="${esc(q.where || "")}">${esc(q.note || q.where)}</div></div>`,
        )
        .join("") +
      `<div class="muted small pick-foot"><span class="ink-link" id="road-file">Quest Priority</span>${pr.updated ? ` &middot; updated ${esc((/(\d{4}-\d\d-\d\d)/.exec(pr.updated) || [])[1] ? new Date(/(\d{4}-\d\d-\d\d)/.exec(pr.updated)[1]).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : pr.updated)}` : ""}
        &middot; <span class="ink-link" id="road-holds">by hold</span></div>`;
    $$("#home-road .pick").forEach((r) => {
      r.onmouseenter = focusSound;
      openOnClick(r, "priority");
    });
    openOnClick("#road-file", "priority");
    $("#road-holds").onclick = () => {
      journalTab = "holds";
      go("journal");
    };
    return;
  }
  if (!j || !changed("homeRoad", j)) return;
  const top = holdIndex(j)
    .filter((h) => h.name !== "Beyond the holds")
    .slice(0, 5);
  $("#home-road").className = "";
  $("#home-road").innerHTML =
    top
      .map(
        (h) =>
          `<div class="road-row" data-hold="${esc(h.name)}"><span>${esc(h.name)}</span><span class="n">${plural(h.quests.length, "quest")}</span></div>`,
      )
      .join("") + `<div class="muted small" style="margin-top:10px">Where your open quest markers point.</div>`;
  $$("#home-road .road-row").forEach((r) => {
    r.onmouseenter = focusSound;
    r.onclick = () => {
      journalTab = "holds";
      journalHold = r.dataset.hold;
      renderJournal(j, true);
      go("journal");
    };
  });
}

/* ------------------------------------------------------------------ preparations */
const CHECK_ORDER = [
  "running",
  "masters",
  "plugins",
  "skse",
  "crashes",
  "save",
  "backup",
  "mods",
  "overwrite",
  "co-saves",
  "disk",
];
/* Mod updates (Preparations): every mod the Nexus check flagged, an Update button where the newer file can be
   installed here (one with the installed file's name), "Update all safe ones" (not new major or test versions)
   and the job's progress, with what the user must do now in large type. */
const UPDATE_FLAG = { major: "new major version", beta: "test version" };
const STATUS_WORD = {
  queued: "waiting",
  download: "waiting for the download",
  ready: "downloaded",
  done: "updated",
  failed: "not updated",
};
const updatable = () => (S.mod_updates || []).filter((m) => m.fileid);
const safeUpdates = () => updatable().filter((m) => !m.flags.length);
function showModUpdates() {
  go("preparations");
  setTimeout(() => $("#mod-updates").scrollIntoView({ behavior: "smooth", block: "start" }), 150);
}
function renderModUpdates() {
  const mods = S.mod_updates || [];
  const job = S.mod_update_job;
  if (!changed("modupd", [mods, job, S.game_running])) return;
  $("#mod-updates").hidden = !mods.length && !job;
  const busy = !!(job && job.running) || S.game_running;
  const safe = safeUpdates();
  const all = $("#upd-all");
  all.hidden = safe.length < 2;
  all.disabled = busy;
  all.textContent = `Update all safe ones (${safe.length})`;
  $("#upd-grid").innerHTML = mods
    .map((m) => {
      const flags = m.flags.map((f) => `<span class="upd-flag">${UPDATE_FLAG[f] || f}</span>`).join("");
      const act = m.fileid
        ? `<button class="ghost upd-one" data-mod="${esc(m.name)}"${busy ? " disabled" : ""}>Update</button>`
        : `<span class="upd-elsewhere" data-tip="Nexus has no newer file with the installed file's name: choose the file in Mod Organizer">In Mod Organizer</span>`;
      return `<div class="upd-name">${esc(m.name)}</div><div class="upd-ver">${esc(m.version)} → ${esc(m.new_version)}</div><div class="upd-flags">${flags}</div><div class="upd-act">${act}</div>`;
    })
    .join("");
  const box = $("#upd-job");
  box.hidden = !job;
  if (job) {
    const each = job.mods.map(
      (m) =>
        `<div class="upd-mod ${m.status}">${esc(m.name)}: ${STATUS_WORD[m.status] || m.status}${m.note ? ` - ${esc(m.note)}` : ""}</div>`,
    );
    const stopBtn = job.running ? `<button class="ghost upd-cancel">Stop waiting</button>` : "";
    box.innerHTML = `<div class="upd-step${job.running && job.action ? " action" : ""}">${esc(job.step)}</div>${each.join("")}${stopBtn}`;
  }
}
function startModUpdate(names) {
  const mods = (S.mod_updates || []).filter((m) => names.includes(m.name));
  const one = names.length === 1;
  const flagged = mods.filter((m) => m.flags.length);
  const warn = flagged.length
    ? `<p class="upd-warn">${flagged
        .map(
          (m) =>
            `<b>${esc(m.name)}</b> ${esc(m.version)} → ${esc(m.new_version)} is a ${m.flags.map((f) => UPDATE_FLAG[f]).join(" and ")}.`,
        )
        .join(
          "<br>",
        )} Read its changes on Nexus first: it may need other mods or patches updated with it, and may not suit a game in progress.</p>`
    : "";
  overlay(
    one ? `Update ${names[0]}` : `Update ${names.length} mods`,
    `${warn}<p>Skyward opens the mod's Nexus page${one ? "" : "s, three at a time"}. Click
     <b>Mod Manager Download</b> there, and Mod Organizer downloads it (it opens by itself if it isn't running).
     Then close Mod Organizer, and Skyward installs the update over the old copy.</p>
     <p>Settings you changed are kept, and the old copy is saved in a backup folder beside the mods (the last
     three for each mod).</p>`,
    [
      [
        "Update",
        async () => {
          hideOverlay();
          const r = await api("/api/mod-update", { names });
          if (!r.ok) return overlay("Update", esc(r.error || "Could not start."), [["Close", hideOverlay, true]]);
          showModUpdates();
        },
        true,
      ],
      ["Cancel", hideOverlay],
    ],
  );
}
$("#mod-updates").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || b.disabled) return;
  sfx("ok", 0.4);
  if (b.classList.contains("upd-one")) startModUpdate([b.dataset.mod]);
  else if (b.id === "upd-all") startModUpdate(safeUpdates().map((m) => m.name));
  else if (b.classList.contains("upd-cancel")) api("/api/mod-update/cancel", {});
});
function renderPreflight(pf, busy) {
  if (!changed("pf", [pf, S.game_running, busy, S.mod_updates, S.mod_update_job])) return;
  const rows = pf.results;
  const done = new Set(rows.map((r) => r[1]));
  const pending = pf.running ? CHECK_ORDER.filter((c) => !done.has(c)) : [];
  $("#checks").innerHTML =
    rows
      .map(
        ([st, name, msg, det]) => `<li class="${st}"><div class="sig"></div><div class="check-name">${esc(name)}</div>
      <div class="check-msg">${esc(msg)}${
        name === "updates" && (S.mod_updates || []).length
          ? "" // listed in Mod updates, below the checks
          : det.length
            ? `<div class="check-details">${det.map(esc).join("\n")}</div>`
            : ""
      }</div></li>`,
      )
      .join("") +
    pending
      .map(
        (n) =>
          `<li class="pending"><div class="sig"></div><div class="check-name">${esc(n)}</div><div class="check-msg">…</div></li>`,
      )
      .join("");
  const c = pf.counts;
  const v = $("#verdict"),
    btn = $("#play"),
    note = $("#play-note"),
    badge = $("#nav-prep"),
    home = $("#home-prep");
  btn.classList.toggle("preparing", !c && !S.game_running);
  $("#play-menu").hidden = !(S.modlist && S.modlist.autoload) || !!S.nosave; // only Start On Save loads a save by itself
  if (S.game_running) {
    btn.disabled = true;
    $("#play-label").textContent = "Skyrim is running";
    note.textContent = "New saves go to the vault every minute while Skyrim runs.";
  } else if (!c) {
    btn.disabled = true;
    $("#play-label").textContent = "Preparing";
    note.textContent = `Checking the setup - ${CHECK_ORDER.filter((x) => done.has(x)).length} of ${CHECK_ORDER.length} done`;
  } else {
    btn.disabled = !!c.FAIL;
    $("#play-label").textContent = c.FAIL ? "Not ready" : S.nosave ? "New game" : "Continue";
    note.textContent = c.FAIL
      ? "A check failed - see Preparations."
      : c.WARN
        ? "Ready, with warnings - see Preparations."
        : "All is in order.";
  }
  $("#play-menu").disabled = btn.disabled;
  if (c) {
    v.className = "verdict " + (c.FAIL ? "fail" : c.WARN ? "warn" : "ok");
    v.textContent = c.FAIL ? "Not ready to set out" : c.WARN ? "Ready, with warnings" : "All is in order";
    badge.className = "badge " + (c.FAIL ? "fail" : c.WARN ? "warn" : "");
    badge.textContent = c.FAIL ? ` ${c.FAIL}!` : c.WARN ? ` ${c.WARN}` : "";
    const ups = updatable().length; // mod updates get a line of their own, which opens Mod updates
    const notable = rows.filter((r) => r[0] !== "OK" && r[1] !== "running" && !(ups && r[1] === "updates"));
    home.className = "";
    home.innerHTML =
      `<div class="kv"><div class="k">Failed</div><div>${c.FAIL}</div><div class="k">Warnings</div><div>${c.WARN}</div><div class="k">Notes</div><div>${c.INFO}</div></div>` +
      (ups
        ? `<button class="ghost home-upd" onclick="showModUpdates()">${plural(ups, "mod update")} ready on Nexus</button>`
        : "") +
      (notable.length
        ? `<div class="muted small prep-notes" style="margin-top:12px" title="See the details in Preparations" onclick="go('preparations')">${notable
            .slice(0, 3)
            .map((r) => esc(r[2].charAt(0).toUpperCase() + r[2].slice(1)))
            .join("<br>")}</div>`
        : "");
  } else {
    v.className = "verdict";
    v.textContent = pf.running ? "Preparing..." : "";
  }
}
