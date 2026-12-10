"""Demo mode (--demo): an invented character, for screenshots and trying the launcher. Nothing is read from
the saves or the vault: the character, quests and progress below are made up.

The look comes from the player's own game, like the real launcher, when it has been built there (build_assets.py:
fonts, sounds, backdrops, the map; places.json, the map's places, is kept by the real launcher). Without them the
demo draws its own: an invented island for the atlas, mountains for backdrops and screenshots, a plain emblem;
fonts and sounds are left out. Either way nothing from the game is in the repository.

The server answers through get() and post() before its normal routes; --demo implies --dry-launch."""

import datetime
import io
import itertools
import json
import math
import os
import random
import re
import sys
from functools import lru_cache

from .. import paths

ON = "--demo" in sys.argv
ASSETS = paths.ASSETS  # the art built from the player's game
PLACES = os.path.join(ASSETS, "game", "map", "places.json")  # the map's places, kept by the real launcher


def have(rel):
    """Whether the player's own copy of this asset (a path under assets/, e.g. 'bg/bg0.jpg') is there."""
    return os.path.isfile(os.path.join(ASSETS, *rel.split("/")))


def remember_places(atlas):
    """Keep the map's places (no progress) beside the map built from the player's game, for the demo's atlas.
    Called by the real launcher after it reads the atlas; local only, like the map itself."""
    if not os.path.isdir(os.path.dirname(PLACES)) or not atlas or not atlas.get("grid"):
        return
    keep = ("name", "type", "group", "x", "y", "hold", "map")
    data = {"markers": [{k: m.get(k) for k in keep} for m in atlas["markers"]], "grid": atlas["grid"],
            "labels": atlas.get("labels") or {}}  # fmt: skip
    if paths.read_json(PLACES) != data:
        paths.write_json(PLACES, data)


