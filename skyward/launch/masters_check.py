r"""Missing-master check for every ACTIVE plugin of an MO2 profile.
Usage: python -m skyward.launch.masters_check [profile ...]      (no profile = every profile)
Also importable: problems(profile) -> list of text lines (empty = all good)."""

import os
import re
import struct
import sys

from .. import paths
from ..paths import GAME, GAME_DATA, MODS, enabled_mods, profile_dir

BASE = ["Skyrim.esm", "Update.esm", "Dawnguard.esm", "HearthFires.esm", "Dragonborn.esm"]


def problems(profile):
    mods = enabled_mods(profile)
    with open(os.path.join(profile_dir(profile), "plugins.txt"), encoding="utf-8") as f:
        active = [line[1:].strip() for line in f if line.startswith("*")]
    with open(os.path.join(GAME, "Skyrim.ccc")) as f:
        ccc = [line.strip() for line in f if line.strip()]

    def find(p):
        for m in mods:
            path = os.path.join(MODS, m, p)
            if os.path.isfile(path):
                return path
        path = os.path.join(GAME_DATA, p)
        return path if os.path.isfile(path) else None

    loaded = {p.lower() for p in BASE + [c for c in ccc if find(c)] + active}
    out = []
    for p in active:
        path = find(p)
        if not path:
            out.append("ACTIVE BUT FILE NOT FOUND: " + p)
            continue
        with open(path, "rb") as f:
            d = f.read(200000)
        hsize = struct.unpack("<I", d[4:8])[0]
        hdr = d[24 : 24 + hsize]
        masters = [m.decode("cp1252") for m in re.findall(rb"MAST..([^\x00]+)\x00", hdr, re.S)]
        miss = [m for m in masters if m.lower() not in loaded]
        if miss:
            out.append("%s: MISSING %s" % (p, miss))
    return out, len(active)


if __name__ == "__main__":
    for prof in sys.argv[1:] or paths.profiles() or [paths.PROFILE]:
        lines, n = problems(prof)
        for line in lines:
            print("  " + line)
        print(prof, "checked", n, "active plugins", "- OK" if not lines else "- %d problem(s)" % len(lines))
