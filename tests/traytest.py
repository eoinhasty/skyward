r"""The app's tray icon and window memory, tested in a hidden run (src-tauri, built first with cargo build).

Run:  python tests/traytest.py      (about 30 s; Windows)

Starts the app on port 47399 with --hidden --with-tray --dry-launch (never the real port, never the game, never
the vault; the test app keeps its own window state under %APPDATA%), and drives it with window messages only,
so nothing is shown or focused. The tray icon does show in the notification area for a few seconds.

- Window memory: move and resize the hidden window without activating it, quit, start again: same place and size.
- Tray: no icon while the window is up; a dry launch and POST /api/hide hide the window, drop it to the blank
  page and show the icon; a left click, and the menu's "Open Skyward", bring the launcher back; "Quit Skyward"
  ends the app. Clicks are the icon's own messages, so the menu never opens.
Not covered: a maximised window (maximising would show it). Exit code 0 when everything passes."""

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes as W

from cdp import Page

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT, DEVTOOLS = 47399, 9339
BASE = "http://127.0.0.1:%d/" % PORT
SPLASH = "http://tauri.localhost/index.html"  # the app's blank page
WM_TRAYICON, WM_LBUTTONUP, WM_COMMAND = 6002, 0x0202, 0x0111  # the tray's message (tray-icon crate)
OPEN_ITEM, QUIT_ITEM = 1000, 1001  # the menu's command ids, in the order the app makes them
SWP_NOACTIVATE, SWP_NOZORDER, CREATE_NO_WINDOW = 0x10, 0x4, 0x08000000

user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
user32.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
results = []


def app_exe():
    """The newest build of the app (release or debug), or None."""
    builds = [os.path.join(ROOT, "src-tauri", "target", b, "skyward.exe") for b in ("release", "debug")]
    builds = [b for b in builds if os.path.isfile(b)]
    return max(builds, key=os.path.getmtime) if builds else None


def state_file():
    with open(os.path.join(ROOT, "src-tauri", "tauri.conf.json"), encoding="utf-8") as f:
        ident = json.load(f)["identifier"] + ".dry"  # a test run is an app of its own
    return os.path.join(os.environ["APPDATA"], ident, ".window-state.json")


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + (" (%s)" % detail if detail else ""))


def post(path, body=None):
    req = urllib.request.Request(
        BASE + path.lstrip("/"),
        data=json.dumps(body or {}).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Origin": BASE.rstrip("/")},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def up():
    try:
        urllib.request.urlopen(BASE, timeout=1).close()
        return True
    except OSError:
        return False


def start(exe):
    env = dict(os.environ, SKYWARD_ROOT=ROOT, SKYWARD_PYTHON=sys.executable)
    args = [exe, "--hidden", "--with-tray", "--port=%d" % PORT, "--dry-launch", "--devtools-port=%d" % DEVTOOLS]
    p = subprocess.Popen(args, env=env, creationflags=CREATE_NO_WINDOW)
    wait_for(up, 30)
    time.sleep(2)
    return p


def stop(p):
    try:
        post("/api/quit")
    except OSError:
        pass
    try:
        p.wait(15)
    except subprocess.TimeoutExpired:
        p.kill()
    time.sleep(1)


def windows_of(pid, cls=None, title=None):
    """Top-level windows of process `pid`, hidden ones too, by class or title."""
    found = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def each(h, _):
        owner = W.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(owner))
        if owner.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(h, buf, 256)
            c = buf.value
            user32.GetWindowTextW(h, buf, 256)
            if (cls is None or c == cls) and (title is None or buf.value == title):
                found.append(h)
        return True

    user32.EnumWindows(each, 0)
    return found


def rect(h):
    r = W.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("guidItem", ctypes.c_byte * 16)]


def tray_shown(h):
    """Whether the tray window `h` has an icon in the notification area (its id is a small counter)."""
    for uid in range(6):
        n = NOTIFYICONIDENTIFIER(ctypes.sizeof(NOTIFYICONIDENTIFIER), h, uid)
        if shell32.Shell_NotifyIconGetRect(ctypes.byref(n), ctypes.byref(W.RECT())) == 0:
            return True
    return False


def wait_for(fn, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.25)
    return False


def main():
    exe = app_exe()
    if not exe:
        sys.exit("no build of the app: run cargo build in src-tauri first")
    if up():
        sys.exit("something is already on port %d" % PORT)

    # window memory
    p = start(exe)
    main = windows_of(p.pid, title="Skyward")
    check("found the hidden window", len(main) == 1, str(len(main)))
    target = (211, 133, 1180, 730)
    user32.SetWindowPos(main[0], 0, *target, SWP_NOACTIVATE | SWP_NOZORDER)
    time.sleep(0.5)
    check("window moved and resized", rect(main[0]) == target, str(rect(main[0])))
    check("window still hidden", not user32.IsWindowVisible(main[0]))
    stop(p)
    check("window state saved", os.path.exists(state_file()))

    p = start(exe)
    try:
        main = windows_of(p.pid, title="Skyward")
        back = rect(main[0]) if main else None
        check("window comes back where it was left", back == target, str(back))
        check("window still hidden after restoring", main and not user32.IsWindowVisible(main[0]))

        # tray
        tray = windows_of(p.pid, cls="tray_icon_app")
        check("tray window exists", len(tray) == 1, str(len(tray)))
        t = tray[0]
        page = Page(DEVTOOLS)

        def href():
            return page.evaluate("location.href")

        check("launcher page loaded", wait_for(lambda: href().startswith(BASE)), href())
        check("no tray icon while the window is up", not tray_shown(t))
        launched = {}
        for _ in range(60):  # until the checks have run
            launched = post("/api/launch", {"force": True})
            if launched.get("ok"):
                break
            time.sleep(1)
        check("dry launch (the game 'runs' for 15 s)", launched.get("ok") and launched.get("watch"), str(launched))

        def hide():
            post("/api/hide")
            return wait_for(lambda: tray_shown(t)) and wait_for(lambda: href() == SPLASH)

        check("window hides: tray icon shows, blank page", hide(), href())
        user32.SendMessageW(t, WM_TRAYICON, 0, WM_LBUTTONUP)
        check("left click opens the launcher", wait_for(lambda: href().startswith(BASE)), href())
        check("tray icon gone once open", wait_for(lambda: not tray_shown(t)))
        check("hides again", hide(), href())
        user32.SendMessageW(t, WM_COMMAND, OPEN_ITEM, 0)
        check("menu: Open Skyward", wait_for(lambda: href().startswith(BASE)), href())
        check("hides again", hide(), href())
        page.close()
        user32.SendMessageW(t, WM_COMMAND, QUIT_ITEM, 0)
        try:
            p.wait(15)
            check("menu: Quit Skyward ends the app", True)
        except subprocess.TimeoutExpired:
            check("menu: Quit Skyward ends the app", False)
    finally:
        if p.poll() is None:
            stop(p)
    time.sleep(1)
    check("port free", not up())
    print("%d of %d passed" % (sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
