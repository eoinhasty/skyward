r"""Report on a Skyrim SE save (read-only; safe while the game runs - the save is copied first).

Run:  python -I save_report.py [section ...] [--save PATH_OR_NUMBER] [--all-quests]
Sections (default: all of them, in this order):
  summary   name, level, race, location, playtime, in-game clock, XP
  build     skills, perks, equipped gear, poisons, spells and shouts
  inventory all carried items with quantities and equipped markers
  enchant   learned enchantments, and carried gear that would teach a new one if disenchanted
  followers follower counts, current follower + adopted pet inventories, horses, home ownership
  stats     the in-game General Stats (non-zero values)
  quests    active quests with current objectives, then completed / ended / failed quests
  collection  spoiler-free collector progress: artifacts, masks, claws, gems, stones, horses, pets,
            skill books, unique gear owned (found items named, missing ones only counted)
  farm      Goldenhills Plantation: upgrades, prices and planted crops
  vendors   gold each merchant holds now (traded-with first) and full amounts for the rest
  health    save size, script (Papyrus) load, unattached script instances, heaviest mods
  plugins   plugin list stored in the save, flagging any missing from the Default profile now
  scripts   busiest scripts; with --script NAME, that script's stored variables
  changes   (only when asked for, not part of 'all') what changed since the last save of your previous
            play session: playtime, level, skills, perks, gold, quests, collection, stats, items.
            --since 6 | quick | auto | 3h | 2d | start picks another baseline (see save_changes.py)
  next      (only when asked for) what to do next: open objectives grouped by the hold their quest markers
            are in, and quests with no progress for 2+ play sessions (see save_plan.py)
  diary     (only when asked for) rebuild Playthrough Log.md in the reports folder, one entry per play session
            ('changes' and 'next' rebuild it too)
  mods      (only when asked for) per mod: journal quests started / named interiors entered, counts only;
            flags mods whose content never started (see save_mods.py)
--script NAME  show one script's variables (e.g. --script ccvsvsse004_farmmodmanagerscript)
--save    a path, a save number (6 -> Save6_...), quick / auto / auto2 (newest match), default = newest save
--all-quests  also list background quests (no journal category) in 'quests'
Output is also written to <section>.txt in the reports folder (newest run only)."""

import collections
import datetime
import io
import math
import os
import re
import struct
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tools folder
import paths  # noqa: E402  (first: it puts the other tools folders on the path)

import ess  # noqa: E402
import save_build_details  # noqa: E402
import save_changes  # noqa: E402
import save_collection  # noqa: E402
import save_enchant  # noqa: E402
import save_mods  # noqa: E402
import save_plan  # noqa: E402
import skydata  # noqa: E402
from ess import misc_stats, saved_globals  # noqa: E402

# the report sections in their own modules; names other tools use as sr.<name> are imported here as well
from save_farm import farm  # noqa: E402
from save_followers import followers  # noqa: E402
from save_health import health, health_numbers, plugin_diff, plugins, profile_plugins, scripts  # noqa: E402,F401
from save_quests import quest_data, quest_records, quest_state, quests  # noqa: E402,F401
from save_vendors import vendors  # noqa: E402

OUT_DIR = paths.REPORTS
SECTIONS = [
    "summary",
    "build",
    "inventory",
    "enchant",
    "followers",
    "stats",
    "quests",
    "collection",
    "farm",
    "vendors",
    "health",
    "plugins",
    "scripts",
]
EXTRA_SECTIONS = ["changes", "next", "diary", "mods"]  # only run when named
STAT_CATS = {0: "General", 1: "Quests", 2: "Combat", 3: "Magic", 4: "Crafting", 5: "Crime", 6: "DLC"}


