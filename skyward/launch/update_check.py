"""Check installed MO2 mods against Nexus (public GraphQL API, no key).
Usage: python -m skyward.launch.update_check [profile=Default] [--json]
For each mod in the profile with a Nexus modid: installed version + file id vs
the mod's current version and the installed file's current category (MAIN/OPTIONAL vs
OLD_VERSION/ARCHIVED) plus newer files in the same category with a similar name.
--json prints one JSON list (one entry per mod) instead of the table: the launcher reads that."""

import configparser
import datetime
import json
import os
import re
import sys

from .. import web
from ..paths import MO2

API = "https://api.nexusmods.com/v2/graphql"
# Mod Organizer's meta.ini gameName -> the Nexus site the mod came from (a few SE mods are only on the old
# Skyrim site, e.g. SkyUILib): (domain, game id)
SITES = {"skyrimse": ("skyrimspecialedition", 1704), "skyrim": ("skyrim", 110)}
GAME_IDS = dict(SITES.values())
DOMAINS = {v: k for k, v in GAME_IDS.items()}
GONE = ("OLD_VERSION", "ARCHIVED", "DELETED", "REMOVED")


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


def read_meta(folder):
    """-> (domain, mod id, installed version, installed file id, installation file) from a mod's meta.ini,
    or None without one."""
    p = os.path.join(folder, "meta.ini")
    if not os.path.exists(p):
        return None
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
    domain = SITES.get(g.get("gameName", "SkyrimSE").lower(), SITES["skyrimse"])[0]
    return domain, mid, g.get("version", ""), fid, g.get("installationFile", "")


def mod_files(domain, mid):
    return gql("{ modFiles(modId:%d, gameId:%d) { fileId name version category date } }" % (mid, GAME_IDS[domain]))[
        "modFiles"
    ]


def target(files, fid):
    """The file an update installs: the newest one, not moved to old versions, with the installed file's name.
    None when there is none (or the installed file isn't on Nexus any more)."""
    mine = next((f for f in files if f["fileId"] == fid), None)
    if mine is None:
        return None
    same = [f for f in files if f["name"] == mine["name"] and f["category"] not in GONE and f["date"] > mine["date"]]
    return max(same, key=lambda f: f["date"]) if same else None


def check(profile):
    """-> one dict per mod in the profile's modlist that has a meta.ini, in modlist order."""
    order = [
        line[1:]
        for line in open(os.path.join(MO2, "profiles", profile, "modlist.txt"), encoding="utf-8").read().splitlines()
        if line[:1] in "+-" and not line.endswith("_separator")
    ]
    mods = []
    for name in order:
        meta = read_meta(os.path.join(MO2, "mods", name))
        if meta:
            mods.append((name, *meta))

    ids = sorted({(m[1], m[2]) for m in mods if m[2] > 0})
    info = {}
    for i in range(0, len(ids), 25):
        chunk = ids[i : i + 25]
        q = "{ legacyModsByDomain(ids:[%s]) { nodes { modId gameId name version updatedAt status } } }" % ",".join(
            '{gameDomain:"%s", modId:%d}' % x for x in chunk
        )
        for n in gql(q)["legacyModsByDomain"]["nodes"]:
            info[(DOMAINS[n["gameId"]], n["modId"])] = n
    files = {key: mod_files(*key) for key in ids}

    out = []
    for name, domain, mid, ver, fid, _inst in mods:
        entry = {"name": name, "domain": domain, "modid": mid, "version": ver, "fileid": fid, "notes": []}
        out.append(entry)
        if mid <= 0:
            entry["nexus"] = None
            entry["notes"].append("not from Nexus / no modid")
            continue
        n = info.get((domain, mid), {})
        fl = files.get((domain, mid), [])
        entry["nexus"] = n.get("version")
        mine = next((f for f in fl if f["fileId"] == fid), None)
        entry["file"] = mine and {"name": mine["name"], "category": mine["category"]}
        if mine is None:
            entry["notes"].append("installed file id %s not found" % fid)
        else:
            if mine["category"] in GONE:
                entry["notes"].append("installed file now %s" % mine["category"])
            newer = [
                f for f in fl if f["category"] == mine["category"] and f["date"] > mine["date"] and f["fileId"] != fid
            ]
            if newer:
                stem = re.sub(r"[\d.v_-]+", " ", mine["name"]).lower().split()
                similar = [f for f in newer if set(stem) & set(re.sub(r"[\d.v_-]+", " ", f["name"]).lower().split())]
                for f in similar or newer[:2]:
                    entry["notes"].append(
                        "newer: '%s' v%s (%s, file %s)"
                        % (f["name"], f["version"], datetime.date.fromtimestamp(f["date"]).isoformat(), f["fileId"])
                    )
        t = target(fl, fid)
        entry["update"] = t and {"fileid": t["fileId"], "name": t["name"], "version": t["version"]}
        if n.get("status") not in (None, "published"):
            entry["notes"].append("mod status " + n["status"])
    return out


def main(args):
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    mods = check(args[0] if args else "Default")  # the launcher passes the chosen profile
    if as_json:
        print(json.dumps(mods))
        return
    print("%-55s %-14s %-14s %s" % ("MO2 mod", "installed", "nexus", "status"))
    for m in mods:
        status = "; ".join(m["notes"]) or "up to date"
        print("%-55s %-14s %-14s %s" % (m["name"][:55], m["version"][:14], (m["nexus"] or "-")[:14], status))
    flagged = sum(1 for m in mods if m["modid"] > 0 and m["notes"])
    print("\n%d mods checked, %d flagged" % (len(mods), flagged))


if __name__ == "__main__":
    main(sys.argv[1:])
