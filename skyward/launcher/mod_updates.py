"""The Update buttons in Preparations: one background job at a time updates the chosen mods (launch/mod_update.py).

state["mod_updates"]: the mods the last Nexus check found an update for ({"name", "version", "new_version",
"fileid", "flags"}). state["mod_update_job"]: the job the page shows, None before the first:
{"running", "step" (what the user should do or what happens now), "mods": [{"name", "status", "note"}]}.
status: queued, download, ready, done, failed. A test run (--dry-launch) opens nothing and writes nothing.
"""

import os
import re
import sys
import threading
import time
import traceback

from .. import paths
from ..launch import mod_update
from .appstate import lock, state
from .server_data import log

PER = 3  # Nexus pages opened at once
DOWNLOAD_WAIT = 30 * 60  # s for one group's downloads before giving up
POLL = 3
cancel = threading.Event()
idle = threading.Event()  # cleared while a mod folder is being written: quitting waits for it (wait_idle)
idle.set()


def dry():
    return "--dry-launch" in sys.argv


def _job():
    return state.get("mod_update_job")


def say(step=None, **mod):
    """Set the job's step line and/or one mod's status (mod=dict(name=..., status=..., note=...))."""
    with lock:
        job = state["mod_update_job"]
        if step is not None:
            job["step"] = step
        if mod:
            for m in job["mods"]:
                if m["name"] == mod["name"]:
                    m.update(mod)


def start(names):
    """POST /api/mod-update {"names": [...]} -> {"ok"} or {"ok": False, "error"}."""
    known = {m["name"]: m for m in state.get("mod_updates") or [] if m.get("fileid")}
    names = [n for n in dict.fromkeys(names or []) if n in known]
    if not names:
        return {"ok": False, "error": "No update found for that mod; check again in Preparations."}
    with lock:
        job = state.get("mod_update_job")
        if job and job["running"]:
            return {"ok": False, "error": "Already updating; wait for that to finish."}
        if state["game_running"]:
            return {"ok": False, "error": "Close Skyrim first."}
        state["mod_update_job"] = {
            "running": True,
            "step": "Starting",
            "action": False,  # waiting for the user (wait())
            "mods": [{"name": n, "status": "queued", "note": ""} for n in names],
        }
    cancel.clear()
    threading.Thread(target=run, args=([known[n] for n in names],), daemon=True).start()
    return {"ok": True}


def stop():
    """POST /api/mod-update/cancel: stops waiting for downloads or for Mod Organizer to close."""
    cancel.set()
    return {"ok": True}


def wait(test, step, limit=None):
    """Poll test() until true -> True, or False once cancelled (or after limit seconds). The step is something
    the user must do (click a download, close Mod Organizer): job["action"] makes the page show it large."""
    say(step)
    with lock:
        state["mod_update_job"]["action"] = True
    try:
        end = time.time() + limit if limit else None
        while not test():
            if cancel.is_set() or (end and time.time() > end):
                return False
            time.sleep(POLL)
        return True
    finally:
        with lock:
            state["mod_update_job"]["action"] = False


def run(wanted):
    try:
        if dry():
            for m in wanted:
                say(name=m["name"], status="done", note="test run: nothing downloaded or changed")
            say("Test run: nothing was changed.")
            return
        _run(wanted)
    except Exception:
        log("mod update: " + traceback.format_exc())
        say("Something went wrong; see launcher.log.")
        with lock:
            for m in state["mod_update_job"]["mods"]:
                if m["status"] not in ("done", "failed"):
                    m.update(status="failed", note="stopped by an error")
    finally:
        with lock:
            state["mod_update_job"]["running"] = False
        done = [m["name"] for m in (_job() or {}).get("mods", []) if m["status"] == "done"]
        if done and not dry():
            forget(done)


