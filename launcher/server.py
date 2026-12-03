r"""Skyrim launcher: a local web app in a frameless Edge window (desktop shortcut "Play Skyrim").

Run:  pythonw -I launcher\server.py [--no-window] [--dry-launch] [--port=N] [--prewarm]   (--dry-launch: never start the game, use settings.dry.json, skip the file-cache prewarm unless --prewarm)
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
  GET  /api/shot?n=NAME&w=PX   one of your screenshots, scaled (thumbnails cached in saves_report/thumbs)
  GET  /api/settings   the launcher settings (settings.json next to this file, defaults filled in)
  POST /api/settings   {"key": value, ...} changes some of them; {"reset": true} restores the defaults
Second start while one runs: just opens another window on the running server.

This file only starts things. appstate.py holds the shared state, settings.py the settings, loading.py reads
everything, game.py launches and watches the game, restore.py restores from the vault, desktop.py is the
window and the desktop, api.py the HTTP routes."""

import os
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)  # the launcher's own modules (python -I leaves the script's own folder off the path)
if sys.stdout is None or sys.stderr is None:  # pythonw: no console
    sys.stdout = sys.stderr = open(os.devnull, "w")

import paths  # noqa: E402  (first: it puts the tools subfolders on the path)

import api  # noqa: E402
import desktop  # noqa: E402
import game  # noqa: E402
import loading  # noqa: E402
from appstate import PORT  # noqa: E402
from server_data import log  # noqa: E402


def main():
    url = "http://127.0.0.1:%d/" % PORT
    try:
        server = api.Server(("127.0.0.1", PORT), api.Handler)
    except OSError:  # already running: just open another window on it (never when asked for no window)
        if "--no-window" not in sys.argv:
            desktop.open_window(url)
        return
    log("launcher started")
    if not os.path.exists(os.path.join(HERE, "assets", "game", "sfx", "theme.ogg")):
        try:  # fonts and sounds come from the player's own game files; rebuild them if missing
            import build_assets

            build_assets.main()
        except Exception:
            log("asset build failed: " + traceback.format_exc())
    elif not os.path.exists(os.path.join(HERE, "assets", "game", "map", "markers", "4.svg")):
        try:  # the atlas came later: build just the map and its markers
            import build_assets

            build_assets.world_map()
            build_assets.map_markers()
        except Exception:
            log("map build failed: " + traceback.format_exc())
    loading.start_loading()
    if ("--dry-launch" not in sys.argv or "--prewarm" in sys.argv) and not paths.is_running("SkyrimSE.exe"):
        import prewarm  # read the game's archives into Windows' file cache: first launch after a restart ~20 s faster

        threading.Thread(target=lambda: prewarm.warm(log=log), daemon=True).start()
    threading.Thread(target=game.keeper, daemon=True).start()
    if "--no-window" not in sys.argv:
        desktop.edge_proc[0] = desktop.open_window(url)
        desktop.last_ping[0] = time.time() + 20  # give the window time to come up
        threading.Thread(target=desktop.watchdog, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
