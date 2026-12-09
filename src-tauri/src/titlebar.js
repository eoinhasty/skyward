/* The Skyward app's own top bar (src-tauri), whose window has no Windows title bar: the name and the Mod
   Organizer profile on the left, the launcher's status in the middle, and the window's buttons on the right.
   The bar drags the window (double-click maximises; Windows' snapping works), and the window's edges resize
   it. main.rs puts it into every page the window shows, the blank one included, before the page's own
   scripts: it never depends on the launcher's files arriving. The launcher's pages know nothing of it. */
{
  const titlebar = () => {
    if (document.getElementById("titlebar") || window.top !== window) return;
    const tauri = window.__TAURI__;
    if (!tauri || !tauri.window) return;
    const win = tauri.window.getCurrentWindow();

    const style = document.createElement("style");
    style.textContent = `
    #titlebar {
      position: fixed; left: 0; right: 0; top: 0; height: 34px; z-index: 2000;
      display: grid; grid-template-columns: 1fr auto 1fr; align-items: center;
      background: linear-gradient(180deg, rgba(0, 0, 0, 0.55), rgba(0, 0, 0, 0));
      font-family: var(--ui, "Bahnschrift", sans-serif); font-weight: 300; color: var(--ink-dim, #a6a194);
      user-select: none; text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9);
    }
    #titlebar .tb-mark { padding-left: 16px; font-size: 12px; letter-spacing: 0.32em; text-transform: uppercase; white-space: nowrap; overflow: hidden; }
    #titlebar .tb-profile { margin-left: 14px; letter-spacing: 0.12em; text-transform: none; color: var(--ink-faint, #6e6a62); }
    #titlebar .tb-profile:not(:empty)::before { content: "\\25C7"; margin-right: 10px; font-size: 10px; }
    #titlebar .tb-middle { display: flex; justify-content: center; position: relative; }
    #titlebar .tb-middle .notices { position: absolute; top: calc(100% + 4px); left: 50%; transform: translateX(-50%); }
    #titlebar .tb-middle .status { font-size: 13px; }
    #titlebar .tb-buttons { display: flex; justify-content: flex-end; height: 100%; }
    #titlebar .tb-buttons button {
      width: 46px; height: 100%; display: grid; place-items: center; padding: 0;
      color: var(--ink-dim, #a6a194); background: transparent; border: 0; cursor: default;
      transition: background 0.15s ease, color 0.15s ease;
    }
    #titlebar .tb-buttons button:hover { color: var(--ink, #e9e5da); background: rgba(233, 229, 218, 0.1); }
    #titlebar .tb-buttons #tb-close:hover { color: #fff; background: rgba(196, 64, 48, 0.85); }
    #titlebar svg { width: 10px; height: 10px; stroke: currentColor; stroke-width: 1; fill: none; shape-rendering: crispEdges; }
    #titlebar .tb-restore { display: none; }
    #titlebar.maximised .tb-restore { display: inline; }
    #titlebar.maximised .tb-maximise { display: none; }
    #titlebar .tb-mark, #titlebar .tb-middle { transition: opacity 1.6s ease 0.2s; }
    body.intro-on #titlebar .tb-mark, body.intro-on #titlebar .tb-middle { opacity: 0; } /* with the menu */
  `;
    document.head.appendChild(style);

    const bar = document.createElement("div");
    bar.id = "titlebar";
    bar.setAttribute("data-tauri-drag-region", "deep"); // anywhere but the buttons
    bar.innerHTML = `
    <div class="tb-mark">Skyward<span class="tb-profile" id="tb-profile"></span></div>
    <div class="tb-middle" id="tb-middle"></div>
    <div class="tb-buttons">
      <button id="tb-min" title="Minimise" aria-label="Minimise"><svg viewBox="0 0 10 10"><path d="M0 5.5h10"/></svg></button>
      <button id="tb-max" title="Maximise" aria-label="Maximise">
        <svg class="tb-maximise" viewBox="0 0 10 10"><rect x="0.5" y="0.5" width="9" height="9"/></svg>
        <svg class="tb-restore" viewBox="0 0 10 10"><rect x="0.5" y="2.5" width="7" height="7"/><path d="M2.5 2.5v-2h7v7h-2"/></svg>
      </button>
      <button id="tb-close" title="Close" aria-label="Close"><svg viewBox="0 0 10 10"><path d="M0 0l10 10M10 0L0 10"/></svg></button>
    </div>`;
    document.body.appendChild(bar);
    document.body.classList.add("in-app");

    // the buttons' clicks are the window's, never the page's (the intro, the menu sounds)
    bar.querySelector(".tb-buttons").addEventListener("pointerdown", (e) => e.stopPropagation());
    bar.querySelector("#tb-min").addEventListener("click", () => win.minimize());
    bar.querySelector("#tb-max").addEventListener("click", () => win.toggleMaximize());
    bar.querySelector("#tb-close").addEventListener("click", () => win.close()); // the app asks the launcher

    const maximised = async () => {
      const on = await win.isMaximized();
      bar.classList.toggle("maximised", on);
      bar.querySelector("#tb-max").title = on ? "Restore" : "Maximise";
    };
    window.addEventListener("resize", maximised);
    maximised();

    // the launcher's status line and notice strip move up here, where the app shows them
    for (const id of ["status", "notices"]) {
      const el = document.getElementById(id);
      if (el) bar.querySelector("#tb-middle").appendChild(el);
    }

    fetch("/api/settings")
      .then((r) => r.json())
      .then((s) => {
        if (!(s.hidden || []).includes("profile") && s.settings && s.settings.profile)
          bar.querySelector("#tb-profile").textContent = s.settings.profile;
      })
      .catch(() => {}); // the blank page has no launcher to ask
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", titlebar);
  else titlebar();
}
