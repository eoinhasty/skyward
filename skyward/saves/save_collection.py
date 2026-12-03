"""Collection progress for the 'collection' section of save_report.py (read-only, spoiler-free).

Found items are named; anything not found yet is only counted.
"Owned" = carried by the player, or kept inside a player home: chests, mannequins, and items set on
racks, plaques, shelves or the floor (a home = a cell whose location has the LocTypePlayerHouse keyword,
which the player has been inside).
Not seen: items in other containers (follower inventories, non-home chests).
"""

import collections
import re
import struct

from . import ess, skydata
from . import save_build_details as bd

# (label, [item editor ids that count], quest editor id that also counts once completed)
DAEDRIC = [
    ("Azura", ["DA01SoulGemAzurasStar", "DA01SoulGemBlackStar"], None),
    ("Boethiah", ["DA02Armor"], None),
    ("Clavicus Vile", ["ClavicusVileMask"], None),
    ("Hermaeus Mora", ["DA04OghmaInfinium"], "DA04"),  # the book vanishes once read
    ("Hircine", ["DA05HircinesRing", "DA05HircinesRingCursed", "DA05SaviorsHide"], None),
    ("Malacath", ["DA06Volendrung"], None),
    ("Mehrunes Dagon", ["DA07MehrunesRazor"], None),
    ("Mephala", ["DA08EbonyBlade", "DA08RealEbonyBlade"], None),
    ("Meridia", ["DA09Dawnbreaker"], None),
    ("Molag Bal", ["DA10MaceofMolagBal"], None),
    ("Namira", ["DA11RingofNamira"], None),
    ("Peryite", ["DA13Spellbreaker"], None),
    ("Sanguine", ["DA14SanguineRose"], None),
    ("Sheogorath", ["DA15Wabbajack", "dunBluePalaceWabbajack"], None),
    ("Vaermina", ["DA16SkullofCorruption"], None),
]
MASKS = [
    (e, [e], None)
    for e in (
        "ArmorDragonPriestMaskUltraHelmet",
        "ArmorDragonPriestMaskWoodHelmet",
        "ArmorDragonPriestMaskSteelHelmet",
        "ArmorDragonPriestMaskMarbleHelmet",
        "ArmorDragonPriestMaskIronHelmet",
        "ArmorDragonPriestMaskOrichalumHelmet",
        "ArmorDragonPriestMaskBronzeHelmet",
        "ArmorDragonPriestMaskCorondrumHelmet",
        "ArmorDragonPriestMaskEbonyHelmet",
        "ArmorDragonPriestMaskMoonstoneHelmet",
        "DLC2ArmorAcolyteMaskFrost",
        "DLC2ArmorAcolyteMaskFire",
        "DLC2ArmorAcolyteMaskShock",
    )
] + [("Miraak", ["DLC2MiraakMaskNew", "DLC2MKMiraakMask*"], None)]
TRIBUNAL = [
    (e, [e], None)
    for e in (
        "ccASVSSE001_ArmorVivecMask",
        "ccASVSSE001_ArmorAlmalexiaMask",
        "ccASVSSE001_ArmorSothaSilMask",
        "ccASVSSE001_ArmorDagothUrMask",
    )
]
CLAWS = [
    (e, [e], None)
    for e in (
        "dunReachwaterRockEmeraldDragonClaw",
        "dunYngolBarrowCoralClaw",
        "dunFolgunthurIvoryDragonClaw",
        "dunSkuldafnDiamondClaw",
        "dunValthumeIronClaw",
        "dunForelhostGlassClaw",
        "FFI01Claw",
        "dunDeadMensRubyDragonClaw",
        "dunKorvanjundEbonyDragonClaw",
    )
] + [("Golden Claw", ["MS13GoldenClaw"], "MS13")]  # handed back to its owner when the quest ends
BLACK_BOOKS = [("DLC2BlackBook%02d" % i, ["DLC2BlackBook%02d" % i], None) for i in range(1, 8)]
ITEM_SETS = [
    ("Daedric artifacts", DAEDRIC),
    ("Dragon Priest masks", MASKS),
    ("Dragon claws", CLAWS),
    ("Black Books (Solstheim)", BLACK_BOOKS),
    ("Tribunal masks (Creation Club)", TRIBUNAL),
]
STANDING_STONES = 13