def pick_save(arg):
    if not arg:
        return ess.latest()
    if os.path.exists(arg):
        return arg
    m = re.fullmatch(r"(?i)(quick|auto)?(\d*)", arg)
    if m and arg:
        prefix = {"quick": "Quicksave", "auto": "Autosave", None: "Save"}[m.group(1) and m.group(1).lower()]
        c = sorted(
            (
                f
                for f in os.listdir(ess.SAVES)
                if f.endswith(".ess") and re.match(r"%s%s_" % (prefix, m.group(2) or r"\d+"), f)
            ),
            key=lambda f: os.path.getmtime(os.path.join(ess.SAVES, f)),
        )
        if c:
            return os.path.join(ess.SAVES, c[-1])  # newest match (e.g. 'auto' = most recent autosave)
    sys.exit("save not found: %s" % arg)


# ------------------------------------------------------------------------------------- summary
def summary(s, lo):
    h = s.header
    when = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=h["filetime"] // 10)
    stats = misc_stats(s)
    yield "Save       %s" % os.path.basename(s.path)
    yield "Saved      %s (UTC)" % when.strftime("%Y-%m-%d %H:%M")
    yield "Character  %s, level %d %s %s" % (
        h["name"],
        h["level"],
        "female" if h["sex"] else "male",
        h["race"].replace("Race", ""),
    )
    yield "XP         %.0f / %.0f to level %d (%.0f%%)" % (
        h["xp"],
        h["xp_needed"],
        h["level"] + 1,
        100 * h["xp"] / max(h["xp_needed"], 1),
    )
    yield "Location   %s" % h["location"]
    hour = dict(saved_globals(s)).get(0x38)  # Skyrim.esm GameHour
    if hour is not None and 0 <= hour < 24:
        hours, minutes = divmod(int(hour * 60), 60)
        yield "Game clock %02d:%02d" % (hours, minutes)
    else:
        yield "Game clock unavailable"
    yield "Playtime   %s" % playtime(h["game_time"])
    yield "Game days  %s passed" % stats.get("Days Passed", "?")


def playtime(t):
    parts = t.split(".")
    if len(parts) == 3:
        return "%sh %sm %ss" % tuple(int(p) for p in parts)
    return t


# --------------------------------------------------------------------------------------- stats
def stats(s, lo):
    by = collections.defaultdict(list)
    for name, (cat, val) in misc_stats(s, True).items():
        if val and not name.startswith(("Favorite", "Num")):
            by[cat].append((name, val))
    for cat in sorted(by):
        yield "%s:" % STAT_CATS.get(cat, cat)
        for name, val in sorted(by[cat]):
            yield "  %-34s %d" % (name, val)


# --------------------------------------------------------------------------------------- build
SKILLS = (
    "One-Handed",
    "Two-Handed",
    "Archery",
    "Block",
    "Smithing",
    "Heavy Armor",
    "Light Armor",
    "Pickpocket",
    "Lockpicking",
    "Sneak",
    "Alchemy",
    "Speech",
    "Alteration",
    "Conjuration",
    "Destruction",
    "Illusion",
    "Restoration",
    "Enchanting",
)


def player_skills(s, data):
    """Find the player skill array using the XP values duplicated in the save header."""
    header = s.header
    marker = struct.pack("<ffI", header["xp"], header["xp_needed"], len(SKILLS))
    row = struct.Struct("<fffI")
    matches = []
    start = data.find(marker)
    while start >= 0:
        first = start + len(marker)
        end = first + row.size * len(SKILLS)
        if end <= len(data):
            rows = list(row.iter_unpack(data[first:end]))
            if all(
                0 <= rank <= 255
                and rank.is_integer()
                and math.isfinite(xp)
                and xp >= 0
                and math.isfinite(goal)
                and goal > 0
                and legendary <= 10000
                for rank, xp, goal, legendary in rows
            ):
                matches.append((end, rows))
        start = data.find(marker, start + 1)
    return matches[0] if len(matches) == 1 else (None, [])


