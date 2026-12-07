"""Restoring a save from the vault."""

import os
import shutil
import sys
import time

from .. import paths
from ..saves import save_backup
from . import appstate, game, loading
from .server_data import log


def restore_save(name):
    """Copy a save from the vault back into the save folder and make it the newest, so it is the one
    'Continue' and Home pick. The current saves are backed up first; nothing in the save folder is replaced."""
    if game.game_running():
        return {"ok": False, "error": "Close Skyrim first."}
    vault = save_backup.dest_dir()
    if (
        not name
        or os.path.basename(name) != name
        or not name.lower().endswith(".ess")
        or not os.path.exists(os.path.join(vault, name))
    ):
        return {"ok": False, "error": "That save is not in the vault."}
    if "--dry-launch" in sys.argv:  # tests never change the real save folder
        return {"ok": True, "dry": True}
    src, dst = os.path.join(vault, name), os.path.join(paths.saves_dir(), name)
    # Check before backup(), which would copy the save-folder version over the vault's.
    if os.path.exists(dst) and os.path.getsize(dst) != os.path.getsize(src):
        return {
            "ok": False,
            "error": "A different save with that name is already in the save folder, so nothing was changed.",
        }
    appstate.backup_saves(force=True)  # the page promises the current saves are kept first
    cos_src, cos_dst = os.path.splitext(src)[0] + ".skse", os.path.splitext(dst)[0] + ".skse"
    if not os.path.exists(dst):
        if os.path.exists(cos_src):
            shutil.copy2(cos_src, cos_dst)
        shutil.copy2(src, dst + ".part")  # rename last, so a half-copied save never looks complete
        os.replace(dst + ".part", dst)
    now = time.time()
    for p in (cos_dst, dst):  # the save last, so it is the newest file
        if os.path.exists(p):
            os.utime(p, (now, now))
    log("restored " + name)
    loading.start_loading()
    return {"ok": True}
