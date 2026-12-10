r"""Skyrim launcher: a local web app in a frameless Edge window (desktop shortcut "Play Skyrim").

Run from the repository folder:  pythonw -m skyward.launcher [--no-window] [--dry-launch] [--demo] [--setup] [--port=N] [--prewarm] [--version]
  --dry-launch: never start the game, use settings.dry.json, skip the file-cache prewarm unless --prewarm
  --demo: an invented character and world instead of your saves and game files (demo.py); implies --dry-launch
  --setup: the first-run setup page (setup.py), as when paths.json is missing or its folders are gone
  --reopened, --edge-pid=N: used by the setup's restart to take over the window already open
  --shell: started by the Skyward app (src-tauri), whose window it is; see desktop.tell_app
Serves this folder on http://127.0.0.1:47321 and a small JSON API backed by the save tools:
  GET  /api/state      everything loaded so far (character, progress, chronicle, preflight, journal, backups)
  GET  /api/thumb.png  the newest save's own screenshot (the one the in-game load menu shows)
  POST /api/launch     start Skyrim through MO2 (SKSE, Default profile); {"force": true} skips the warning gate
  POST /api/reload     re-read the newest save and run the checks again
  POST /api/backup     back up new saves now
  POST /api/open       {"what": "backups" | "diary" | "saves"} opens it in Explorer
  POST /api/ping       heartbeat; the server exits ~8 s after the window stops pinging
  POST /api/quit       close the window and the server
  POST /api/mod-update  {"names": [...]}: update those mods from Nexus (Preparations' Update buttons)
  POST /api/mod-update/cancel  stop waiting for downloads or for Mod Organizer to close
  POST /api/hide       close the window but keep watching the game (after a launch)
  POST /api/show       a second start: bring the window to the front, or open it if there is none
  GET  /api/running    {"watching", "game_running"}: the resting page's heartbeat while the game runs
  GET  /api/shot?n=NAME&w=PX   one of your screenshots, scaled (thumbnails cached in %LOCALAPPDATA%\Skyward\thumbs)
  GET  /api/setup      the folders set now and every candidate found (setup.html)
  POST /api/setup/check  {"mo2", "game", "profile", "backups"}: what's wrong with them, the profiles, the save folder
  POST /api/setup      the same, saved to paths.json; the server restarts on the same port
  POST /api/pick-folder  {"start", "title"}: Windows' folder dialog -> {"path"} (never with --no-window)
  GET  /api/settings   the launcher settings (settings.json next to this file, defaults filled in)
  POST /api/settings   {"key": value, ...} changes some of them; {"reset": true} restores the defaults
Second start while one runs: brings its window to the front (one window, never two).

This file only starts things. appstate.py holds the shared state, settings.py the settings, loading.py reads
everything, game.py launches and watches the game, restore.py restores from the vault, desktop.py is the
window and the desktop, api.py the HTTP routes."""

import logging
import os
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if sys.stdout is None or sys.stderr is None:  # pythonw: no console (before anything else can print)
    sys.stdout = sys.stderr = open(os.devnull, "w")
if "--version" in sys.argv:
    from .. import __version__

    print("skyward " + __version__)
    sys.exit(0)
if "--demo" in sys.argv and "--dry-launch" not in sys.argv:  # before settings.py picks its file
    sys.argv.append("--dry-launch")

from .. import paths  # noqa: E402
from . import api, appstate, demo, desktop, game, loading, setup  # noqa: E402
from .appstate import PORT  # noqa: E402
from .server_data import LogHandler, log, move_caches  # noqa: E402


def bind():
    """The server on our port; None if another launcher has it. After a setup restart (--reopened) the old
    server may still be letting go of the port, so keep trying for a while."""
    until = time.time() + (15 if "--reopened" in sys.argv else 0)
    while True:
        try:
            return api.Server(("127.0.0.1", PORT), api.Handler)
        except OSError:
            if time.time() > until:
                return None
            time.sleep(0.25)


