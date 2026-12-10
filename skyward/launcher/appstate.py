"""What the launcher knows right now, shared by the loading thread, the save watch and the HTTP handler."""

import sys
import threading
import traceback

from ..saves import save_backup
from .server_data import log

PORT = 47321
for _a in sys.argv:  # --port=N: a second instance (tests) beside a launcher that is already open
    if _a.startswith("--port="):
        PORT = int(_a.split("=", 1)[1])

state = {
    "stage": "starting",
    "busy": True,
    "character": None,
    "progress": None,
    "chronicle": None,
    "journal": None,
    "preflight": {"running": False, "results": [], "counts": None},
    "backups": None,
    "atlas": None,
    "recap": None,
    "modlist": None,
    "watching": False,
    "game_running": False,
    "errors": [],
    "checks_at": None,
    "mod_updates": [],  # mods the Update buttons can update (mod_updates.py)
    "mod_update_job": None,  # the Update buttons' job, for its progress line
    "nosave": False,  # no saves yet (a new game): the pages that read a save say so
    "app_update": None,  # a newer Skyward on GitHub: {"version", "url"} (app_update.py)
}
lock = threading.Lock()
cache = {"thumb": None}
page_ready = threading.Event()  # the page has all its files and asks for the state: heavy start-up work may begin


def set_state(**kw):
    with lock:
        state.update(kw)


def step(name, fn):
    """Run one loading step; a failure is logged and listed in state["errors"] instead of stopping the rest."""
    set_state(stage=name)
    try:
        return fn()
    except Exception:
        err = traceback.format_exc()
        log("%s failed:\n%s" % (name, err))
        with lock:
            state["errors"].append({"step": name, "error": err.strip().splitlines()[-1]})
        return None


def backup_saves(force=False):
    """Copy new saves to the vault -> (copied, pruned). A test run (--dry-launch) never writes to the vault.
    force: even with backups turned off in Settings (the Vault's button, and before a restore)."""
    if "--dry-launch" in sys.argv:
        return [], []
    return save_backup.backup(force=force)


def snapshot():
    """A copy of the state for /api/state (private keys left out)."""
    with lock:
        snap = {k: v for k, v in state.items() if not k.startswith("_")}
        snap["preflight"] = dict(state["preflight"], results=[list(r) for r in state["preflight"]["results"]])
    return snap
