"""Starting Skyrim and watching the play session.

After a launch the server stays (windowless) until the game closes: it backs up each new save within a minute,
and when the game is gone it checks for a crash log written during the session, reloads everything, and reopens
the window on a recap (Settings: "Watch while playing", "Summary after playing")."""

import datetime
import os
import subprocess
import sys
import threading
import time
import traceback

from .. import detect, paths
from ..launch import start_on_save
from ..saves import crash_report
from . import desktop, loading
from .appstate import PORT, backup_saves, lock, set_state, state
from .server_data import build_backups, log
from .settings import load_settings

watch = {"on": False, "since": 0.0, "seen": False, "backups": 0}
DRY_GAME_SECONDS = 15  # --dry-launch: pretend the game runs this long
STALE_CHECKS = 30 * 60  # seconds: older checks are run again before a launch
for _a in sys.argv:  # --stale=N (tests): treat checks older than N seconds as stale
    if _a.startswith("--stale="):
        STALE_CHECKS = int(_a.split("=", 1)[1])


def mo2_profile():
    return detect.read_ini(paths.mo2_ini()).get("general", {}).get("selected_profile")


def launch(force, menu=False):
    """Start Skyrim through MO2 (or straight from the game folder without it), into the newest save (Start On
    Save), or at the main menu with menu."""
    if paths.is_running("SkyrimSE.exe") and "--dry-launch" not in sys.argv:
        return {"ok": False, "error": "Skyrim is already running."}
    with lock:
        counts = state["preflight"]["counts"]
        checked = state["checks_at"]
        job = state.get("mod_update_job")
    if job and job["running"]:  # mods are being downloaded or installed (mod_updates.py)
        return {"ok": False, "error": "A mod update is in progress - let it finish, or stop it in Preparations."}
    if counts is None:
        return {"ok": False, "error": "The checks haven't finished yet."}
    if checked and (datetime.datetime.now() - datetime.datetime.fromisoformat(checked)).total_seconds() > STALE_CHECKS:
        return {"ok": False, "stale": True, "error": "The checks are more than half an hour old."}
    if counts["FAIL"]:
        return {"ok": False, "error": "A check failed - see Preparations."}
    if counts["WARN"] and not force and load_settings()["warn_gate"]:
        return {"ok": False, "confirm": True, "error": "There are warnings. Launch anyway?"}
    if not paths.PLAIN and paths.is_running("ModOrganizer.exe") and mo2_profile() != paths.PROFILE:
        return {
            "ok": False,
            "error": "MO2 is open on the '%s' profile - switch it to %s first." % (mo2_profile(), paths.PROFILE),
        }
    if "--dry-launch" in sys.argv:  # testing: everything but starting the game (and the INI)
        log("dry launch (would start Skyrim now%s)" % (" at the main menu" if menu else ""))
        start_watch()
        return {"ok": True, "dry": True, "watch": watch["on"]}
    if menu and (ini := start_on_save.stop_at_menu()):
        start_on_save.hold_skip_key(True)
        log("main menu: holding F24, Start On Save's skip key for this launch")
        menu_launch[0] = threading.Thread(target=restore_once_read, args=(ini, os.path.getmtime(ini)), daemon=True)
        menu_launch[0].start()
    elif start_on_save.restore():
        log("Start On Save put back (left from an earlier main-menu launch)")
    if paths.PLAIN:
        cmd = paths.game_command()
    else:
        shortcut = detect.launch_shortcut(detect.read_ini(paths.mo2_ini()))
        cmd = paths.mo2_command("moshortcut://%s:%s" % (paths.MO2_INSTANCE, shortcut))
    subprocess.Popen(
        cmd,
        cwd=os.path.dirname(cmd[0]),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    log("launched Skyrim")
    start_watch()
    return {"ok": True, "watch": watch["on"]}


menu_launch = [None]  # the thread finishing a main-menu launch


def restore_once_read(ini, written):
    """Start On Save reads its INI once as the game starts, writes it straight back and then checks its skip key:
    let go of F24 and put the old line back after that, or once the game has run for two minutes, or after ten
    minutes if it never starts."""
    began, running_since = time.time(), None
    try:
        while time.time() - began < 600:
            time.sleep(2)
            try:
                if os.path.getmtime(ini) > written:
                    time.sleep(3)  # the key check comes right after the read
                    break
            except OSError:
                break
            if paths.is_running("SkyrimSE.exe"):
                running_since = running_since or time.time()
                if time.time() - running_since > 120:
                    break
    finally:
        start_on_save.hold_skip_key(False)
        if start_on_save.restore():
            log("Start On Save put back: the next launch loads your newest save again")


def finish_menu_launch():
    """Before the launcher exits: let a main-menu launch finish, so F24 is let go and the INI put back."""
    t = menu_launch[0]
    if t and t.is_alive():
        t.join(600)


def game_running():
    if "--dry-launch" in sys.argv:
        return watch["on"] and time.time() - watch["since"] < DRY_GAME_SECONDS
    return paths.is_running("SkyrimSE.exe")


def start_watch():
    if not load_settings()["watch"] or watch["on"]:
        return
    watch.update(on=True, since=time.time(), seen=False, backups=0)
    set_state(watching=True)
    threading.Thread(target=watch_loop, daemon=True).start()


def watch_loop():
    try:
        while True:
            time.sleep(5)
            if game_running():  # (keeper() backs the saves up meanwhile)
                watch["seen"] = True
                set_state(game_running=True)
            elif watch["seen"] or time.time() - watch["since"] > 300:
                break
        log("game closed" if watch["seen"] else "game never started")
        if not watch["seen"]:
            return
        copied, _ = backup_saves()
        watch["backups"] += len(copied)
        recap = {
            "id": int(time.time()),
            "since": datetime.datetime.fromtimestamp(watch["since"]).isoformat(timespec="minutes"),
            "ended": datetime.datetime.now().isoformat(timespec="minutes"),
            "backups": watch["backups"],
            "crash": None,
        }
        crash = crash_report.newest(since=None if "--fake-crash" in sys.argv else watch["since"])  # test switch
        if crash:
            try:
                recap["crash"] = crash_report.analyze(crash)
                log("crash during the session: " + recap["crash"]["summary"])
            except Exception:
                recap["crash"] = {
                    "file": os.path.basename(crash),
                    "summary": "Crash log found, but it could not be read.",
                    "suspects": [],
                }
        set_state(game_running=False, recap=None)
        loading.start_loading()
        loading.wait_for_loading()
        with lock:
            ch = state.get("chronicle") or []
        newest = ch[0] if ch else None
        if newest and newest.get("ended_utc"):
            ended = datetime.datetime.fromisoformat(newest["ended_utc"]).replace(tzinfo=datetime.UTC).timestamp()
            recap["session"] = newest if ended >= watch["since"] - 60 else None
            if "--fake-crash" in sys.argv:  # test switch: show the newest session as if just played
                recap["session"] = newest
        set_state(recap=recap)
    finally:
        watch["on"] = False
        set_state(watching=False)
        window_gone = time.time() - desktop.last_ping[0] > 8
        if window_gone:
            if watch["seen"] and load_settings()["recap"] and desktop.windowed():
                desktop.last_ping[0] = time.time() + 20
                desktop.edge_proc[0] = desktop.open_window("http://127.0.0.1:%d/#recap" % PORT)
            elif desktop.windowed():
                log("nothing to show - exiting")
                os._exit(0)


def keeper():
    """Every minute while Skyrim runs: copy new saves to the vault."""
    last = 0.0
    while True:
        time.sleep(15)
        if time.time() - last < 60:
            continue
        try:
            if game_running():
                last = time.time()
                copied, _ = backup_saves()
                if copied:
                    log("backed up %d save(s) while playing" % len(copied))
                    if watch["on"]:
                        watch["backups"] += len(copied)
                    set_state(backups=build_backups())
        except Exception:
            log("backup while playing failed: " + traceback.format_exc())
