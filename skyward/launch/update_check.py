"""Check installed MO2 mods against Nexus (public GraphQL API, no key).
Usage: python -m skyward.launch.update_check [profile=Default]
For each mod in the profile with a Nexus modid: installed version + file id vs
the mod's current version and the installed file's current category (MAIN/OPTIONAL vs
OLD_VERSION/ARCHIVED) plus newer files in the same category with a similar name."""

import configparser
import datetime
import json
import os
import re
import sys

from .. import web
from ..paths import MO2

PROFILE = sys.argv[1] if len(sys.argv) > 1 else "Default"  # the launcher passes the chosen one

API = "https://api.nexusmods.com/v2/graphql"
# Mod Organizer's meta.ini gameName -> the Nexus site the mod came from (a few SE mods are only on the old
# Skyrim site, e.g. SkyUILib): (domain, game id)
SITES = {"skyrimse": ("skyrimspecialedition", 1704), "skyrim": ("skyrim", 110)}
GAME_IDS = dict(SITES.values())
DOMAINS = {v: k for k, v in GAME_IDS.items()}


def gql(q):
    d = web.get_json(
        API,
        data=json.dumps({"query": q}).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "mod-list-helper"},
        timeout=60,
    )
    if "errors" in d:
        raise RuntimeError(d["errors"])
    return d["data"]


order = [
    line[1:]
    for line in open(os.path.join(MO2, "profiles", PROFILE, "modlist.txt"), encoding="utf-8").read().splitlines()
    if line[:1] in "+-" and not line.endswith("_separator")
]
mods = []
for name in order:
    p = os.path.join(MO2, "mods", name, "meta.ini")
    if not os.path.exists(p):
        continue
    cp = configparser.RawConfigParser(strict=False)
    cp.read(p, encoding="utf-8-sig")
    g = cp["General"] if cp.has_section("General") else {}
    try:
        mid = int(g.get("modid", "0") or 0)
    except ValueError:
        mid = 0
    fid = None
    if cp.has_section("installedFiles"):
        for k, v in cp["installedFiles"].items():
            if k.endswith("fileid"):
                try:
                    fid = int(v)
                except ValueError:
                    pass
    site = SITES.get(g.get("gameName", "SkyrimSE").lower(), SITES["skyrimse"])
    mods.append((name, (site[0], mid), g.get("version", ""), fid, g.get("installationFile", "")))

ids = sorted({m[1] for m in mods if m[1][1] > 0})
info = {}
for i in range(0, len(ids), 25):
    chunk = ids[i : i + 25]
    q = "{ legacyModsByDomain(ids:[%s]) { nodes { modId gameId name version updatedAt status } } }" % ",".join(
        '{gameDomain:"%s", modId:%d}' % x for x in chunk
    )
    for n in gql(q)["legacyModsByDomain"]["nodes"]:
        info[(DOMAINS[n["gameId"]], n["modId"])] = n

files = {}
for domain, mid in ids:
    files[(domain, mid)] = gql(
        "{ modFiles(modId:%d, gameId:%d) { fileId name version category date } }" % (mid, GAME_IDS[domain])
    )["modFiles"]

print("%-55s %-14s %-14s %s" % ("MO2 mod", "installed", "nexus", "status"))
flagged = []
for name, mid, ver, fid, _inst in mods:
    if mid[1] <= 0:
        print("%-55s %-14s %-14s %s" % (name[:55], ver[:14], "-", "not from Nexus / no modid"))
        continue
    n = info.get(mid, {})
    fl = files.get(mid, [])
    mine = next((f for f in fl if f["fileId"] == fid), None)
    note = []
    if mine is None:
        note.append("installed file id %s not found" % fid)
    else:
        if mine["category"] in ("OLD_VERSION", "ARCHIVED", "DELETED", "REMOVED"):
            note.append("installed file now %s" % mine["category"])
        newer = [f for f in fl if f["category"] == mine["category"] and f["date"] > mine["date"] and f["fileId"] != fid]
        if newer:
            stem = re.sub(r"[\d.v_-]+", " ", mine["name"]).lower().split()
            similar = [f for f in newer if set(stem) & set(re.sub(r"[\d.v_-]+", " ", f["name"]).lower().split())]
            for f in similar or newer[:2]:
                note.append(
                    "newer: '%s' v%s (%s, file %s)"
                    % (f["name"], f["version"], datetime.date.fromtimestamp(f["date"]).isoformat(), f["fileId"])
                )
    if n.get("status") not in (None, "published"):
        note.append("mod status " + n["status"])
    status = "; ".join(note) or "up to date"
    if note:
        flagged.append(name)
    print("%-55s %-14s %-14s %s" % (name[:55], ver[:14], (n.get("version") or "?")[:14], status))
print("\n%d mods checked, %d flagged" % (len(mods), len(flagged)))
