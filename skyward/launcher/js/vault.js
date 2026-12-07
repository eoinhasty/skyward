"use strict";
/* ------------------------------------------------------------------ vault */
function renderVault(b) {
  if (!b || !changed("vault", b)) return;
  $("#vault-sub").textContent =
    `${plural(b.count, "save")} kept safe on another drive (${(b.size / 1048576).toFixed(0)} MB). Everything from the last ${b.keep_days} days, then one per day.`;
  $("#vault-table").innerHTML =
    `<tr><th>Save</th><th>Saved</th><th class="r">Size</th><th></th></tr>` +
    b.saves
      .map(
        (s, i) =>
          `<tr class="${/^Save\d/.test(s.name) ? "hard" : ""}${s.missing?.length ? " risky" : ""}"><td>${esc(s.name)}` +
          (s.missing?.length
            ? ` <span class="gone" data-tip="${esc(s.missing.join(", "))}">${plural(s.missing.length, "plugin")} gone</span>`
            : "") +
          `</td><td>${esc(when(s.time))}</td><td class="r">${(s.size / 1048576).toFixed(1)} MB</td>` +
          `<td class="r acts"><button class="ghost mini" data-i="${i}">Restore</button><button class="ghost mini" data-i="${i}" data-play="1">Restore &amp; play</button></td></tr>`,
      )
      .join("");
  $$("#vault-table button").forEach((btn) => {
    btn.onmouseenter = focusSound;
    btn.onclick = () => {
      sfx("ok", 0.4);
      askRestore(b.saves[+btn.dataset.i], !!btn.dataset.play);
    };
  });
}
function askRestore(s, andPlay) {
  if (S && S.game_running) return overlay("Vault", "Close Skyrim first, then restore.", [["Close", hideOverlay, true]]);
  const gone = s.missing || [],
    label = andPlay ? "Restore and play" : "Restore";
  overlay(
    label,
    `<b>${esc(s.name)}</b><br>saved ${esc(when(s.time))}<br><br>` +
      (gone.length
        ? `<span class="gone">This save uses ${plural(gone.length, "plugin")} that won't load now:</span> ` +
          `${esc(gone.slice(0, 8).join(", "))}${gone.length > 8 ? ` and ${gone.length - 8} more` : ""}. ` +
          "Anything in the save from them would be dropped. Turn them back on first, or restore anyway.<br><br>"
        : "") +
      "It goes back into the save folder as your newest save. Your current saves are backed up first and none of them is replaced.",
    [
      [gone.length ? label + " anyway" : label, () => doRestore(s, andPlay), true],
      ["Cancel", hideOverlay],
    ],
  );
}
async function doRestore(s, andPlay) {
  overlay("Vault", "Restoring...", []);
  const before = S && S.checks_at;
  const r = await api("/api/restore", { file: s.file });
  if (!r.ok) return overlay("Vault", esc(r.error || "Something went wrong."), [["Close", hideOverlay, true]]);
  hideOverlay();
  go("continue");
  poll();
  if (!andPlay) return;
  // wait for fresh checks on the restored save (a test run changes nothing), then set out as Continue would
  const wait = setInterval(() => {
    if (S && !S.busy && S.preflight.counts && (r.dry || S.checks_at !== before)) {
      clearInterval(wait);
      play();
    }
  }, 400);
}
function renderModlist(m) {
  if (!m || !changed("modlist", m)) return;
  $("#open-mo2").hidden = !!m.plain;
  if (m.plain) {
    $("#home-mods").innerHTML =
      `<div class="kv" style="margin-top:12px"><div class="k">Plugins</div><div>${m.plugins} active</div></div>`;
    return;
  }
  $("#home-mods").innerHTML =
    `<div class="kv" style="margin-top:12px"><div class="k">Mods</div><div>${m.mods} active</div>` +
    (m.newest ? `<div class="k">Newest</div><div>${esc(m.newest)} · ${esc(when(m.newest_at))}</div>` : "") +
    "</div>";
}
onClick("#backup-now", async () => {
  const r = await api("/api/backup", {});
  overlay("Vault", r.ok ? `${plural(r.copied, "new save")} backed up.` : esc(r.error), [["Close", hideOverlay, true]]);
  poll();
});
openOnClick("#open-backups", "backups");
openOnClick("#open-saves", "saves");
onClick("#open-mo2", async () => {
  const r = await api("/api/open", { what: "mo2" });
  if (!r.ok) overlay("Mod Organizer", esc(r.error || "Could not open it."), [["Close", hideOverlay, true]]);
});
onClick("#rerun", async () => {
  await api("/api/reload", {});
  poll();
});
$$(".ghost").forEach((b) => b.addEventListener("mouseenter", focusSound));
