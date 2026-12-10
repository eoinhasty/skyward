"""Reading everything the pages show, in a background thread: the newest save, the checks, progress, chronicle,
journal, vault and atlas. Also the Nexus update row, which is asked for separately because it is slow."""

import datetime
import os
import sys
import threading
import time
import traceback

from .. import paths
from ..launch import start_on_save
from ..saves import ess, perk_trees, save_atlas, save_plan, skydata
from ..saves import save_changes as sc
from ..saves import save_report as sr
from . import app_update, demo
from .appstate import cache, lock, set_state, state, step
from .server_data import (
    build_backups,
    build_character,
    build_chronicle,
    build_journal,
    build_progress,
    log,
    session_base,
    thumb_png,
)
from .settings import apply_settings, load_settings

HERE = os.path.dirname(os.path.abspath(__file__))


def build_atlas(s, lo, cur, snaps, loc=None):
    """The atlas, with the places found since the session began. The start is read from its snapshot's
    "places" (stored here from now on), or from that save itself while the game still keeps it."""
    before = None
    if cur and snaps:
        base, _sess = session_base(cur, snaps)
        if base is not cur and base.get("save") != cur.get("save"):
            before = base.get("places")
            if before is None and os.path.exists(os.path.join(paths.saves_dir(), base["save"])):
                before = os.path.join(paths.saves_dir(), base["save"])
            before = set(before) if isinstance(before, list) else before
    a = save_atlas.atlas(s, lo, loc=loc, before=before)
    try:  # the map's places, for the demo's atlas (local, beside the map built from the game)
        demo.remember_places(a)
    except Exception:
        log("atlas: could not keep the places: " + traceback.format_exc())
    if cur is not None:  # remember what this save had found, for the next session's comparison
        try:
            path = sc.snap_path(sr, s.path)
            snap = sc.load_snapshot(path)
            if snap is not None and snap.get("places") is None:
                snap["places"] = sorted(m["name"] for m in a["markers"] if m["found"])
                sc.save_snapshot(path, snap)
        except Exception:
            log("atlas: could not store places: " + traceback.format_exc())
    return a


def load_all():
    from ..launch import preflight

    cfg = load_settings()
    apply_settings(cfg)  # first: the profile decides which saves are read
    step("skyward updates", lambda: app_update.check_later(cfg["app_updates"]))
    set_state(busy=True, errors=[], game_running=paths.is_running("SkyrimSE.exe"))
    with lock:
        state["preflight"] = {"running": False, "results": [], "counts": None}
    if not preflight.has_saves():
        load_without_a_save(preflight, cfg)
        return
    set_state(nosave=False)
    s = step("reading your newest save", lambda: ess.Save(sr.pick_save(None)))
    if s is None:
        set_state(busy=False, stage="done")
        return
    lo = skydata.LoadOrder(s)
    with lock:
        state["preflight"]["running"] = True
    preflight.results = state["preflight"]["results"]  # stream rows as the checks append them

    def run_checks():
        counts = preflight.run(
            fix=True, save_context=(s, lo), dry="--dry-launch" in sys.argv
        )  # Nexus updates: in the background, below
        with lock:
            state["preflight"]["counts"] = counts
            state["checks_at"] = datetime.datetime.now().isoformat()

    step("preparing (checks)", run_checks)
    if cfg["check_updates"] and not paths.PLAIN:  # Nexus ids come from MO2's meta.ini files
        step("mod updates", check_updates_later)
    set_state(modlist=step("modlist", build_modlist))
    with lock:
        state["preflight"]["running"] = False
    cache["thumb"] = step("save screenshot", lambda: thumb_png(s))
    cur = step("taking a snapshot", lambda: sc.snapshot_for(sr, s.path, s, lo))
    if cur:
        set_state(character=step("character", lambda: build_character(s, cur)))
        snaps = step("gathering earlier saves", lambda: sc.all_snapshots(sr, cur["char"], lo)) or [cur]
        trees = step("perk trees", lambda: perk_trees.trees(lo))
        set_state(progress=step("progress", lambda: build_progress(cur, snaps, trees)))
        set_state(chronicle=step("chronicle", lambda: build_chronicle(snaps)))
        step("diary", lambda: save_plan.write_diary(sr, snaps))
    set_state(backups=step("backups", build_backups))
    loc = save_plan.Locator(s, lo)
    if cur:
        set_state(journal=step("journal", lambda: build_journal(s, lo, cur, snaps, loc)))
    set_state(atlas=step("atlas", lambda: build_atlas(s, lo, cur, snaps if cur else None, loc)))
    set_state(busy=False, stage="done")


