"""Warm Windows' file cache with the game's archives and plugins, so the first launch after a PC restart
runs at warm speed (53.8 s -> ~34 s measured 2026-12-01). The launcher starts this in a background thread.
Reads at background priority (CPU + disk), so anything else - including the game itself - goes first.

Usage: python -I launch/prewarm.py [profile=Default]   (prints what it read and how long it took)"""

import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

EXTS = (".bsa", ".esm", ".esp", ".esl")
SKIP = ("voices", "sounds")  # audio streams in small pieces as needed; not worth 3+ GB of cache
CHUNK = 4 << 20
PROGRESS = {"state": "idle", "done": 0, "total": 0, "seconds": 0.0}  # the launcher shows this


def files(profile="Default"):
    """The game's own archives/plugins plus every enabled mod's, for this MO2 profile."""
    out = []
    for name in os.listdir(paths.GAME_DATA):
        if name.lower().endswith(EXTS) and not any(k in name.lower() for k in SKIP):
            out.append(os.path.join(paths.GAME_DATA, name))
    with open(os.path.join(paths.PROFILES, profile, "modlist.txt"), encoding="utf-8", errors="replace") as f:
        mods = [ln[1:].strip() for ln in f if ln.startswith("+")]
    for mod in mods:
        d = os.path.join(paths.MODS, mod)
        try:
            names = os.listdir(d)
        except OSError:
            continue
        out += [os.path.join(d, n) for n in names if n.lower().endswith(EXTS)]
    return out


def warm(profile="Default", log=print):
    """Read every file once. Returns (files, bytes, seconds)."""
    k32 = ctypes.windll.kernel32
    k32.GetCurrentThread.restype = ctypes.c_void_p
    k32.SetThreadPriority(
        ctypes.c_void_p(k32.GetCurrentThread()), 0x00010000
    )  # THREAD_MODE_BACKGROUND_BEGIN: low CPU + I/O
    t0, total, n = time.time(), 0, 0
    PROGRESS.update(state="running", done=0, total=0, seconds=0.0)
    try:
        todo = files(profile)
        PROGRESS["total"] = sum(os.path.getsize(p) for p in todo if os.path.exists(p))
        for p in todo:
            try:
                with open(p, "rb", buffering=0) as f:
                    while True:
                        b = f.read(CHUNK)
                        if not b:
                            break
                        total += len(b)
                        PROGRESS["done"] = total
                n += 1
            except OSError:
                pass
    except Exception:
        PROGRESS["state"] = "failed"
        raise
    finally:
        k32.SetThreadPriority(ctypes.c_void_p(k32.GetCurrentThread()), 0x00020000)  # THREAD_MODE_BACKGROUND_END
    dt = time.time() - t0
    PROGRESS.update(state="done", done=total, total=total, seconds=round(dt, 1), finished=time.time())
    log("prewarm: read %d files, %.1f GB in %.1f s" % (n, total / 1e9, dt))
    return n, total, dt


if __name__ == "__main__":
    warm(sys.argv[1] if len(sys.argv) > 1 else "Default")