def player_perks(s, data, start, known):
    """Validate the ranked perk list against the adjacent list of tracked perks."""
    matches = []
    for offset in range(start, len(data) - 1):
        r = ess.R(data, offset)
        count = r.vsval()
        end = r.o + 4 * count
        if not 8 <= count <= len(known) or end >= len(data):
            continue
        if s.resolve(r.refid()) not in known:
            continue
        r.o -= 3
        ranks = {}
        for _ in range(count):
            fid = s.resolve(r.refid())
            rank = r.u8()
            if fid not in known or fid in ranks or not rank:
                break
            ranks[fid] = rank
        if len(ranks) != count:
            continue
        tracked = r.vsval()
        # A few ranked perks can be missing from the tracked list (seen: 0, 1 and 2).
        if not count - 4 <= tracked <= count or r.o + 3 * tracked > len(data):
            continue
        refs = {s.resolve(r.refid()) for _ in range(tracked)}
        if len(refs) == tracked and refs <= ranks.keys():
            matches.append(ranks)
    return matches[0] if len(matches) == 1 else None


def perk_records(s, lo):
    perks, trees = {}, {}
    for name in (*s.plugins, *s.light_plugins):
        plugin = lo.plugin(name)
        for fid, flags, subs in plugin.records("PERK"):
            fid = lo.runtime_id(name, fid)
            if fid is None:
                continue
            if flags & 0x20:
                perks.pop(fid, None)
                continue
            label = plugin.text(subs.get("FULL", [None])[0])
            following = subs.get("NNAM")
            successor = lo.runtime_id(name, struct.unpack("<I", following[0])[0]) if following else None
            perks[fid] = (label, successor)
        for fid, flags, subs in plugin.records("AVIF"):
            if not subs.get("PNAM") and not flags & 0x20:
                # An override without a tree can also remove the previous tree.
                if not subs.get("AVSK"):
                    continue
            fid = lo.runtime_id(name, fid)
            trees[fid] = (
                []
                if flags & 0x20
                else [
                    lo.runtime_id(name, struct.unpack("<I", node)[0])
                    for node in subs.get("PNAM", [])
                    if len(node) == 4 and any(node)
                ]
            )
    return perks, trees


def player_actor_data(s):
    return next((data for fid, _, _, _, data in s.change_forms({1}) if fid == 0x14), b"")


def inventory(s, lo):
    yield from save_build_details.inventory(s, lo, player_actor_data(s))


def skill_rows(s, data):
    """-> (end offset of the skill block or None, [(rank, xp, goal, legendary)] in SKILLS order)."""
    end, rows = player_skills(s, data)
    # The skill-XP block can lag a point behind after trainer sessions; the base actor values
    # match the game's "Skill Increases" stat, so prefer them for the level.
    av_base, _ = save_build_details.actor_values(data)
    if rows and av_base:
        rows = [
            (av_base.get(av, rank), xp, goal, legendary)
            for av, (rank, xp, goal, legendary) in zip(save_build_details.AV_SKILLS, rows)
        ]
    return end, rows


def selected_perks(s, lo, data, end):
    """-> {perk label: rank} for skill-tree perks, or None if the perk layout isn't recognized."""
    perks, trees = perk_records(s, lo) if end is not None else ({}, {})
    ranks = player_perks(s, data, end, perks) if end is not None else None
    if ranks is None:
        return None
    selected = {}
    for roots in trees.values():
        for root in roots:
            fid, tier, seen = root, 1, set()
            while fid in perks and fid not in seen:
                seen.add(fid)
                label, successor = perks[fid]
                if fid in ranks and label:
                    selected[label] = max(selected.get(label, 0), tier, ranks[fid])
                fid, tier = successor, tier + 1
    return selected


