r"""Skyrim launcher: a local web app in a frameless Edge window (desktop shortcut "Play Skyrim").

Run from the repository folder:  pythonw -m skyward.launcher [--no-window] [--dry-launch] [--demo] [--port=N] [--prewarm] [--version]
  --dry-launch: never start the game, use settings.dry.json, skip the file-cache prewarm unless --prewarm
  --demo: an invented character and world instead of your saves and game files (demo.py); implies --dry-launch
Serves this folder on http://127.0.0.1:47321 and a small JSON API backed by the save tools:
  GET  /api/state      everything loaded so far (character, progress, chronicle, preflight, journal, backups)
  GET  /api/thumb.png  the newest save's own screenshot (the one the in-game load menu shows)
  POST /api/launch     start Skyrim through MO2 (SKSE, Default profile); {"force": true} skips the warning gate
  POST /api/reload     re-read the newest save and run the checks again
  POST /api/backup     back up new saves now
  POST /api/open       {"what": "backups" | "diary" | "saves"} opens it in Explorer
  POST /api/ping       heartbeat; the server exits ~8 s after the window stops pinging
  POST /api/quit       close the window and the server
  POST /api/hide       close the window but keep watching the game (after a launch)
  GET  /api/running    {"watching", "game_running"}: the resting page's heartbeat while the game runs
  GET  /api/shot?n=NAME&w=PX   one of your screenshots, scaled (thumbnails cached in saves_report/thumbs)
  GET  /api/settings   the launcher settings (settings.json next to this file, defaults filled in)
  POST /api/settings   {"key": value, ...} changes some of them; {"reset": true} restores the defaults
Second start while one runs: just opens another window on the running server.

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
from . import api, demo, desktop, game, loading  # noqa: E402
from .appstate import PORT  # noqa: E402
from .server_data import LogHandler, log  # noqa: E402


def main():
    url = "http://127.0.0.1:%d/" % PORT
    try:
        server = api.Server(("127.0.0.1", PORT), api.Handler)
    except OSError:  # already running: just open another window on it (never when asked for no window)
        if "--no-window" not in sys.argv:
            desktop.open_window(url)
        return
    log("launcher started" + (" (demo)" if demo.ON else ""))
    handler = LogHandler()
    handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    logging.getLogger("skyward").addHandler(handler)
    if demo.ON:  # nothing to read or build: demo.py answers for the saves and the game files
        pass
    elif not os.path.exists(os.path.join(HERE, "assets", "game", "sfx", "theme.ogg")):
        try:  # fonts and sounds come from the player's own game files; rebuild them if missing
            from . import build_assets

            build_assets.main()
        except Exception:
            log("asset build failed: " + traceback.format_exc())
    elif not os.path.exists(os.path.join(HERE, "assets", "game", "map", "markers", "4.svg")):
        try:  # the atlas came later: build just the map and its markers
            from . import build_assets

            build_assets.world_map()
            build_assets.map_markers()
        except Exception:
            log("map build failed: " + traceback.format_exc())
    if "--dry-launch" not in sys.argv and not paths.is_running("SkyrimSE.exe"):
        from ..launch import start_on_save

        if start_on_save.restore():  # a main-menu launch whose launcher closed before it could
            log("Start On Save put back (left from an earlier main-menu launch)")
    if not demo.ON:
        loading.start_loading()
        threading.Thread(target=game.keeper, daemon=True).start()
    if ("--dry-launch" not in sys.argv or "--prewarm" in sys.argv) and not paths.is_running("SkyrimSE.exe"):
        # read the game's archives into Windows' file cache: first launch after a restart ~20 s faster
        from ..launch import prewarm

        threading.Thread(target=lambda: prewarm.warm(log=log), daemon=True).start()
    if "--no-window" not in sys.argv:
        desktop.edge_proc[0] = desktop.open_window(url)
        desktop.last_ping[0] = time.time() + 20  # give the window time to come up
        threading.Thread(target=desktop.watchdog, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
