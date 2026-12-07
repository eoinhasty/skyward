r"""Back up the playthrough's saves (ideally to another drive), so a corrupted save or a mod that breaks it is never
the end of the run. The launcher's settings can turn it off (ENABLED).

Run:  python -m skyward.saves.save_backup [--profile Default] [--list]
Copies every .ess save (with its .skse co-save) not yet backed up to the backup folder (paths.BACKUPS)\<profile>\.
Save names carry a timestamp, so autosaves and quicksaves the game later overwrites are kept as separate files.
Files changed in the last 15 s are skipped (the game may still be writing them).
Pruning: everything from the last KEEP_DAYS days stays; older days keep only their last save.
Restore: copy the .ess and its .skse from the backup folder back into the save folder (game closed),
then load it from the in-game menu. The launcher and preflight.py run the backup automatically."""

import datetime
import os
import shutil
import sys
import time

from .. import paths
from ..paths import BACKUPS, saves_dir

ROOT = BACKUPS
KEEP_DAYS = 14
SETTLE = 15  # seconds
ENABLED = True  # the launcher's "Back up saves" setting


def dest_dir(profile=None):
    """The profile's folder in the vault (made by the first backup)."""
    return os.path.join(ROOT, profile or paths.PROFILE)


def backup(profile=None, force=False):
    """Copy new saves. -> (copied save names, pruned save names); nothing when backups are turned off, unless
    forced (the Vault's button, and before a restore)."""
    if not ENABLED and not force:
        return [], []
    src, dst = saves_dir(profile), dest_dir(profile)
    if not os.path.isdir(src):  # a new game before its first save: the game hasn't made the folder yet
        return [], []
    os.makedirs(dst, exist_ok=True)
    now, copied = time.time(), []
    for name in sorted(os.listdir(src)):
        if not name.lower().endswith(".ess"):
            continue
        path = os.path.join(src, name)
        if now - os.path.getmtime(path) < SETTLE:
            continue
        target = os.path.join(dst, name)
        if os.path.exists(target) and os.path.getsize(target) == os.path.getsize(path):
            continue
        cosave = os.path.splitext(path)[0] + ".skse"
        if os.path.exists(cosave):
            shutil.copy2(cosave, os.path.splitext(target)[0] + ".skse")
        shutil.copy2(path, target + ".part")  # rename last, so a half-copied save never looks complete
        os.replace(target + ".part", target)
        copied.append(name)
    return copied, prune(dst)


def prune(dst):
    saves = [(os.path.getmtime(os.path.join(dst, n)), n) for n in os.listdir(dst) if n.lower().endswith(".ess")]
    cutoff = time.time() - KEEP_DAYS * 86400
    last_of_day = {}
    for mtime, name in sorted(saves):
        last_of_day[datetime.date.fromtimestamp(mtime)] = name
    keep = set(last_of_day.values())
    gone = []
    for mtime, name in saves:
        if mtime < cutoff and name not in keep:
            for ext in (".ess", ".skse"):
                p = os.path.join(dst, os.path.splitext(name)[0] + ext)
                if os.path.exists(p):
                    os.remove(p)
            gone.append(name)
    return gone


def summary(profile=None):
    dst = dest_dir(profile)
    files = [os.path.join(dst, n) for n in os.listdir(dst)] if os.path.isdir(dst) else []
    saves = [f for f in files if f.lower().endswith(".ess")]
    size = sum(os.path.getsize(f) for f in files)
    newest = max(saves, key=os.path.getmtime) if saves else None
    return len(saves), size, newest


def main():
    args = sys.argv[1:]
    profile = args[args.index("--profile") + 1] if "--profile" in args else paths.PROFILE
    copied, pruned = backup(profile)
    n, size, newest = summary(profile)
    print("%s: %d new save(s) backed up, %d old one(s) pruned" % (dest_dir(profile), len(copied), len(pruned)))
    print(
        "%d saves kept, %.0f MB%s" % (n, size / 1048576, ", newest " + os.path.basename(newest)[:60] if newest else "")
    )
    if "--list" in args:
        dst = dest_dir(profile)
        for name in sorted(os.listdir(dst), key=lambda x: os.path.getmtime(os.path.join(dst, x))):
            if name.lower().endswith(".ess"):
                t = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(dst, name)))
                print("  %s  %s" % (t.strftime("%Y-%m-%d %H:%M"), name[:70]))


if __name__ == "__main__":
    main()