def build(s, lo):
    h = s.header
    yield "%s, level %d %s" % (h["name"], h["level"], h["race"].replace("Race", ""))
    data = player_actor_data(s)
    end, rows = skill_rows(s, data)
    yield from save_build_details.attribute_lines(data, h["level"])
    yield ""
    if rows:
        yield "Skills:"
        for name, (rank, xp, goal, legendary) in zip(SKILLS, rows):
            yield "  %-14s %3d   %5.1f%% to next rank%s" % (
                name,
                rank,
                100 * xp / goal,
                ("   Legendary x%d" % legendary) if legendary else "",
            )
    else:
        yield "Skills: player skill layout not recognized in this save."
    yield ""
    selected = selected_perks(s, lo, data, end)
    if selected is None:
        yield "Perks: player perk layout not recognized in this save."
    else:
        yield "Skill-tree perks:"
        if selected:
            for label, rank in sorted(selected.items()):
                yield "  %-25s rank %d" % (label, rank)
        else:
            yield "  None"
    counters = misc_stats(s)
    yield ""
    skills_start = end - struct.calcsize("<fffI") * len(SKILLS) if end is not None else None
    yield from save_build_details.details(s, lo, data, skills_start, counters)
    yield ""
    for label in (
        "Skill Increases",
        "Training Sessions",
        "Spells Learned",
        "Shouts Unlocked",
        "Sneak Attacks",
        "Poisons Mixed",
    ):
        if label in counters:
            yield "  %-25s %d" % (label, counters[label])


# -------------------------------------------------------------------------------------- driver
def main():
    args = sys.argv[1:]
    save_arg = None
    if "--save" in args:
        i = args.index("--save")
        save_arg = args[i + 1]
        del args[i : i + 2]
    since = None
    if "--since" in args:
        i = args.index("--since")
        since = args[i + 1]
        del args[i : i + 2]
        if not [a for a in args if not a.startswith("--")]:
            args.append("changes")
    script_name = None
    if "--script" in args:
        i = args.index("--script")
        script_name = args[i + 1]
        del args[i : i + 2]
        if not [a for a in args if not a.startswith("--")]:
            args.append("scripts")
    all_q = "--all-quests" in args
    args = [a for a in args if not a.startswith("--")]
    bad = [a for a in args if a not in SECTIONS + EXTRA_SECTIONS]
    if bad:
        sys.exit("unknown section(s) %s; choose from %s" % (bad, ", ".join(SECTIONS + EXTRA_SECTIONS)))
    want = args or SECTIONS
    s = ess.Save(pick_save(save_arg))
    lo = skydata.LoadOrder(s)
    os.makedirs(OUT_DIR, exist_ok=True)
    funcs = {
        "summary": summary,
        "build": build,
        "inventory": inventory,
        "enchant": lambda s, lo: save_enchant.enchant(s, lo, player_actor_data(s)),
        "followers": followers,
        "stats": stats,
        "collection": lambda s, lo: save_collection.collection(s, lo, player_actor_data(s)),
        "quests": lambda s, lo: quests(s, lo, all_q),
        "health": health,
        "plugins": plugins,
        "farm": farm,
        "vendors": vendors,
        "scripts": lambda s, lo: scripts(s, lo, script_name),
        "changes": lambda s, lo: save_changes.changes(s, lo, sys.modules[__name__], since),
        "next": lambda s, lo: save_plan.next_up(s, lo, sys.modules[__name__]),
        "diary": lambda s, lo: save_plan.diary(s, lo, sys.modules[__name__]),
        "mods": lambda s, lo: save_mods.mod_content(s, lo, sys.modules[__name__]),
    }
    failed = []
    for sec in want:
        buf = io.StringIO()
        title = "== %s ==" % sec.upper()
        print(title)
        buf.write(title + "\n")
        try:
            for line in funcs[sec](s, lo):
                print(line)
                buf.write(line + "\n")
        except Exception:  # one broken section (new mod, odd save layout) must not hide the others
            err = traceback.format_exc()
            print(err, end="")
            buf.write(err)
            failed.append(sec)
        print()
        with open(os.path.join(OUT_DIR, sec + ".txt"), "w", encoding="utf-8") as f:
            f.write(buf.getvalue())
    if failed:
        sys.exit("FAILED sections: %s (traceback printed under each)" % ", ".join(failed))


if __name__ == "__main__":
    main()
