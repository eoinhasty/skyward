"""The first-run setup (setup.html): what was found, a check of the folders as they're typed, and saving them.

It runs when paths.json is missing or its folders are gone (or with --setup), and Settings can open it at any
time. Saving writes paths.json and the chosen profile, then starts a fresh server on the same port: every
module reads its folders at import. The window stays and simply reloads."""

import os
import subprocess
import sys
import threading
import time
import traceback

from .. import detect, paths
from . import appstate, desktop, game
from .server_data import log
from .settings import SETTINGS_FILE, load_settings

ON = "--setup" in sys.argv  # server.py sets it when the folders aren't set up yet
STARTED = time.time()  # the page waits for a newer server after saving
_found = []  # Mod Organizer instances found by the last info(): their exe and instance name


def info():
    """The folders set now (or the best found), every candidate found, and the default backup folder."""
    cfg = load_settings()
    current = {k: v for k, v in paths._config().items() if k in paths.SETUP_KEYS}
    current["profile"] = cfg["profile"]
    s = detect.suggest(current)
    _found[:] = s.pop("instances")
    s.update(backups=paths.BACKUPS, backup=cfg["backup"], setup=ON, started=STARTED, configured=paths.configured())
    return s


_picking = threading.Lock()


def pick_folder(start="", title="Choose a folder"):
    """Windows' own folder dialog, in front of the launcher -> {"ok", "path"}; path is None if cancelled. Never in
    a run without a window (tests, headless): no dialog may appear on the screen there."""
    if "--no-window" in sys.argv:
        return {"ok": False, "error": "No folder dialog without a window."}
    if not _picking.acquire(blocking=False):
        return {"ok": False, "error": "A folder dialog is already open."}
    try:
        import tkinter
        from tkinter import filedialog

        start = str(start or "")
        while start and not os.path.isdir(start) and os.path.dirname(start) != start:
            start = os.path.dirname(start)  # the nearest folder that exists
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            path = filedialog.askdirectory(
                parent=root, initialdir=start or os.path.expanduser("~"), title=title, mustexist=True
            )
        finally:
            root.destroy()
        return {"ok": True, "path": os.path.normpath(path) if path else None}
    finally:
        _picking.release()


def _resolve_mo2(folder):
    """(data folder, exe, instance name) for what was typed: a portable MO2 folder, a global instance's
    folder, or the data folder of one found earlier."""
    folder = os.path.normpath(folder)
    for inst in _found:
        if os.path.normcase(inst["path"]) == os.path.normcase(folder):
            return inst["path"], inst["exe"], inst["instance"]
    local = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ModOrganizer")
    name = os.path.basename(folder) if os.path.normcase(os.path.dirname(folder)) == os.path.normcase(local) else ""
    inst = detect.mo2_instance(folder, exe=detect.installed_mo2_exe() if name else None, name=name)
    if inst:
        return inst["path"], inst["exe"] or detect.installed_mo2_exe(), inst["instance"]
    exe = os.path.join(folder, "ModOrganizer.exe")
    return folder, exe if os.path.isfile(exe) else detect.installed_mo2_exe(), ""


def check(body):
    """{"ok", "errors": {field: message}, "profiles", "profile", "saves", ...} for the folders typed so far."""
    errors = {}
    mo2_in = str(body.get("mo2") or "").strip().strip('"')
    game_in = str(body.get("game") or "").strip().strip('"')
    backups = str(body.get("backups") or "").strip().strip('"')
    use_mo2 = body.get("use_mo2", True) is not False  # off: a plain game folder, mods straight in its Data
    mo2, exe, instance, names = None, None, "", []
    if not use_mo2:
        pass
    elif not mo2_in:
        errors["mo2"] = "Choose the Mod Organizer folder."
    else:
        mo2, exe, instance = _resolve_mo2(mo2_in)
        names = detect.profiles(mo2)
        if not names:
            errors["mo2"] = "No Mod Organizer profiles in this folder."
        elif not exe:
            errors["mo2"] = "ModOrganizer.exe wasn't found for this folder."
    if not detect.is_game(game_in):
        errors["game"] = "SkyrimSE.exe isn't in this folder." if game_in else "Choose the game folder."
    profile = next((p for p in (body.get("profile"), "Default") if p in names), names[0] if names else None)
    game_ok = game_in if not errors.get("game") else None
    saves = detect.saves_folder(mo2, profile, game_ok) if profile or not use_mo2 else None
    backup = body.get("backup", True) is not False
    if not backup:
        pass  # no backups: the folder isn't needed
    elif not backups or not os.path.isabs(backups):
        errors["backups"] = "Choose a full folder path for the backups."
    elif not os.path.isdir(os.path.splitdrive(backups)[0] + "\\"):
        errors["backups"] = "That drive isn't there."
    elif saves and os.path.normcase(os.path.normpath(backups)).startswith(os.path.normcase(saves)):
        errors["backups"] = "Keep the backups outside the save folder."
    return {
        "ok": not errors,
        "errors": errors,
        "use_mo2": use_mo2,
        "mo2": mo2,
        "mo2_exe": exe,
        "mo2_instance": instance,
        "game": os.path.normpath(game_in) if game_in else None,
        "profiles": names,
        "profile": profile,
        "saves": saves,
        "backup": backup,
        "backups": os.path.normpath(backups) if backups else None,
    }


def apply(body):
    """Check, then save the folders and the profile and restart. A test run (--dry-launch) writes nothing."""
    if game.watch["on"] or appstate.state.get("game_running"):
        return {"ok": False, "error": "Skyrim is running: change the folders once it has closed."}
    c = check(body)
    if not c["ok"]:
        return c
    if "--dry-launch" in sys.argv:
        return dict(c, dry=True)
    folders = {k: c[k] for k in ("mo2", "mo2_exe", "mo2_instance", "game", "backups") if c[k] is not None}
    if not c["use_mo2"]:  # "mo2": "" tells the next start not to look for one
        folders.update(mo2="", mo2_exe="", mo2_instance="")
    paths.save_config(folders)
    saved = paths.read_json(SETTINGS_FILE, {})
    saved = dict(saved if isinstance(saved, dict) else {}, profile=c["profile"], backup=c["backup"])
    paths.write_json(SETTINGS_FILE, saved, indent=2)
    log("setup saved: restarting")
    restart_soon()
    return dict(c, restarting=True)


def restart_soon():
    """A fresh server on the same port, adopting this window; then this one ends. In the app, the app starts it."""

    def go():
        time.sleep(0.3)  # let the answer reach the page
        if not ON:
            try:
                appstate.backup_saves()
            except Exception:
                log("backup before restarting failed: " + traceback.format_exc())
        if desktop.SHELL:  # the app starts the next server, keeping its window
            desktop.tell_app("restart")
            os._exit(0)
        args = [a for a in sys.argv[1:] if a != "--setup" and not a.startswith(("--edge-pid=", "--reopened"))]
        if "--no-window" not in args:
            args.append("--reopened")
            if desktop.edge_proc[0] is not None:
                args.append("--edge-pid=%d" % desktop.edge_proc[0].pid)
        subprocess.Popen(
            [sys.executable, "-m", "skyward.launcher"] + args,
            cwd=paths.ROOT,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        os._exit(0)

    threading.Thread(target=go, daemon=True).start()
