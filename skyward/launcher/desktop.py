"""The launcher's window and what it opens on the desktop: the Edge app window, the heartbeat that ends the
server when the window is gone, opening folders and files, and quitting."""

import os
import subprocess
import sys
import threading
import time
import traceback

from .. import REPO, paths
from ..saves import crash_report, save_backup, save_plan
from ..saves import save_report as sr
from . import appstate, game, mod_updates
from .appstate import lock, state
from .server_data import PRIORITY_FILE, log

HERE = os.path.dirname(os.path.abspath(__file__))
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
last_ping = [time.time()]  # the page's last request: its heartbeat
edge_proc = [None]  # our own window, if we opened one
# --shell: started by the Skyward app (src-tauri), which owns the window; the server asks it to open, show or
# hide it through lines on stdout, and sees stdin close when the app ends
SHELL = "--shell" in sys.argv
app_gone = threading.Event()
_telling = threading.Lock()


def windowed():
    """Whether this run has a window at all: not a test server, unless the app hosts it (hidden, in tests), and
    not once the app has ended."""
    return not app_gone.is_set() if SHELL else "--no-window" not in sys.argv


def tell_app(msg):
    """One line for the app: "open URL", "show", "hide" or "restart"."""
    with _telling:
        try:
            sys.stdout.write("skyward: %s\n" % msg)
            sys.stdout.flush()
        except (OSError, ValueError, AttributeError):
            pass


def watch_app():
    """Until the app ends: then there's no window to wait for (the game is still watched if it runs)."""
    try:
        while sys.stdin and sys.stdin.read(4096):
            pass
    except (OSError, ValueError):
        pass
    app_gone.set()
    log("the app closed")


class AppWindow:
    """The app's window, as edge_proc sees it: open until hidden, or until the app ends."""

    pid = None

    def __init__(self):
        self.shown = True

    def poll(self):
        return None if self.shown and not app_gone.is_set() else 0

    def terminate(self):
        self.shown = False
        tell_app("hide")


def edge_profile():
    r"""The window's Edge profile (its size, the page's remembered flags): %LOCALAPPDATA%\Skyward\edge. One at the
    old place (before 0.4.0) moves there first, unless a window still has it open: then it's used as it is."""
    profile = os.path.join(paths.LOCAL, "edge")
    old = os.path.join(os.path.dirname(paths.LOCAL), "SkyrimLauncher", "edge")
    if os.path.isdir(old) and not os.path.exists(profile):
        if os.path.exists(os.path.join(old, "lockfile")):  # Edge holds it while running
            return old
        try:
            os.makedirs(paths.LOCAL, exist_ok=True)
            os.rename(old, profile)
        except OSError:
            return old
        try:
            os.rmdir(os.path.dirname(old))
        except OSError:
            pass
    os.makedirs(profile, exist_ok=True)
    return profile


def open_window(url):
    if SHELL:
        tell_app("open " + url)
        return AppWindow()
    profile = edge_profile()
    return subprocess.Popen(
        [
            EDGE,
            "--app=" + url,
            "--user-data-dir=" + profile,
            "--window-size=1440,880",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,msEdgeSidebar",
            "--hide-crash-restore-bubble",
            # keep the heartbeat ticking while the window sits behind the game
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--autoplay-policy=no-user-gesture-required",
        ]
    )  # the menu music may start on its own


