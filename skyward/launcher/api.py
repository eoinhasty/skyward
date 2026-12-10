"""The HTTP side: the page's files and the JSON API (the routes are listed in server.py)."""

import json
import os
import socket
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .. import REPO, __version__, paths
from ..saves import save_backup
from . import app_update, appstate, demo, desktop, game, loading, mod_updates, restore, setup
from .appstate import PORT, cache, set_state
from .server_data import build_backups, log, priorities, shot_image
from .settings import DEFAULTS, RANGES, choices, load_settings, save_settings

HERE = desktop.HERE
last_game_check = [0.0]


def test_hooks_blocked(path):
    """The test hooks (js/testing.js) are only for test runs; the real launcher gets an empty script, as does a
    release, which leaves the file out (.gitattributes)."""
    if path.split("?")[0] != "/js/testing.js":
        return False
    return "--dry-launch" not in sys.argv or not os.path.isfile(os.path.join(HERE, "js", "testing.js"))


def icon_png():
    """The window's icon: the emblem (the built one, else the plain one) centred on a clear square. The emblem
    is tall, and Windows squeezes a tall icon into a square, so the taskbar showed it stretched sideways."""
    import io

    from PIL import Image

    built = paths.asset("emblem.png")
    key = built if built and os.path.isfile(built) else "plain"
    if cache.get("icon", (None,))[0] != key:
        im = Image.open(key if key != "plain" else io.BytesIO(demo.emblem_png())).convert("RGBA")
        side = max(im.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.alpha_composite(im, ((side - im.width) // 2, (side - im.height) // 2))
        out = io.BytesIO()
        square.resize((256, 256), Image.LANCZOS).save(out, "PNG")
        cache["icon"] = (key, out.getvalue())
    return cache["icon"][1]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def log_message(self, *a):
        pass

    def translate_path(self, path):
        """The built art and sound come from %LOCALAPPDATA%\\Skyward\\assets; the rest of the page from here."""
        p = urlparse(path).path
        built = paths.asset(unquote(p[len("/assets/") :])) if p.startswith("/assets/") else None
        return built or super().translate_path(path)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, data, kind, cache_control, code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            # the pages are never kept: a page kept from before (the setup, say) must not come back for another
            # with the same date, as every file has in a release's zip
            page = self.path.split("?")[0].endswith(".html") or self.path.split("?")[0] in ("/", "")
            self.send_header("Cache-Control", "no-store" if page else "no-cache")
        super().end_headers()

    def redirect(self, to):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def local_ok(self):
        """Requests must come to 127.0.0.1/localhost on our port, and from our own page when a browser says
        where it comes from: another website open in a browser could otherwise launch, quit or change settings."""
        own = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
        if self.headers.get("Host", "") not in own:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in own}

    def guarded(self, route):
        """Run one request; a failure is logged and answered with a 500 the page can show, not a dropped line."""
        try:
            route()
        except ConnectionError:
            raise
        except Exception:
            err = traceback.format_exc()
            log("%s %s failed:\n%s" % (self.command, self.path, err))
            try:
                msg = "Something went wrong (%s). The details are in launcher.log." % err.strip().splitlines()[-1]
                self.send_json({"ok": False, "error": msg}, 500)
            except OSError:
                pass

    def do_GET(self):
        self.guarded(self.get)

    def do_POST(self):
        self.guarded(self.post)

    def get(self):
        if not self.local_ok():
            return self.send_json({"error": "forbidden"}, 403)
        desktop.last_ping[0] = time.time()
        if demo.ON and (answer := demo.get(self.path)):
            code, data, kind = answer
            return self.send_bytes(data, kind, "no-cache", code)
        if self.path.split("?")[0] == "/icon.png":
            return self.send_bytes(icon_png(), "image/png", "no-cache")
        plain = {"/assets/emblem.png": demo.emblem_png, "/assets/fog.png": demo.fog_png}.get(self.path.split("?")[0])
        if plain and not os.path.isfile(paths.asset(self.path.split("?")[0][len("/assets/") :])):
            return self.send_bytes(plain(), "image/png", "no-cache")  # none of the game's: the demo's plain ones
        if self.path.startswith("/api/settings"):
            return self.send_json(
                {
                    "settings": load_settings(),
                    "defaults": DEFAULTS,
                    "choices": choices(),
                    "ranges": RANGES,
                    "hidden": ["profile", "check_updates"] if paths.PLAIN else [],  # both need Mod Organizer
                    "version": __version__,  # for About
                    "project": bool(REPO),  # About links to the project page
                }
            )
        if self.path.startswith("/api/state"):
            appstate.page_ready.set()
            snap = appstate.snapshot()
            pw = sys.modules.get("skyward.launch.prewarm")  # only once it has been started
            snap["prewarm"] = dict(pw.PROGRESS) if pw else None
            snap["has_diary"] = os.path.isfile(desktop.diary_file())
            try:
                snap["priorities"] = priorities()
            except Exception:
                snap["priorities"] = None
            return self.send_json(snap)
        if self.path.startswith("/api/running"):  # the resting page's heartbeat: is the game still being watched?
            with appstate.lock:
                running = appstate.state["game_running"]
            return self.send_json(
                {"watching": game.watch["on"], "game_running": running, "backup": save_backup.ENABLED}
            )
        if self.path.startswith("/api/shot"):
            q = parse_qs(urlparse(self.path).query)
            try:
                data = shot_image(q.get("n", [""])[0], q.get("w", ["360"])[0])
            except Exception:
                log("shot: " + traceback.format_exc())
                data = None
            if not data:
                return self.send_json({"error": "no such screenshot"}, 404)
            return self.send_bytes(data, "image/jpeg", "max-age=86400")
        if self.path.startswith("/api/thumb.png"):
            data = cache["thumb"]
            if not data:
                return self.send_json({"error": "no thumbnail"}, 404)
            return self.send_bytes(data, "image/png", "no-store")
        if self.path.startswith("/api/setup"):
            return self.send_json(setup.info())
        if self.path.split("?")[0] in ("/", "", "/index.html") and setup.ON:  # folders first
            return self.redirect("/setup.html")  # a page of its own: "/" only ever is the launcher
        if self.path in ("/", ""):
            self.path = "/index.html"
        if test_hooks_blocked(self.path):
            return self.send_bytes(b"", "text/javascript", "no-cache")
        if self.path.split("?")[0].endswith(".py"):
            return self.send_json({"error": "not here"}, 404)
        return super().do_GET()

    def post(self):
        if not self.local_ok():
            return self.send_json({"error": "forbidden"}, 403)
        desktop.last_ping[0] = time.time()
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = {}
        p = self.path
        if p == "/api/show":  # the launcher started again: one window, brought to the front
            return self.send_json({"ok": True, "shown": desktop.show_window("http://127.0.0.1:%d/" % PORT)})
        if demo.ON and (answer := demo.post(p)) is not None:
            return self.send_json(answer)
        if p == "/api/ping":
            if time.time() - last_game_check[0] > 10 and not game.watch["on"]:  # tasklist is slow; 10 s is plenty
                last_game_check[0] = time.time()
                set_state(game_running=game.game_running())
            return self.send_json({"ok": True})
        if p == "/api/launch":
            return self.send_json(game.launch(bool(body.get("force")), bool(body.get("menu"))))
        if p == "/api/reload":
            return self.send_json({"ok": loading.start_loading()})
        if p == "/api/backup":
            copied, pruned = appstate.backup_saves(force=True)  # asked for: even with backups off
            set_state(backups=build_backups())
            return self.send_json({"ok": True, "copied": len(copied), "pruned": len(pruned)})
        if p == "/api/restore":
            return self.send_json(restore.restore_save(body.get("file")))
        if p == "/api/open":
            return self.send_json(desktop.open_thing(body.get("what")))
        if p == "/api/settings":
            reset = bool(body.pop("reset", False))
            before = paths.PROFILE
            cfg = save_settings(body, reset)
            if cfg["profile"] != before:  # another profile's saves: read them again once any load in progress ends
                log("profile: %s -> %s" % (before, cfg["profile"]))
                threading.Thread(
                    target=lambda: (loading.wait_for_loading(), loading.start_loading()), daemon=True
                ).start()
            return self.send_json({"ok": True, "settings": cfg})
        if p == "/api/setup/check":
            return self.send_json(setup.check(body))
        if p == "/api/setup":
            return self.send_json(setup.apply(body))
        if p == "/api/pick-folder":
            return self.send_json(setup.pick_folder(body.get("start"), str(body.get("title") or "Choose a folder")))
        if p == "/api/hide":
            if not game.watch["on"]:
                desktop.quit_soon()
            else:
                desktop.hide_window()
            return self.send_json({"ok": True, "watching": game.watch["on"]})
        if p == "/api/mod-update":
            return self.send_json(mod_updates.start(body.get("names")))
        if p == "/api/mod-update/cancel":
            return self.send_json(mod_updates.stop())
        if p == "/api/app-update":
            return self.send_json(app_update.check_now())
        if p == "/api/recap-seen":
            set_state(recap=None)
            return self.send_json({"ok": True})
        if p == "/api/quit":
            desktop.quit_soon()
            return self.send_json({"ok": True})
        return self.send_json({"error": "unknown"}, 404)


class Server(ThreadingHTTPServer):
    # The window asks for some 30 files at once, one connection each. With the default queue of 5, Windows
    # refuses the rest while the server is busy starting up, and the page comes up half-built.
    request_queue_size = 128

    # Our port, ours alone: Windows lets any number of servers share a port opened with SO_REUSEADDR (Python's
    # default), so a second start became a second launcher with its own window instead of finding this one.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        """A window closing mid-download is normal; anything else is logged in full (in launcher.log: stderr goes
        nowhere under pythonw)."""
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        log("request from %s failed:\n%s" % (client_address[0], traceback.format_exc()))