# Generic "unique gear" filter: named, enchanted, not built from a template, not in any levelled
# list. Too noisy for a total, so only owned ones are listed. Editor ids that slip through:
NOT_UNIQUE = re.compile(
    r"(?i)trap|bound|summoned|^cr|unplayable|np$|fake|skin|template|^ench|"
    r"outfit|robes$|cultist|guard|^clothes|^dbclothes|thieves|^dlc2tgarmor"
)


def _edid(subs):
    return skydata.edid(subs)


def _keywords(order, owner, subs):
    raw = subs.get("KWDA", [b""])[0]
    return {order.runtime_id(owner, k) for k in struct.unpack("<%dI" % (len(raw) // 4), raw)}


def any_inventory(save, data, forms, worn_out=None):
    """Longest valid inventory list anywhere in a container/actor change form (no fixed layout).
    Pass a set as worn_out to collect the items flagged as worn (ExtraWorn / ExtraWornLeft)."""
    best = best_worn = None
    for offset in range(len(data)):
        r = ess.R(data, offset)
        try:
            count = r.vsval()
            if not 0 < count <= (len(data) - r.o) // 8 or (best and count <= len(best)):
                continue
            entries, worn = [], set()
            for _ in range(count):
                fid = save.resolve(r.refid())
                delta, groups = r.i32(), r.vsval()
                if not fid or (fid >> 24 != 0xFF and forms.get(fid, (None,))[0] not in bd.ITEM_TYPES) or groups > 64:
                    raise ValueError
                for _ in range(groups):
                    for _ in range(r.vsval()):
                        kind = r.u8()
                        if kind == 153:
                            r.refid()
                            r.refid()
                            r.i32()
                        elif kind == 136:
                            r.take(7 * r.vsval())
                        elif kind == 37:
                            r.f32()
                        elif kind in bd.EXTRA_SIZES:
                            if kind in (22, 23):
                                worn.add(fid)
                            r.take(bd.EXTRA_SIZES[kind])
                        else:
                            raise ValueError
                entries.append((fid, delta))
            if r.o <= len(data):
                best, best_worn = entries, worn
        except (IndexError, ValueError, struct.error):
            continue
    if worn_out is not None and best_worn:
        worn_out.update(best_worn)
    return best or []


class Homes:
    """Which cells are player homes, by the LocTypePlayerHouse keyword on the cell's location.
    Only homes the player has been inside count: unvisited homes (no CELL change form in the save)
    still hold their own starting loot, which is not the player's."""

    def __init__(self, save, order):
        self.order, self._cells = order, {}
        self.visited = {fid for fid, *_ in save.change_forms({6})}
        self.keyword = next(
            (
                order.runtime_id("Skyrim.esm", local)
                for local, _, subs in order.plugin("Skyrim.esm").records("KYWD")
                if _edid(subs) == "LocTypePlayerHouse"
            ),
            None,
        )

    def name(self, ref):
        """Display name of the home a placed reference sits in, or None when it is not in a home.
        The plugin that placed the reference is asked first: Creation Club homes reuse placeholder
        cells from Update.esm and add the location in their own override of the cell."""
        owner, low = self.order.owner(ref)
        if not owner:
            return None
        plugin = self.order.plugin(owner)
        local_cell = plugin.parent_cell((len(plugin.masters) << 24) | low)
        if local_cell is None:
            return None
        return self.cell_name(self.order.runtime_id(owner, local_cell), owner, local_cell)

    def cell_name(self, cell, owner=None, local_cell=None):
        """Home name for a cell id (cached; a cell first seen through name() keeps that answer)."""
        if cell not in self.visited:
            return None
        if cell not in self._cells:
            found = None
            rec = self.order.plugin(owner).record(local_cell) if owner else None
            rec = (owner, *rec) if rec and "XLCN" in rec[2] else self.order.record(cell)
            if rec and rec[1] == "CELL" and "XLCN" in rec[3]:
                owner, _, _, subs = rec
                loc = self.order.record(self.order.runtime_id(owner, struct.unpack("<I", subs["XLCN"][0])[0]))
                if loc and self.keyword in _keywords(self.order, loc[0], loc[3]):
                    found = (
                        self.order.plugin(loc[0]).text(loc[3].get("FULL", [None])[0])
                        or self.order.plugin(owner).text(subs.get("FULL", [None])[0])
                        or _edid(subs)
                    )
            self._cells[cell] = found
        return self._cells[cell]


def _picked_up(cdata):
    """True when a created reference was taken back (form flag 0x20 set). The flags follow the
    31-byte initial data; some refs have one zero byte first. Seen 2026-11-29: Bow of Shadows taken
    off a plaque had 0x2A, weapons still hanging had 0x0C."""
    o = 31 if cdata[31] or len(cdata) < 33 else 32
    return bool(cdata[o] & 0x20)


def owned_items(save, order, data):
    """{item runtime id: {place: count}} for carried items and items kept in player homes."""
    forms, editor_ids, _, counts, _, _ = bd.inventory_state(save, order, data)
    owned = collections.defaultdict(collections.Counter)
    for fid, n in (counts or {}).items():
        if n > 0:
            owned[fid]["carried"] += n
    homes = Homes(save, order)
    for fid, _t, cflags, _v, cdata in save.change_forms({0, 1}):
        if fid is None or fid == 0x14 or not cflags & 0x20:
            continue
        home = homes.name(fid)
        if not home:
            continue
        rec = order.record(fid)
        if not rec or "NAME" not in rec[3]:
            continue
        base = order.record(order.runtime_id(rec[0], struct.unpack("<I", rec[3]["NAME"][0])[0]))
        if not base or not (base[1] == "CONT" or (base[1] == "NPC_" and "mannequin" in _edid(base[3]).lower())):
            continue
        for item, n in any_inventory(save, cdata, forms):
            if n > 0:
                owned[item][home] += n
    # Items set on racks, plaques and shelves (or dropped) become new references (0xFF ids) whose
    # change form starts with: cell or worldspace refid, position, rotation, a flag byte, base item refid.
    # Do not filter on change flags: displayed weapons were seen with flags 0x02000407 and 0x00000407.
    for fid, _t, cflags, _v, cdata in save.change_forms({0}):
        if fid is None or fid >> 24 != 0xFF or len(cdata) < 31:  # every created ref carries this initial data
            continue
        if cflags & 0x1 and _picked_up(cdata):
            continue
        item = save.resolve(int.from_bytes(cdata[28:31], "big"))
        if forms.get(item, (None,))[0] not in bd.ITEM_TYPES:
            continue
        home = homes.cell_name(save.resolve(int.from_bytes(cdata[0:3], "big")))
        if home:
            owned[item][home + " display"] += 1
    return owned, forms, editor_ids


def completed_quests(save, order):
    from . import save_report as sr

    done = set()
    for fid, _t, cflags, _v, data in save.change_forms({8}):
        rec = order.record(fid) if fid else None
        st = sr.quest_state(data, cflags) if rec else None
        if st and st[0] & 0x2:
            done.add(_edid(rec[3]))
    return done


def quest_stage_done(save, order, pattern, stage):
    """Editor ids of quests matching pattern whose given stage is done."""
    from . import save_report as sr

    hits, seen = set(), set()
    for fid, _t, cflags, _v, data in save.change_forms({8}):
        rec = order.record(fid) if fid else None
        if not rec or not re.match(pattern, _edid(rec[3])):
            continue
        seen.add(_edid(rec[3]))
        st = sr.quest_state(data, cflags)
        if st and st[1].get(stage):
            hits.add(_edid(rec[3]))
    return hits, seen


def where(places):
    return ", ".join(sorted(places))


def collection(save, order, data):
    c = collection_data(save, order, data)
    yield "Found items are named with where they are now; anything not found yet is only counted."
    yield "Owned = carried, or kept in a home you've been inside (chests, mannequins, racks and shelves)."
    yield ""
    for title, found, total in c["sets"]:
        yield "%-32s %2d / %d" % (title, len(found), total)
        for name, place in found:
            yield "    %s (%s)" % (name, place)
    yield ""
    for label, value, total, extra in c["counters"]:
        if total is None:
            yield "%-32s %2d" % (label, value)
        else:
            yield "%-32s %2d / %d%s" % (label, value, total, extra)
    yield ""
    yield "Unique gear you own (%d):" % len(c["unique"])
    for name, place in c["unique"]:
        yield "    %s (%s)" % (name, place)
    if not c["unique"]:
        yield "    none yet"


def collection_data(save, order, data):
    """-> {"sets": [(title, [(name, place)], total)], "counters": [(label, value, total|None, extra text)],
    "unique": [(name, place)]}  (spoiler-free: only found things are named)."""
    from . import save_report as sr

    owned, forms, editor_ids = owned_items(save, order, data)
    by_edid = collections.defaultdict(list)
    for fid, e in editor_ids.items():
        by_edid[e.lower()].append(fid)
    done_quests = completed_quests(save, order)
    stats = sr.misc_stats(save)
    glob = {}
    for fid, value in sr.saved_globals(save):
        rec = order.record(fid) if fid else None
        if rec:
            glob[_edid(rec[3])] = value
    listed = set()

    def match(pattern):
        p = pattern.lower()
        if p.endswith("*"):
            return [f for e, fids in by_edid.items() if e.startswith(p[:-1]) for f in fids]
        return by_edid.get(p, [])

    out = {"sets": [], "counters": [], "unique": []}
    for title, entries in ITEM_SETS:
        present = [e for e in entries if any(match(p) for p in e[1]) or e[2]]
        if not present:
            continue
        found = []
        for label, patterns, quest in present:
            fids = [f for p in patterns for f in match(p)]
            listed.update(fids)
            have = [f for f in fids if f in owned]
            if have:
                f = have[0]
                found.append((forms[f][1] or label, where(owned[f])))
            elif quest and quest in done_quests:
                name = next((forms[f][1] for f in fids if forms.get(f, (0, None))[1]), label)
                found.append((name, "quest done, no longer held"))
        out["sets"].append((title, found, len(present)))

    # counters the game keeps itself
    counters = out["counters"]
    gems_total = int(glob.get("TGCrownGemsTotal", 24))
    if "TGCrownGemsFound" in glob:
        counters.append(("Unusual Gems found", glob["TGCrownGemsFound"], gems_total, ""))
    stones = stats.get("Standing Stones Found")
    if stones is not None:
        counters.append(("Standing Stones found", stones, STANDING_STONES, ""))
    horses = {e for e in done_quests if e.startswith("ccBGSSSE034_Misc_Horse")}
    _, horse_quests = quest_stage_done(save, order, r"ccBGSSSE034_Misc_Horse\d", 10)
    if horse_quests:
        counters.append(("Wild horses tamed (Saddle Up)", len(horses), len(horse_quests), ""))
    pets, pet_quests = quest_stage_done(save, order, r"ccVSVSSE002_PetControlQuest_", 10)
    if pet_quests:
        names = sorted(e.rsplit("_", 1)[-1] for e in pets)
        counters.append(
            ("Pets adopted (Pets of Skyrim)", len(pets), len(pet_quests), ("   " + ", ".join(names)) if names else "")
        )
    books = skill_book_titles(save, order)
    if "Skill Books Read" in stats:
        counters.append(("Skill books read", stats["Skill Books Read"], books, ""))
    for label in (
        "Words Of Power Learned",
        "Shouts Learned",
        "Locations Discovered",
        "Dungeons Cleared",
        "Nirnroots Found",
        "Solstheim Locations Discovered",
    ):
        if stats.get(label):
            counters.append((label.replace(" Of ", " of "), stats[label], None, ""))

    # unique gear: owned only (a fair total can't be computed)
    uniques = unique_gear(save, order) - listed
    out["unique"] = sorted(
        {(forms[f][1], where(owned[f])) for f in uniques if f in owned and forms.get(f, (0, None))[1]}
    )
    return out


def skill_book_titles(save, order):
    titles = set()
    for name in (*save.plugins, *save.light_plugins):
        plugin = order.plugin(name)
        for _, _, subs in plugin.records("BOOK"):
            d = subs.get("DATA", [b""])[0]
            if d and d[0] & 1:
                titles.add(plugin.text(subs.get("FULL", [None])[0]))
    titles.discard(None)
    return len(titles)


def unique_gear(save, order):
    levelled = set()
    plugins = (*save.plugins, *save.light_plugins)
    for name in plugins:
        for _, _, subs in order.plugin(name).records("LVLI"):
            for entry in subs.get("LVLO", []):
                levelled.add(order.runtime_id(name, struct.unpack_from("<I", entry, 4)[0]))
    out = set()
    for name in plugins:
        plugin = order.plugin(name)
        for kind, template in (("WEAP", "CNAM"), ("ARMO", "TNAM")):
            for local, _, subs in plugin.records(kind):
                fid = order.runtime_id(name, local)
                if (
                    fid is None
                    or fid in levelled
                    or template in subs
                    or "EITM" not in subs
                    or not subs.get("FULL")
                    or NOT_UNIQUE.search(_edid(subs))
                ):
                    continue
                out.add(fid)
    return out