def load_without_a_save(preflight, cfg):
    """A new game before its first save: the checks of the setup, the mods and the vault; the pages that read a
    save say there's nothing yet (state "nosave")."""
    set_state(nosave=True, character=None, progress=None, chronicle=None, journal=None, atlas=None)
    with lock:
        state["preflight"]["running"] = True
    preflight.results = state["preflight"]["results"]

    def run_checks():
        counts = preflight.run(save_context=(None, None), dry="--dry-launch" in sys.argv)
        with lock:
            state["preflight"]["counts"] = counts
            state["checks_at"] = datetime.datetime.now().isoformat()

    step("preparing (checks)", run_checks)
    if cfg["check_updates"] and not paths.PLAIN:
        step("mod updates", check_updates_later)
    set_state(modlist=step("modlist", build_modlist))
    with lock:
        state["preflight"]["running"] = False
    cache["thumb"] = None
    set_state(backups=step("backups", build_backups))
    set_state(busy=False, stage="done")


def start_loading():
    """Start load_all in the background, unless it is already running. -> whether it started."""
    with lock:
        if state.get("_thread") and state["_thread"].is_alive():
            return False
        t = threading.Thread(target=load_all, daemon=True)
        state["_thread"] = t
    t.start()
    return True


def wait_for_loading():
    with lock:
        t = state.get("_thread")
    if t:
        t.join()


# ------------------------------------------------------------------ mod updates on Nexus
UPDATES_FILE = paths.data_file("updates.json", os.path.join(HERE, "updates.json"))  # the last Nexus answer
UPDATE_EVERY = 20 * 3600
updating = [False]


def put_update_row(row, at=None):
    """Put the Nexus row into the checks (replacing an earlier one) and recount."""
    status, check, msg, det = row
    if at:
        msg += " · checked " + datetime.datetime.fromtimestamp(at).strftime("%d %b %H:%M")
    with lock:
        pf = state["preflight"]
        rows = pf["results"]
        old = next((i for i, r in enumerate(rows) if r[1] == "updates"), None)
        if old is None:
            rows.append((status, check, msg, list(det)))
        else:
            rows[old] = (status, check, msg, list(det))
        if pf["counts"] is not None:
            pf["counts"] = {k: sum(1 for r in rows if r[0] == k) for k in ("FAIL", "WARN", "INFO")}


def check_updates_later():
    """Mod updates on Nexus: the cached answer at once, a fresh one in the background at most once a day
    (it takes ~20 s, which the checks no longer wait for)."""
    cached = paths.read_json(UPDATES_FILE, {}) or {}
    if cached.get("profile", "Default") != paths.PROFILE:  # the answer was for another profile's mods
        cached = {}
    if cached.get("row"):
        put_update_row(cached["row"], cached.get("at"))
        set_state(mod_updates=cached.get("mods") or [])
    fresh = cached.get("row") and "mods" in cached and time.time() - cached.get("at", 0) < UPDATE_EVERY
    if fresh or updating[0]:  # (an answer from before the Update buttons has no "mods": asked again)
        return
    if not cached.get("row"):
        put_update_row(("pending", "updates", "asking Nexus for mod updates...", []))

    def work():
        updating[0] = True
        try:
            from ..launch import preflight

            row, mods = preflight.update_result()
            row = list(row)
            if row[0] != "INFO" or not row[2].startswith("could not"):
                paths.write_json(UPDATES_FILE, {"at": time.time(), "row": row, "mods": mods, "profile": paths.PROFILE})
                set_state(mod_updates=mods)
            put_update_row(row, time.time())
        except Exception:
            log("update check: " + traceback.format_exc())
            put_update_row(("INFO", "updates", "could not ask Nexus for updates", []))
        finally:
            updating[0] = False

    threading.Thread(target=work, daemon=True).start()


def build_modlist():
    """Size of the modlist and its newest mod (by when its folder was made), for Home. Without MO2 there are no
    mod folders: the active plugins are counted instead."""
    if paths.PLAIN:
        active = len(paths.active_plugins())
        return {"plain": True, "autoload": bool(start_on_save.ini_path()), "plugins": active}
    names = paths.enabled_mods()
    newest, when = None, 0
    for n in names:
        try:
            t = os.stat(os.path.join(paths.MODS, n)).st_ctime  # creation time on Windows
        except OSError:
            continue
        if t > when:
            newest, when = n, t
    return {
        "plain": False,  # True: no Mod Organizer (no profiles or Open Mod Organizer either)
        "autoload": bool(start_on_save.ini_path()),  # Start On Save: Continue loads the newest save
        "mods": len(names),
        "newest": newest,
        "newest_at": datetime.datetime.fromtimestamp(when).isoformat(timespec="minutes") if when else None,
    }