def real_map():
    """The player's own map and its places, or None (then the invented island is used)."""
    if not (have("game/map/tamriel.json") and have("game/map/tamriel.jpg") and have("game/map/markers/2.svg")):
        return None
    try:
        with open(PLACES, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and data.get("markers") and isinstance(data.get("grid"), dict)
    return data if ok and any(m.get("group") == "city" for m in data["markers"]) else None


# ------------------------------------------------------------------------------------------- world
CELLS_X, CELLS_Y, CELL_PX = 80, 64, 24  # the island's grid (each cell 4096 game units) and map pixels per cell
CELL_LEFT, CELL_TOP = -40, 32
MAP_META = {
    "cell_left": CELL_LEFT,
    "cell_top": CELL_TOP,
    "cells_x": CELLS_X,
    "cells_y": CELLS_Y,
    "width": CELLS_X * CELL_PX,
    "height": CELLS_Y * CELL_PX,
    "units_per_cell": 4096,
}
REGIONS = ["Greywold", "Hollowmarch", "The Ashfen", "Stormreach", "Eldfell", "Wintermoor"]
CITIES = ["Greywater", "Hollowford", "Ashmoor", "Stormhold", "Eldgate", "Frostholm"]
ROOTS = ["Raven", "Ember", "Moss", "Iron", "Bleak", "Silver", "Thorn", "Wolf", "Mist", "Cold", "Ash", "Elk",
         "Bramble", "Gloom", "Rime", "Copper", "Gull", "Hearth", "Black", "Fern", "Owl", "Lantern", "Salt", "Birch"]  # fmt: skip
GROUPS = {  # group: (marker type, weight, name patterns)
    "town": (2, 6, ["{R}brook", "{R}stead", "{R}wick"]),
    "farm": (19, 8, ["{R} Farm", "{R} Homestead"]),
    "cave": (4, 14, ["{R} Cave", "{R} Grotto", "{R}hollow"]),
    "ruin": (7, 10, ["{R} Barrow", "{R}crest Ruins"]),
    "mine": (15, 6, ["{R} Mine", "{R}vein Mine"]),
    "fort": (6, 5, ["Fort {R}", "Fort {R}guard"]),
    "camp": (5, 7, ["{R} Camp", "{R}fire Camp"]),
    "tower": (22, 4, ["{R} Watch", "{R} Tower"]),
    "shrine": (34, 4, ["Shrine of the {R}", "{R} Altar"]),
    "stone": (18, 3, ["The {R} Stone"]),
    "landmark": (11, 8, ["{R} Falls", "{R} Arch", "{R} Cairn"]),
    "docks": (33, 2, ["{R} Landing"]),
    "shipwreck": (9, 2, ["Wreck of the {R}"]),
    "shack": (30, 5, ["{R} Shack", "{R} Cabin"]),
    "giant": (29, 2, ["{R} Giant Camp"]),
    "dragon": (12, 2, ["{R} Crag"]),
}
CLEARABLE = {"cave", "ruin", "mine", "fort", "dwemer"}


def _noise(rng, size, octaves=((6, 0.5), (12, 0.28), (24, 0.14), (48, 0.08))):
    """Smooth grey noise (PIL 'L') of this size: random grids of a few coarseness levels, scaled up and mixed."""
    from PIL import Image

    out = None
    total = 0.0
    for cells, weight in octaves:
        small = Image.new("L", (cells, max(2, round(cells * size[1] / size[0]))))
        small.putdata([rng.randrange(256) for _ in range(small.width * small.height)])
        layer = small.resize(size, Image.BICUBIC)
        total += weight
        out = layer if out is None else Image.blend(out, layer, weight / total)
    return out


@lru_cache(maxsize=1)
def world():
    """The island: a height map, which cells are land and which region each belongs to, and its places."""
    from PIL import Image, ImageChops

    rng = random.Random(7)
    size = (CELLS_X * 4, CELLS_Y * 4)
    falloff = ImageChops.invert(Image.radial_gradient("L").resize(size, Image.BICUBIC))
    height = Image.blend(_noise(rng, size), falloff, 0.68)
    hist = height.histogram()
    land_share, seen, sea = 0.4, 0, 0  # the sea level that leaves this share of the map as land
    for level, n in enumerate(hist):
        seen += n
        if seen >= (1 - land_share) * size[0] * size[1]:
            sea = level
            break
    cells = height.resize((CELLS_X, CELLS_Y), Image.BOX)
    land = [[cells.getpixel((c, r)) > sea + 2 for c in range(CELLS_X)] for r in range(CELLS_Y)]
    land_cells = [(c, r) for r in range(CELLS_Y) for c in range(CELLS_X) if land[r][c]]

    seeds = [max(land_cells, key=lambda p: -abs(p[0] - CELLS_X / 2) - abs(p[1] - CELLS_Y / 2))]
    while len(seeds) < len(REGIONS):  # region centres spread out: each the land cell farthest from the others
        seeds.append(max(land_cells, key=lambda p: min((p[0] - s[0]) ** 2 + (p[1] - s[1]) ** 2 for s in seeds)))
    wobble = _noise(random.Random(11), (CELLS_X, CELLS_Y), ((5, 0.6), (10, 0.4)))

    def region(c, r):
        w = (wobble.getpixel((c, r)) - 128) / 9
        return min(range(len(seeds)), key=lambda i: math.hypot(c - seeds[i][0] + w, r - seeds[i][1] - w))

    rows = ["".join(chr(65 + region(c, r)) if land[r][c] else "." for c in range(CELLS_X)) for r in range(CELLS_Y)]

    def units(c, r):
        return round((CELL_LEFT + c + 0.5) * 4096), round((CELL_TOP - 1 - r + 0.5) * 4096)

    places, used, taken = [], set(), []
    for i, (c, r) in enumerate(seeds):
        x, y = units(c, r)
        places.append({"name": CITIES[i], "type": 35 + i, "group": "city", "x": x, "y": y, "hold": REGIONS[i]})
        taken.append((c, r))
    groups = list(GROUPS)
    weights = [GROUPS[g][1] for g in groups]
    tries = 0
    while len(places) < 70 and tries < 5000:
        tries += 1
        c, r = rng.choice(land_cells)
        if any(abs(c - a) + abs(r - b) < 3 for a, b in taken):
            continue
        group = rng.choices(groups, weights)[0]
        name = rng.choice(GROUPS[group][2]).format(R=rng.choice(ROOTS))
        if name in used:
            continue
        used.add(name)
        taken.append((c, r))
        x, y = units(c, r)
        x += rng.randrange(-1500, 1500)
        y += rng.randrange(-1500, 1500)
        places.append({"name": name, "type": GROUPS[group][0], "group": group, "x": x, "y": y, "hold": None})
    for p in places:
        c = int(p["x"] / 4096 - CELL_LEFT)
        r = int(CELL_TOP - p["y"] / 4096)
        p["hold"] = p["hold"] or REGIONS[ord(rows[r][c]) - 65]
    return {
        "height": height,
        "sea": sea,
        "rows": rows,
        "places": places,
        "labels": {REGIONS[i]: list(units(*s)) for i, s in enumerate(seeds)},
    }


# ------------------------------------------------------------------------------------------- state
SKILLS = {  # value, gained this session, gained since the first save
    "One-Handed": (34, 2, 19), "Two-Handed": (17, 0, 2), "Archery": (61, 3, 46), "Block": (22, 0, 7),
    "Smithing": (38, 0, 23), "Heavy Armor": (15, 0, 0), "Light Armor": (47, 4, 32), "Pickpocket": (19, 0, 4),
    "Lockpicking": (31, 1, 16), "Sneak": (55, 2, 40), "Alchemy": (42, 3, 27), "Speech": (36, 1, 21),
    "Alteration": (24, 0, 9), "Conjuration": (18, 0, 3), "Destruction": (29, 0, 14), "Enchanting": (33, 2, 18),
    "Illusion": (21, 0, 6), "Restoration": (27, 1, 12),
}  # fmt: skip
SKILL_GROUPS = {
    "Warrior": ["One-Handed", "Two-Handed", "Archery", "Block", "Smithing", "Heavy Armor"],
    "Thief": ["Light Armor", "Pickpocket", "Lockpicking", "Sneak", "Alchemy", "Speech"],
    "Mage": ["Alteration", "Conjuration", "Destruction", "Enchanting", "Illusion", "Restoration"],
}
PERK_WORDS = (["Keen", "Iron", "Quiet", "Swift", "Patient", "Bright", "Deep", "Hard", "Long", "True", "Wild", "Old",
               "Sure", "Silent", "Bold"],
              ["Hand", "Eye", "Will", "Step", "Edge", "Mind", "Draw", "Guard", "Breath", "Craft", "Strike", "Ward",
               "Hold", "Path", "Spark"])  # fmt: skip
QUESTS = [  # name, category, objective, done this session
    ("The Lantern Keeper's Debt", "Main Quest", "Speak to the keeper at {P}", False),
    ("Salt and Silver", "Side Quest", "Find the lost ledger in {P}", False),
    ("A Song for the Drowned", "Side Quest", "Lay the wreath at {P}", False),
    ("The Ninth Bell", "Main Quest", "Ring the bell at {P}", False),
    ("Wolves at the Gate", "Wardens' Lodge", "Clear the den at {P}", False),
    ("A Letter Never Sent", "Miscellaneous", "Deliver the letter to {P}", False),
    ("The Copper Crown", "Side Quest", "Search {P} for the crown", False),
    ("Tidewatch", "Wardens' Lodge", "Meet the warden at {P}", False),
    ("Ashes in the Snow", "Side Quest", "Follow the tracks to {P}", False),
    ("An Unpaid Bounty", "Miscellaneous", "Pay the fine in {P}", False),
    ("Roots of the Old Wood", "Side Quest", "Gather moss from {P}", False),
    ("The Quiet Mill", "Miscellaneous", "Ask around in {P}", False),
]
NEW_PERK_IN = ("Light Armor", "Alchemy")
DONE = ["The Ferryman's Coin", "Embers of the Hearth", "A Gift of Furs"]
MODS = ["Lantern Lights", "Northern Weathers", "Quieter Footsteps", "Better Map Markers", "Warm Interiors",
        "Trail Signposts", "Smoother Horses", "Hearthfire Recipes"]  # fmt: skip


def _iso(t, naive=False):
    return t.isoformat(timespec="minutes") if naive else t.astimezone().isoformat(timespec="minutes")


def _tree(skill, value):
    """An invented perk tree: stars branching upwards from the entry star, owned up to the skill's level."""
    rng = random.Random(skill)
    words = [a + " " + b for a in PERK_WORDS[0] for b in PERK_WORDS[1]]
    rng.shuffle(words)
    stars = [{"x": 1.6, "y": 0.0, "depth": 0, "kids": 0}]
    links = []
    for i in range(1, rng.randint(7, 11)):
        parent = rng.choice([j for j, s in enumerate(stars) if s["depth"] < 5 and s["kids"] < 2])
        p = stars[parent]
        p["kids"] += 1
        x = min(4.4, max(-0.2, p["x"] + rng.choice([-1, 1]) * rng.uniform(0.5, 1.2)))
        stars.append({"x": x, "y": p["y"] + rng.uniform(0.8, 1.3), "depth": p["depth"] + 1, "kids": 0})
        links.append([parent, i])
    out, owned = [], {}
    for i, s in enumerate(stars):
        levels = [0, 20, 40, 60, 80] if i == 0 else [min(100, 20 + s["depth"] * 15)] * rng.choice([1, 1, 2])
        if len(levels) == 2:
            levels[1] = min(100, levels[0] + 25)
        parent_has = i == 0 or owned.get(next(a for a, b in links if b == i), 0)
        have = sum(1 for lv in levels if lv <= value) if parent_has and (i == 0 or rng.random() < 0.55) else 0
        if i == 0 and value < 25:
            have = min(have, 1)
        owned[i] = have
        out.append(
            {
                "x": round(s["x"], 3),
                "y": round(s["y"], 3),
                "name": words[i],
                "levels": levels,
                "have": have,
                "new": False,
                "entry": i == 0,
            }
        )
    return {"stars": out, "links": links}


@lru_cache(maxsize=1)
def _state():
    rng = random.Random(3)
    now = datetime.datetime.now().replace(second=0, microsecond=0)
    real = real_map()
    if real:  # the player's map: its places, with invented progress
        source, labels, grid = real["markers"], real["labels"], real["grid"]
    else:
        w = world()
        source, labels = w["places"], w["labels"]
        grid = {"holds": REGIONS, "x0": CELL_LEFT, "y1": CELL_TOP - 1, "rows": w["rows"]}
    playtime = 61 * 3600 + 23 * 60
    level = 23

    places = []
    for p in source:
        found = p["group"] in ("city", "town") or rng.random() < 0.62
        cleared = (rng.random() < 0.45) if found and p["group"] in CLEARABLE else None
        places.append(dict(p, map=p.get("map", True), found=found, cleared=cleared, new=False))
    pool = [p for p in places if p["found"] and p["group"] != "city"]
    for p in rng.sample(pool, min(6, len(pool))):
        p["new"] = True
    found = [p for p in places if p["found"]]
    holds = {}
    for p in found:
        if p["hold"] and p["map"]:  # places beyond the map belong to no hold
            holds[p["hold"]] = holds.get(p["hold"], 0) + 1
    cities = sorted(p["name"] for p in places if p["group"] == "city")
    biggest = max(holds or {None: 0}, key=lambda h: holds.get(h, 0))
    mid = labels.get(biggest) or [0, 0]
    home = min(  # the city nearest the middle of the hold with the most places (its capital, as a rule)
        (p for p in places if p["group"] == "city"),
        key=lambda p: (p["hold"] != biggest, (p["x"] - mid[0]) ** 2 + (p["y"] - mid[1]) ** 2),
    )
    atlas = {
        "markers": places,
        "holds": dict(sorted(holds.items(), key=lambda kv: -kv[1])),
        "found": len(found),
        "heard": len(places) - len(found),
        "player": {"x": home["x"] + 9000, "y": home["y"] - 6000, "place": None, "inside": False},
        "labels": labels,
        "session_known": True,
        "grid": grid,
    }

    groups, perks, new_perks = [], {}, []
    for g, names in SKILL_GROUPS.items():
        skills = []
        for k in names:
            value, session, since = SKILLS[k]
            tree = _tree(k, value)
            if k in NEW_PERK_IN:  # one perk this session, in the skills that grew most
                [st for st in tree["stars"] if st["have"]][-1]["new"] = True
            for st in tree["stars"]:
                if st["have"]:
                    perks[st["name"]] = st["have"]
                if st["new"]:
                    new_perks.append(st["name"])
            skills.append({"name": k, "value": value, "session": session, "since_start": since, "tree": tree})
        groups.append({"name": g, "skills": skills})

    sessions = 7
    timeline = []
    for i in range(24):
        f = (i + 1) / 24
        timeline.append(
            {
                "playtime": round(playtime * f),
                "level": max(1, round(level * f**0.8)),
                "skills": round(330 + (sum(v for v, _s, _t in SKILLS.values()) - 330) * f),
                "saved": _iso(now - datetime.timedelta(hours=(24 - i) * 15 - 2)),
                "save": "Save%d" % (19 + i),
            }
        )
    stats = {
        "Locations Discovered": (len(found), 9), "Dungeons Cleared": (14, 2), "Quests Completed": (21, 3),
        "Misc Objectives Completed": (58, 6), "Books Read": (164, 11), "Chests Looted": (231, 14),
        "People Killed": (96, 8), "Animals Killed": (118, 5), "Potions Mixed": (74, 9), "Weapons Made": (12, 0),
        "Armor Made": (17, 1), "Items Enchanted": (9, 2), "Gold Found": (31450, 1840),
        "Most Gold Carried": (8930, 0), "Days Passed": (48, 2),
    }  # fmt: skip
    progress = {
        "groups": groups,
        "perks": sorted(perks.items()),
        "new_perks": sorted(new_perks),
        "timeline": timeline,
        "sets": [
            {
                "title": "Lost lanterns",
                "have": 5,
                "total": 12,
                "names": [
                    "North Shore lantern",
                    "Mill lantern",
                    "Bell tower lantern",
                    "Ferry lantern",
                    "Watch lantern",
                ],
                "new": ["Watch lantern"],
            },
            {
                "title": "Ancient coins",
                "have": 7,
                "total": 20,
                "names": ["Gull coin", "Elk coin", "Owl coin", "Raven coin", "Wolf coin", "Birch coin", "Salt coin"],
                "new": [],
            },
            {
                "title": "Wardens' seals",
                "have": 2,
                "total": 6,
                "names": ["Seal of the Fen", "Seal of the Crag"],
                "new": [],
            },
        ],
        "counters": [
            {"label": "Standing Stones found", "value": 4, "total": 9, "session": 1},
            {"label": "Skill books read", "value": 23, "total": 90, "session": 2},
            {"label": "Locations Discovered", "value": len(found), "total": len(places), "session": 6},
            {"label": "Dungeons Cleared", "value": 14, "total": 40, "session": 2},
        ],
        "unique": ["Wayfarer's Boots", "The Gull-Wing Bow"],
        "stats": [{"label": k, "value": v, "session": s} for k, (v, s) in stats.items()],
        "session": {
            "from": "Save41",
            "played": 2 * 3600 + 14 * 60,
            "level_from": 22,
            "gold_from": 7410,
            "count": sessions,
        },
    }

    character = {
        "name": "Sigrun Ashfeld",
        "level": level,
        "race": "Nord",
        "sex": "female",
        "location": home["name"],
        "playtime": playtime,
        "xp": 812.0,
        "xp_needed": 1450.0,
        "save": "Save42",
        "saved": _iso(now - datetime.timedelta(hours=2)),
        "gold": 8125,
        "days": 48,
        "attributes": {"magicka": 140, "health": 260, "stamina": 230},
    }

    named = [p for p in places if p["group"] != "city" and p["map"]] or places
    quests = []
    for i, (name, cat, obj, _d) in enumerate(QUESTS):
        p = named[(i * 7) % len(named)]
        quests.append(
            {
                "name": name,
                "category": cat,
                "mod": "Northern Tales" if cat == "Wardens' Lodge" else "",
                "objectives": [
                    {"text": obj.format(P=p["name"]), "where": [{"hold": p["hold"], "places": [p["name"]]}]}
                ],
            }
        )
    journal = {
        "quests": quests,
        "stale": [
            {"name": "The Quiet Mill", "sessions": 5, "played": 9 * 3600, "or_longer": False},
            {"name": "An Unpaid Bounty", "sessions": 4, "played": 7 * 3600, "or_longer": False},
        ],
        "stale_min": 2,
        "sessions": sessions,
    }

    chronicle = []
    for n in range(sessions, 0, -1):
        end = now - datetime.timedelta(hours=2 + (sessions - n) * 26)
        played = (2 * 3600 + 14 * 60) if n == sessions else rng.randrange(3600, 4 * 3600)
        lv = level - (sessions - n)
        entry = {
            "n": n,
            "started": _iso(end - datetime.timedelta(seconds=played)),
            "ended": _iso(end),
            "save": "Save%d" % (35 + n),
            "location": rng.choice(cities) if n != sessions else home["name"],
            "saves": rng.randint(4, 12),
            "level": lv,
            "first": n == 1,
            "shots": ["demo_%d_%d.jpg" % (n, k) for k in range(rng.randint(2, 5))],
            "ended_utc": end.astimezone(datetime.UTC).replace(tzinfo=None).isoformat(),
            "played": played,
        }
        if n > 1:
            q = DONE[n % len(DONE)]
            entry.update(
                {
                    "level_from": lv - 1,
                    "summary": [
                        ["Played", "+%dh %02dm" % (played // 3600, played // 60 % 60)],
                        ["Level", "%d -> %d" % (lv - 1, lv)],
                        ["Skills", "Archery 58 -> 61, Sneak 53 -> 55, Alchemy 39 -> 42"],
                    ],
                    "sections": [
                        {
                            "title": "QUESTS",
                            "rows": [
                                [1, "completed (1):"],
                                [2, q],
                                [1, "started (1):"],
                                [2, QUESTS[n % len(QUESTS)][0]],
                            ],
                        },
                        {
                            "title": "COLLECTION",
                            "rows": [[1, "Locations Discovered   %d -> %d" % (40 + n * 5, 45 + n * 5)]],
                        },
                        {
                            "title": "STATS",
                            "rows": [
                                [1, "Books Read     %d -> %d   (+%d)" % (140 + n * 3, 144 + n * 3, 4)],
                                [1, "Chests Looted  %d -> %d   (+%d)" % (200 + n * 4, 206 + n * 4, 6)],
                            ],
                        },
                    ],
                }
            )
        chronicle.append(entry)

    rows = [
        ["OK", "masters", "all masters present (212 active plugins)", []],
        ["OK", "plugins", "64 full plugins (max 254), 148 light, in the newest save", []],
        ["OK", "plugins", "profile matches the plugins of Save42", []],
        ["OK", "skse", "last launch: all 38 SKSE plugins loaded", []],
        ["OK", "save", "Save42: script data 3.1 MB, 0 unattached instances, 4.2 MB file", []],
        ["OK", "backup", "1 new save copied to the vault (18 kept, 74 MB)", []],
        ["OK", "overwrite", "no game content in overwrite", []],
        ["OK", "co-saves", "no orphaned .skse co-saves", []],
        ["OK", "disk", "212 GB free (saves and game)", []],
        ["INFO", "updates", "4 mods have a newer version on Nexus (212 mods checked, 9 flagged)",
         ["Northern Weathers     2.1.0 -> 2.2.0", "Trail Signposts       1.4.0 -> 1.4.2",
          "Hearth Lanterns       1.6.1 -> 2.0.0", "Quiet Roads           0.9.0 -> 1.0.0"]],
    ]  # fmt: skip
    counts = {k: sum(1 for r in rows if r[0] == k) for k in ("FAIL", "WARN", "INFO")}

    saves, t = [], now - datetime.timedelta(hours=2)
    for i in range(18):
        name = ["Save%d" % (42 - i // 3), "Autosave%d" % (i // 3 % 3 + 1), "Quicksave0"][i % 3]
        saves.append(
            {
                "name": name,
                "file": "%s_DEMO.ess" % name,
                "size": 4_100_000 + rng.randrange(400_000),
                "time": _iso(t, naive=True),
                "missing": ["Old Weather Pack.esp"] if i == 15 else [],
            }
        )
        t -= datetime.timedelta(minutes=rng.randrange(25, 600))
    backups = {"folder": r"D:\Games\Skyward\save backups\Default", "count": len(saves),
               "size": sum(s["size"] for s in saves), "saves": saves, "keep_days": 14}  # fmt: skip

    return {
        "stage": "done",
        "busy": False,
        "character": character,
        "progress": progress,
        "chronicle": chronicle,
        "journal": journal,
        "preflight": {"running": False, "results": rows, "counts": counts},
        "mod_updates": [
            {"name": "Northern Weathers", "version": "2.1.0", "new_version": "2.2.0", "fileid": 1, "flags": []},
            {"name": "Trail Signposts", "version": "1.4.0", "new_version": "1.4.2", "fileid": 2, "flags": []},
            {"name": "Hearth Lanterns", "version": "1.6.1", "new_version": "2.0.0", "fileid": 3, "flags": ["major"]},
            {"name": "Quiet Roads", "version": "0.9.0", "new_version": "1.0.0", "fileid": None, "flags": ["major"]},
        ],
        "mod_update_job": None,
        "backups": backups,
        "atlas": atlas,
        "recap": None,
        "modlist": {
            "autoload": True,  # as if Start On Save were installed: Home offers Main menu
            "mods": 186,
            "newest": MODS[0],
            "newest_at": _iso(now - datetime.timedelta(days=1), naive=True),
        },
        "watching": False,
        "game_running": False,
        "errors": [],
        "checks_at": now.isoformat(),
        "nosave": False,
        "app_update": None,
        "prewarm": None,
        "has_diary": True,
        "priorities": {
            "updated": _iso(now, naive=True)[:10],
            "items": [
                {
                    "name": quests[0]["name"],
                    "where": "%s, %s" % (named[0]["name"], named[0]["hold"]),
                    "note": "Picks up the main story again.",
                    "choice": False,
                    "tier": "Tier 1",
                },
                {
                    "name": quests[4]["name"],
                    "where": named[28 % len(named)]["hold"],
                    "note": "Opens the lodge's armoury.",
                    "choice": False,
                    "tier": "Tier 1",
                },
                {
                    "name": quests[2]["name"],
                    "where": named[14 % len(named)]["name"],
                    "note": "Short, and on the way.",
                    "choice": True,
                    "tier": "Tier 2",
                },
            ],
            "more": 4,
        },
    }


def state():
    """The demo's /api/state (a fresh copy each time; the page never changes it, but the server might)."""
    import copy

    return copy.deepcopy(_state())


# ------------------------------------------------------------------------------------------ pictures
@lru_cache(maxsize=1)
def map_jpg():
    """The island drawn as a map: sea, shaded land, snow on the heights, a dark coastline."""
    from PIL import Image, ImageChops, ImageFilter

    w = world()
    size = (MAP_META["width"], MAP_META["height"])
    base = w["height"].resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(2))
    sea = w["sea"]
    land = base.point(lambda v: 255 if v > sea else 0)
    relief = _noise(random.Random(13), size, ((16, 0.45), (40, 0.3), (90, 0.25)))
    h = Image.composite(Image.blend(base, relief, 0.3).point(lambda v: v + 25), base, land)  # hills on land only
    h = h.filter(ImageFilter.GaussianBlur(1.5))

    def ramp(v, stops):
        for (a, ca), (b, cb) in itertools.pairwise(stops):
            if v <= b:
                k = (v - a) / max(1, b - a)
                return tuple(round(x + (y - x) * k) for x, y in zip(ca, cb, strict=True))
        return stops[-1][1]

    stops = [(0, (14, 20, 27)), (sea - 30, (24, 34, 42)), (sea, (44, 56, 63)), (sea + 1, (96, 92, 78)),
             (sea + 40, (128, 120, 100)), (sea + 75, (150, 146, 134)), (sea + 95, (214, 214, 210)), (255, (236, 236, 232))]  # fmt: skip
    lut = [ramp(v, stops) for v in range(256)]
    rgb = Image.merge("RGB", [h.point([c[i] for c in lut]) for i in range(3)])
    shade = h.filter(ImageFilter.EMBOSS).point(lambda v: max(0, min(255, round(210 + (v - 128) * 4))))
    lit = ImageChops.multiply(rgb, Image.merge("RGB", [shade] * 3))
    out = Image.composite(lit, rgb, land)
    coast = land.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(3))
    out = Image.composite(Image.new("RGB", size, (20, 24, 26)), out, coast.point(lambda v: 150 if v else 0))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=84)
    return buf.getvalue()


SKIES = [  # top, horizon, far ridge, near ridge
    ((18, 24, 38), (120, 108, 112), (64, 66, 82), (14, 16, 22)),
    ((10, 14, 24), (52, 66, 88), (38, 46, 62), (8, 10, 14)),
    ((42, 46, 54), (150, 140, 122), (84, 86, 90), (22, 24, 26)),
    ((26, 22, 34), (168, 112, 86), (72, 58, 66), (16, 12, 16)),
]


@lru_cache(maxsize=64)
def landscape(seed, width, height, dark=False):
    """Mountains under a sky, drawn from a seed: stands in for backdrops and in-game screenshots. JPEG bytes."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(seed)
    top, horizon, far, near = rng.choice(SKIES)
    img = Image.new("RGB", (width, height))
    d = ImageDraw.Draw(img)
    for y in range(height):
        k = min(1.0, y / (height * 0.75))
        d.line([(0, y), (width, y)], fill=tuple(round(a + (b - a) * k**1.6) for a, b in zip(top, horizon, strict=True)))
    glow = Image.new("L", (width, height))
    gx, gy, gr = rng.uniform(0.2, 0.8) * width, height * rng.uniform(0.35, 0.55), width * 0.25
    ImageDraw.Draw(glow).ellipse([gx - gr, gy - gr / 2, gx + gr, gy + gr / 2], fill=90)
    img = Image.composite(
        Image.new("RGB", (width, height), horizon), img, glow.filter(ImageFilter.GaussianBlur(width / 12))
    )
    layers = 4
    for i in range(layers):
        k = i / (layers - 1)
        colour = tuple(round(a + (b - a) * k) for a, b in zip(far, near, strict=True))
        base = height * (0.5 + 0.13 * i)
        amp = height * (0.22 - 0.03 * i)
        pts = [rng.random() for _ in range(9 + i * 3)]
        ridge = []
        for x in range(0, width + 8, 8):
            f = x / width * (len(pts) - 1)
            j = int(f)
            t = f - j
            a, b = pts[j], pts[min(j + 1, len(pts) - 1)]
            v = a + (b - a) * (3 * t * t - 2 * t * t * t)
            v += 0.08 * math.sin(x / width * (20 + 9 * i) + i)
            ridge.append((x, base - amp * v))
        layer = Image.new("L", (width, height))
        ImageDraw.Draw(layer).polygon(ridge + [(width, height), (0, height)], fill=255)
        if i < layers - 1:
            layer = layer.filter(ImageFilter.GaussianBlur(1.5 * (layers - i)))
        img = Image.composite(Image.new("RGB", (width, height), colour), img, layer)
    if dark:
        img = img.point(lambda v: round(v * 0.8))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@lru_cache(maxsize=64)
def picture(seed, width, height):
    """A save or session screenshot: one of the player's own backdrops, cropped, or drawn mountains. JPEG bytes."""
    import glob

    files = sorted(glob.glob(os.path.join(ASSETS, "bg", "*.jpg")))
    if not files:
        return landscape(seed, width, height)
    from PIL import Image, ImageOps

    im = ImageOps.fit(Image.open(random.Random(seed).choice(files)).convert("RGB"), (width, height))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@lru_cache(maxsize=1)
def emblem_png():
    """A plain emblem (a ring around a four-pointed star) in place of the game's."""
    from PIL import Image, ImageDraw

    s = 512
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = (233, 229, 218, 255)
    d.ellipse([40, 40, s - 40, s - 40], outline=ink, width=12)
    d.ellipse([78, 78, s - 78, s - 78], outline=(233, 229, 218, 120), width=4)
    c, r, n = s / 2, 150, 38
    star = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rad = r if i % 2 == 0 else n
        star.append((c + rad * math.cos(a), c + rad * math.sin(a)))
    d.polygon(star, fill=ink)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@lru_cache(maxsize=1)
def fog_png():
    from PIL import ImageFilter

    img = _noise(random.Random(9), (1024, 512), ((4, 0.5), (9, 0.3), (18, 0.2))).filter(ImageFilter.GaussianBlur(8))
    buf = io.BytesIO()
    img.point(lambda v: max(0, (v - 90) * 2)).save(buf, "PNG")
    return buf.getvalue()


def marker_svg(name):
    """A plain map marker: a ring for settlements, a diamond for the rest; hollow when only heard of."""
    m = re.match(r"(\d+)(u?)\.svg$", name)
    if not m:
        return None
    kind, heard = int(m.group(1)), bool(m.group(2))
    fill = 'fill="none"' if heard else 'fill="#e9e5da"'
    if kind in (2, 3) or kind >= 35:
        shape = '<circle cx="16" cy="16" r="8" %s stroke="#e9e5da" stroke-width="2.5"/>' % fill
        if not heard:
            shape += '<circle cx="16" cy="16" r="3.5" fill="#1b1d20"/>'
    else:
        shape = '<path d="M16 8 L24 16 L16 24 L8 16Z" %s stroke="#e9e5da" stroke-width="2"/>' % fill
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<g stroke-linejoin="round" filter="drop-shadow(0 0 1.5px #000)">%s</g></svg>' % shape
    ).encode()


# ------------------------------------------------------------------------------------------- routes
def get(path):
    """(status, bytes, content type) for a GET the demo answers itself, or None to let the server answer."""
    from urllib.parse import parse_qs, unquote, urlparse

    url = urlparse(path)
    p = unquote(url.path)
    if p.startswith("/api/state"):
        return 200, json.dumps(state()).encode(), "application/json"
    if p == "/api/thumb.png":
        return 200, picture("home", 640, 360), "image/jpeg"
    if p == "/api/shot":
        q = parse_qs(url.query)
        name = q.get("n", [""])[0]
        if not re.fullmatch(r"demo_\d+_\d+\.jpg", name):
            return 404, b"{}", "application/json"
        width = max(120, min(1920, int(q.get("w", ["360"])[0] or 360)))
        return 200, picture(name, width, width * 9 // 16), "image/jpeg"
    if not p.startswith("/assets/"):
        return None
    rel = p[len("/assets/") :]
    if rel.startswith("game/map/") and real_map():  # the player's map, markers and all
        return None
    if not rel.startswith("game/map/") and have(rel):  # the player's fonts, sounds, backdrops, emblem
        return None
    if p == "/assets/game/map/tamriel.json":
        return 200, json.dumps(MAP_META).encode(), "application/json"
    if p == "/assets/game/map/tamriel.jpg":
        return 200, map_jpg(), "image/jpeg"
    if p.startswith("/assets/game/map/markers/"):
        svg = marker_svg(p.rsplit("/", 1)[1])
        return (200, svg, "image/svg+xml") if svg else (404, b"", "text/plain")
    m = re.fullmatch(r"/assets/bg/(bg\d+)\.jpg", p)
    if m:
        return 200, landscape(m.group(1), 1920, 1080), "image/jpeg"
    if p == "/assets/emblem.png":
        return 200, emblem_png(), "image/png"
    if p == "/assets/fog.png":
        return 200, fog_png(), "image/png"
    if p.startswith("/assets/game/"):  # fonts and sounds when the game's are not built: none
        return 404, b"", "text/plain"
    return None


QUIET = {  # POSTs that would touch the game, the saves, the vault or Explorer: answered, nothing done
    "/api/launch": {"ok": True, "dry": True, "demo": True},
    "/api/reload": {"ok": True},
    "/api/backup": {"ok": True, "copied": 0, "pruned": 0},
    "/api/restore": {"ok": True, "dry": True},
    "/api/open": {"ok": False, "error": "Not in the demo."},
    "/api/app-update": {"ok": False, "error": "Not in the demo."},
    "/api/mod-update": {"ok": False, "error": "Not in the demo."},
    "/api/mod-update/cancel": {"ok": True},
}


def post(path):
    """The JSON answer for a POST the demo takes over, or None to let the server answer."""
    return QUIET.get(path)