def find_window(pid):
    """The visible top-level window of process pid (Edge's browser process owns the app window), or None."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if (
            owner.value == pid
            and user32.IsWindowVisible(hwnd)
            and user32.GetWindowTextLengthW(hwnd)
            and not user32.GetWindow(hwnd, 4)  # GW_OWNER: not a popup of another window
        ):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def show_window(url):
    """A second start of the launcher: bring our window to the front (restored if minimised), or open one if
    there is none (closed while the game runs). Never with --no-window. Says whether there is a window now."""
    proc = edge_proc[0]
    if SHELL:  # the app brings its own window forward
        if app_gone.is_set():
            return False
        if proc is None or proc.poll() is not None:
            edge_proc[0] = AppWindow()
            last_ping[0] = time.time() + 20
        tell_app("show")
        return True
    hwnd = find_window(proc.pid) if proc is not None and proc.poll() is None else None
    if hwnd:
        import ctypes

        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    if "--no-window" in sys.argv:
        return False
    edge_proc[0] = open_window(url)
    last_ping[0] = time.time() + 20  # give the window time to come up
    return True


class Adopted:
    """The window a previous server opened, taken over after a restart (setup.py): known only by its process id."""

    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None if paths.pid_alive(self.pid, "msedge.exe") else 0

    def terminate(self):
        paths.kill(pid=self.pid)


def close_window():
    if edge_proc[0] is not None:
        try:
            edge_proc[0].terminate()
        except OSError:
            pass
        edge_proc[0] = None


def hide_window():
    """Close the window but keep the server (watching the game)."""

    def later():
        time.sleep(1.0)
        close_window()

    threading.Thread(target=later, daemon=True).start()


def quit_soon():
    def bye():
        mod_updates.wait_idle()  # a half-written mod folder is worse than a slow close
        try:  # last copy of anything new, so "already backed up" holds
            appstate.backup_saves()
        except Exception:
            log("last backup before quitting failed: " + traceback.format_exc())
        time.sleep(0.2)
        close_window()
        game.finish_menu_launch()
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()


def watchdog():
    while True:
        time.sleep(2)
        quiet = time.time() - last_ping[0]
        # our own window still open: allow a long silence (a hidden window's timers can still be slowed
        # to once a minute); otherwise 8 s without a heartbeat means the window is gone
        alive = edge_proc[0] is not None and edge_proc[0].poll() is None
        if quiet > (600 if alive else 8) and not game.watch["on"]:
            mod_updates.wait_idle()
            log("window closed - exiting")
            game.finish_menu_launch()
            os._exit(0)


def diary_file():
    """The written play log (Playthrough Log.md), there once a play session has been recorded."""
    return os.path.join(sr.OUT_DIR, save_plan.DIARY)


def open_thing(what):
    if what == "priority" and os.path.exists(PRIORITY_FILE):
        os.startfile(PRIORITY_FILE)
        return {"ok": True}
    if what == "mo2":
        if paths.PLAIN:
            return {"ok": False, "error": "Skyward is set up without Mod Organizer."}
        if paths.is_running("ModOrganizer.exe"):
            return {"ok": False, "error": "Mod Organizer is already open."}
        if "--dry-launch" not in sys.argv:
            subprocess.Popen(
                paths.mo2_command(),
                cwd=os.path.dirname(paths.MO2_EXE),
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        return {"ok": True}
    if what in ("release", "project"):  # a web page: the newer release, or the project on GitHub
        with lock:
            up = state.get("app_update") or {}
        url = up.get("url") if what == "release" else REPO and "https://github.com/" + REPO
        if not url:
            return {"ok": False, "error": "not found"}
        if "--dry-launch" not in sys.argv:
            os.startfile(url)
        return {"ok": True}
    if what == "analyzer":
        os.startfile(crash_report.ANALYZER)
        return {"ok": True}
    if what == "crashlog":
        with lock:
            rc = state.get("recap") or {}
        path = (rc.get("crash") or {}).get("path") or crash_report.newest()
        if path and os.path.exists(path):
            try:  # put the log on the clipboard too, ready to paste into the analyzer
                subprocess.run(
                    ["clip"], input=open(path, "rb").read(), creationflags=subprocess.CREATE_NO_WINDOW, timeout=10
                )
            except Exception:
                pass
            os.startfile(path)
            return {"ok": True}
        return {"ok": False, "error": "not found"}
    target = {
        "backups": save_backup.dest_dir(),
        "saves": paths.saves_dir(),
        "diary": diary_file(),
    }.get(what)
    if target and os.path.exists(target):
        os.startfile(target)
        return {"ok": True}
    return {"ok": False, "error": "not found"}
