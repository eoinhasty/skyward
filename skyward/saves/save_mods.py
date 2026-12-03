r"""'mods' section of save_report.py: has the content each mod adds ever started in this playthrough?

For every plugin in the save: its journal quests (named, with log entries or objectives) and its named interior
cells, against what the save shows you've seen - a quest with a journal entry / shown objective / completion, an
interior with saved map / detach data (you've been inside;
CC homes that reuse Update.esm placeholder cells count under Update.esm, so they are not seen here). Spoiler-free: only counts, never quest or place names.
A mod with nothing seen after many hours is either waiting on a trigger you haven't hit yet (a note, a courier,
a location) or not working - worth a look in xEdit / the mod page. Mods that only add items, armour or textures
have no quests or interiors and are not listed."""

import os

from .. import paths

SKIP = {"skyrim.esm", "update.esm"}
OBJ_SEEN = {1, 2, 3, 4, 5}  # displayed / completed / failed objective states


def plugin_mods(profile="Default"):
    """{plugin file name lower: MO2 mod name} for the enabled mods of a profile."""
    out = {}
    for mod in paths.enabled_mods(profile):
        d = os.path.join(paths.MODS, mod)
        try:
            for f in os.listdir(d):
                if f.lower().endswith((".esp", ".esm", ".esl")):
                    out.setdefault(f.lower(), mod)  # enabled_mods is highest priority first
        except OSError:
            pass
    return out


def content_data(s, lo, sr):
    """[(plugin, mod name, quests seen, quests total, places seen, places total)] for plugins that add either."""
    qforms = {fid: (cflags, data) for fid, _t, cflags, _v, data in s.change_forms({8}) if fid is not None}
    # 0x80000000 seen (map fog) data, 0x40000000 detach time: only cells you've been in. A bare 0x2 (name
    # changed) is a script renaming a cell you may never have entered (Dragonborn's Raven Rock houses).
    visited = {fid for fid, _t, fl, _v, _d in s.change_forms({6}) if fl & 0xC0000000}
    mods = plugin_mods()
    rows = []
    for name in list(s.plugins) + list(s.light_plugins):
        if name.lower() in SKIP:
            continue
        p = lo.plugin(name)
        if not p.buf:
            continue
        own = len(p.masters)
        q_total = q_seen = 0
        for low, q in sr.quest_records(lo, name).items():
            if not q.name or not (q.log_stages or q.objectives):
                continue
            q_total += 1
            hit = qforms.get(lo.runtime_id(name, (own << 24) | low))
            st = sr.quest_state(hit[1], hit[0]) if hit else None
            if st:
                qf, stages, objs = st
                if qf & 0x42 or {k for k, v in stages.items() if v} & q.log_stages or set(objs.values()) & OBJ_SEEN:
                    q_seen += 1
        c_total = c_seen = 0
        for fid, _fl, subs in p.records("CELL"):
            if fid >> 24 != own or "FULL" not in subs:
                continue
            data = subs.get("DATA", [b"\0"])[0]
            if not data[0] & 0x1:  # not an interior
                continue
            c_total += 1
            if lo.runtime_id(name, fid) in visited:
                c_seen += 1
        if q_total or c_total:
            mod = mods.get(name.lower()) or (
                "Creation Club / DLC (game Data)"
                if name.lower().startswith(("cc", "dawnguard", "dragonborn", "hearthfires"))
                else "?"
            )
            rows.append((name, mod, q_seen, q_total, c_seen, c_total))
    return rows


def never_started(rows):
    return [r for r in rows if r[2] == 0 and r[4] == 0]


def mod_content(s, lo, sr):
    rows = content_data(s, lo, sr)
    played = sr.playtime(s.header["game_time"]) if hasattr(sr, "playtime") else s.header["game_time"]
    nothing = never_started(rows)
    yield "Journal quests and named interiors each plugin adds, and how many you've started / been inside."
    yield "Counts only - no names, so nothing is spoiled. Playtime: %s." % played
    yield ""
    yield "NOTHING SEEN YET (%d) - a trigger you haven't reached, or a mod that isn't working" % len(nothing)
    for name, mod, _qs, qt, _cs, ct in sorted(nothing, key=lambda r: r[0].lower()):
        yield "  %-44s %-38s quests 0/%-3d interiors 0/%d" % (name[:44], mod[:38], qt, ct)
    yield ""
    yield "STARTED (%d)" % (len(rows) - len(nothing))
    for name, mod, qs, qt, cs, ct in sorted((r for r in rows if r not in nothing), key=lambda r: r[0].lower()):
        yield "  %-44s %-38s quests %d/%-3d interiors %d/%d" % (name[:44], mod[:38], qs, qt, cs, ct)