def _run(wanted):
    jobs = []
    for m in wanted:
        say("Asking Nexus about %s" % m["name"])
        try:
            jobs.append(mod_update.Job(m["name"], m["fileid"]))
        except mod_update.UpdateError as e:
            say(name=m["name"], status="failed", note=str(e))
        except Exception:
            log("mod update %s: %s" % (m["name"], traceback.format_exc()))
            say(name=m["name"], status="failed", note="could not ask Nexus")

    folder = mod_update.downloads_dir()
    todo = []
    for j in jobs:
        j.archive = mod_update.downloaded(j, folder)
        if j.archive:
            say(name=j.name, status="ready", note="it was in the downloads already")
        else:
            todo.append(j)
    for g in range(0, len(todo), PER):
        group = todo[g : g + PER]
        for j in group:
            say(name=j.name, status="download", note="")
            os.startfile(j.url())
            time.sleep(1.5)

        def got(group=group):
            for j in group:
                if j.archive is None and (a := mod_update.downloaded(j, folder)):
                    j.archive = a
                    say(name=j.name, status="ready", note="")  # "downloaded" says it
            return all(j.archive for j in group)

        where = (
            "the Nexus page that opened" if len(group) == 1 else "each of the %d Nexus pages that opened" % len(group)
        )
        if not wait(got, "Click “Mod Manager Download” on %s in your browser" % where, DOWNLOAD_WAIT):
            for j in jobs:
                if not j.archive:
                    say(name=j.name, status="failed", note="not downloaded")
            break
    ready = [j for j in jobs if j.archive]
    if not ready:
        say("Nothing to install.")
        return

    plans = {}
    try:
        for j in ready:
            say("Checking the files of %s" % j.name)
            try:
                p = mod_update.plan(j, folder)
            except mod_update.UpdateError as e:
                say(name=j.name, status="failed", note=str(e))
                continue
            plans[j.name] = p
            if p.problems:
                say(name=j.name, status="failed", note=p.problems[0] + "; update it in Mod Organizer")
        ok = [j for j in ready if j.name in plans and not plans[j.name].problems]
        if not ok:
            say("Nothing to install.")
            return
        if not wait(lambda: not paths.is_running("ModOrganizer.exe"), "Close Mod Organizer to install the update"):
            for j in ok:
                say(name=j.name, status="failed", note="cancelled before installing")
            say("Cancelled.")
            return
        for j in ok:
            with lock:
                started = state["game_running"]
            if started:
                say(name=j.name, status="failed", note="Skyrim was started")
                continue
            say("Installing %s" % j.name)
            p = plans[j.name]
            idle.clear()
            try:
                bdir = mod_update.apply(j, p)
            finally:
                idle.set()
            note = ["%s -> %s" % (j.old_version, j.version), "old copy in %s" % bdir]
            if p.kept:
                note.append("kept your settings: " + ", ".join(p.kept))
            if p.options:
                note.append("new options not added (reinstall in Mod Organizer to choose): " + ", ".join(p.options))
            say(name=j.name, status="done", note="; ".join(note))
            log("mod update: %s (backup %s)" % (j.label(), bdir))
        say("Done.")
    finally:
        for p in plans.values():
            p.cleanup()


def forget(names):
    """Updated mods leave the update list, the Preparations row and updates.json at once (no new Nexus call),
    then the checks run again: the SKSE and masters checks should see the new files."""
    from ..launch.preflight import plural
    from . import loading

    gone = set(names)
    with lock:
        state["mod_updates"] = [m for m in state.get("mod_updates") or [] if m["name"] not in gone]
        mods = state["mod_updates"]
    cached = paths.read_json(loading.UPDATES_FILE, {}) or {}
    row = cached.get("row")
    if row:
        det = [d for d in row[3] if not any(d.startswith(n[:44].ljust(44)) for n in gone)]
        count = plural(len(det), "mod has a newer version", "mods have a newer version")
        msg = re.sub(r"^\d+ mods? ha(?:s|ve) a newer version", count, row[2])  # keeps "(185 mods checked, ...)"
        cached.update(row=["INFO" if det else "OK", "updates", msg, det], mods=mods)
        paths.write_json(loading.UPDATES_FILE, cached)
        loading.put_update_row(cached["row"], cached.get("at"))
    loading.start_loading()


def wait_idle(limit=120):
    """Before quitting: let a mod folder that is being written finish (a few seconds)."""
    idle.wait(limit)