def main():
    url = "http://127.0.0.1:%d/" % PORT
    server = bind()
    if server is None:  # already running: bring its window forward (never when asked for no window)
        if "--no-window" not in sys.argv and "--reopened" not in sys.argv:
            show_running(url)
        return
    setup.ON = setup.ON or (not demo.ON and not paths.configured())
    if "--dry-launch" not in sys.argv:  # a test run never moves the player's files
        try:
            move_caches()  # the log and thumbnails, from the reports folder (before 0.5.2) to %LOCALAPPDATA%
        except OSError:
            pass  # the log may be held open by a launcher closing; it moves next time
    log(
        "launcher started"
        + (" (demo)" if demo.ON else " (setup)" if setup.ON else "")
        + (" in the app" if desktop.SHELL else "")
    )
    if desktop.SHELL:
        threading.Thread(target=desktop.watch_app, daemon=True).start()
    handler = LogHandler()
    handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    logging.getLogger("skyward").addHandler(handler)
    if setup.ON:  # the folders come first: nothing to read, build or watch until they're set
        if desktop.windowed():
            start_window(url)
        server.serve_forever()
        return
    try:
        paths.move_old_assets()  # built art beside the code (before 0.4.0) goes to %LOCALAPPDATA%\Skyward
    except OSError:
        log("could not move the built art: " + traceback.format_exc())
    if demo.ON:  # nothing to read or build: demo.py answers for the saves and the game files
        pass
    elif not os.path.exists(os.path.join(paths.ASSETS, "game", "sfx", "theme.ogg")):
        try:  # fonts and sounds come from the player's own game files; rebuild them if missing
            from . import build_assets

            build_assets.main()
        except Exception:
            log("asset build failed: " + traceback.format_exc())
    elif not all(
        os.path.exists(os.path.join(paths.ASSETS, "game", "map", f)) for f in ("tamriel.jpg", "markers/4.svg")
    ):
        try:  # the atlas came later, and before 0.8.0 it needed xLODGen: build just the map and its markers
            from . import build_assets

            build_assets.world_map()
            build_assets.map_markers()
        except Exception:
            log("map build failed: " + traceback.format_exc())
    elif not os.path.exists(os.path.join(paths.ASSETS, "emblem.png")):
        try:  # the emblem came later still
            from . import build_assets

            build_assets.emblem()
        except Exception:
            log("emblem build failed: " + traceback.format_exc())
    if "--dry-launch" not in sys.argv and not paths.is_running("SkyrimSE.exe"):
        from ..launch import start_on_save

        if start_on_save.restore():  # a main-menu launch whose launcher closed before it could
            log("Start On Save put back (left from an earlier main-menu launch)")
    if not demo.ON:
        loading.start_loading()
        threading.Thread(target=game.keeper, daemon=True).start()
    if ("--dry-launch" not in sys.argv or "--prewarm" in sys.argv) and not paths.is_running("SkyrimSE.exe"):
        # read the game's archives into Windows' file cache: first launch after a restart ~20 s faster. Once the
        # window has its page (or after 30 s): reading 20-odd GB at once slowed the server enough to lose files.
        from ..launch import prewarm

        def warm_later():
            appstate.page_ready.wait(30)
            time.sleep(2)
            prewarm.warm(log=log)

        threading.Thread(target=warm_later, daemon=True).start()
    if desktop.windowed():
        start_window(url)
    server.serve_forever()


def show_running(url):
    """Ask the launcher already running to show its one window. This start came from the player, so it may hand
    over the right to come to the front. A launcher too old to know the request gets a window opened on it."""
    import ctypes
    import json
    import urllib.request

    ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    try:
        req = urllib.request.Request(url + "api/show", data=b"{}", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            if json.load(r).get("shown"):
                return
    except (OSError, ValueError):
        pass
    desktop.open_window(url)


def start_window(url):
    """Open the window, or after a setup restart take over the one already open; then watch its heartbeat."""
    if desktop.SHELL:
        desktop.edge_proc[0] = desktop.open_window(url)
    elif "--reopened" in sys.argv:
        pid = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--edge-pid=")), "")
        desktop.edge_proc[0] = desktop.Adopted(int(pid)) if pid.isdigit() else None
    else:
        desktop.edge_proc[0] = desktop.open_window(url)
    desktop.last_ping[0] = time.time() + 20  # give the window time to come up
    threading.Thread(target=desktop.watchdog, daemon=True).start()


if __name__ == "__main__":
    main()
