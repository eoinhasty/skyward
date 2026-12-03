"""Read-only equipment, poison and magic details from the saved player record."""

import collections
import math
import struct

from . import ess, skydata

ITEM_TYPES = (
    "WEAP",
    "ARMO",
    "AMMO",
    "ALCH",
    "MISC",
    "BOOK",
    "INGR",
    "KEYM",
    "SLGM",
    "SCRL",
    "LIGH",
    "NOTE",
    "COBJ",
    "LVLI",
    "FLOR",
    "FURN",
)
EXTRA_SIZES = {
    0: 0,
    22: 0,
    23: 0,
    28: 3,
    33: 3,
    34: 3,
    35: 4,
    36: 2,
    37: 4,
    39: 4,
    40: 4,
    46: 5,
    47: 4,
    56: 3,
    61: 0,
    62: 7,
    73: 1,
    85: 4,
    88: 7,
    142: 3,
    149: 7,
    150: 1,
    155: 5,
    156: 1,
    159: 6,
    160: 4,
}
GRAPH_NAME = b"BShkbAnimationGraph"


def records(save, order):
    """Cached per save: build, details and inventory all need the same item tables."""
    cached = getattr(save, "_item_records", None)
    if cached is None:
        cached = save._item_records = _records(save, order)
    return cached


def _records(save, order):
    forms, editor_ids, starter_spells, base_inventory = {}, {}, [], {}
    for name in (*save.plugins, *save.light_plugins):
        plugin = order.plugin(name)
        for kind in (*ITEM_TYPES, "MGEF", "SPEL", "SHOU", "WOOP"):
            for local, flags, subs in plugin.records(kind):
                fid = order.runtime_id(name, local)
                if fid is None:
                    continue
                if flags & 0x20:
                    forms.pop(fid, None)
                    continue
                label = plugin.text(subs.get("FULL", [None])[0])
                editor_ids[fid] = skydata.edid(subs)
                flags = subs.get("ENIT" if kind == "ALCH" else "SPIT", [b""])[0]
                extra = (
                    int.from_bytes(flags[4:8], "little")
                    if kind == "ALCH"
                    else (int.from_bytes(flags[8:12], "little") if kind == "SPEL" else None)
                )
                if kind == "SHOU":
                    extra = tuple(
                        order.runtime_id(name, struct.unpack_from("<I", word)[0])
                        for word in subs.get("SNAM", [])
                        if len(word) == 12
                    )
                elif kind == "WOOP":
                    # The editor ID preserves the spoken word when the localized label differs.
                    editor_id = skydata.edid(subs)
                    if editor_id.startswith("Word") and editor_id[4:]:
                        label = editor_id[4:]
                    extra = plugin.text(subs.get("TNAM", [None])[0])
                forms[fid] = kind, label, extra
        for local, _, subs in plugin.records("NPC_"):
            if order.runtime_id(name, local) == 7:
                starter_spells = [order.runtime_id(name, struct.unpack("<I", ref)[0]) for ref in subs.get("SPLO", [])]
                base_inventory = {
                    order.runtime_id(name, fid): count
                    for fid, count in (struct.unpack("<Ii", entry) for entry in subs.get("CNTO", []))
                }
                break
    return forms, editor_ids, starter_spells, base_inventory


# Byte offset of the f32 weight inside each record type's DATA subrecord.
WEIGHT_OFFSET = {
    "WEAP": 4,
    "ARMO": 4,
    "MISC": 4,
    "INGR": 4,
    "SLGM": 4,
    "KEYM": 4,
    "SCRL": 4,
    "ALCH": 0,
    "BOOK": 12,
    "AMMO": 16,
    "LIGH": 44,
}
CRAFTED_WEIGHT = 0.5  # player-made potions and poisons


def item_weights(save, order):
    """Runtime form id -> weight, last plugin in the load order winning. Cached per save."""
    cached = getattr(save, "_item_weights", None)
    if cached is None:
        cached = save._item_weights = {}
        for name in (*save.plugins, *save.light_plugins):
            plugin = order.plugin(name)
            for kind, offset in WEIGHT_OFFSET.items():
                for local, _, subs in plugin.records(kind):
                    fid = order.runtime_id(name, local)
                    data = subs.get("DATA", [b""])[0]
                    if fid is not None and len(data) >= offset + 4:
                        weight = struct.unpack_from("<f", data, offset)[0]
                        if math.isfinite(weight) and weight >= 0:
                            cached[fid] = weight
        if not survival_mode(save, order):  # arrows and bolts only weigh something in Survival Mode
            for name in (*save.plugins, *save.light_plugins):
                for local, _, _ in order.plugin(name).records("AMMO"):
                    fid = order.runtime_id(name, local)
                    if fid is not None:
                        cached[fid] = 0.0
    return cached


def survival_mode(save, order):
    """True when Survival Mode is switched on (Update.esm global Survival_ModeEnabledShared = 1)."""
    values = dict(ess.saved_globals(save))
    for local, _, subs in order.plugin("Update.esm").records("GLOB"):
        if skydata.edid(subs) == "Survival_ModeEnabledShared":
            return values.get(order.runtime_id("Update.esm", local), 0.0) >= 1.0
    return False


AV_HEALTH, AV_MAGICKA, AV_STAMINA, AV_CARRY = 24, 25, 26, 32
AV_SKILLS = range(6, 24)  # One-Handed .. Enchanting, same order as save_report.SKILLS


def actor_values(data):
    """Player actor values from the ACHR change form.
    Base table: (u32 index, f32 value) pairs in rising index order, found by Health/Magicka/Stamina
    sitting side by side. Right after it: vsval count of (u32 index, f32 permanent, f32 temporary,
    f32 damage) modifiers. Permanent = abilities and worn enchantments (incl. +5 carry weight per
    Stamina level-up). Verified 2026-11-27: skill sum matches the 'Skill Increases' stat.
    Returns (base {index: value}, modifiers {index: (perm, temp, damage)}) or (None, None)."""
    pair = struct.Struct("<If")
    hits = []
    at = data.find(struct.pack("<I", AV_HEALTH))
    while at >= 0:
        if (
            at + 24 <= len(data)
            and struct.unpack_from("<I", data, at + 8)[0] == AV_MAGICKA
            and struct.unpack_from("<I", data, at + 16)[0] == AV_STAMINA
        ):
            hits.append(at)
        at = data.find(struct.pack("<I", AV_HEALTH), at + 1)
    if len(hits) != 1:
        return None, None
    start = hits[0]
    while start >= 8 and pair.unpack_from(data, start - 8)[0] < pair.unpack_from(data, start)[0]:
        start -= 8
    base, o, last = {}, start, -1
    while o + 8 <= len(data):
        index, value = pair.unpack_from(data, o)
        if index <= last or index > 255 or not math.isfinite(value):
            break
        base[index] = value
        last, o = index, o + 8
    mods = {}
    try:
        r = ess.R(data, o)
        for _ in range(min(r.vsval(), 255)):
            index = r.u32()
            values = (r.f32(), r.f32(), r.f32())
            if index < 256 and all(math.isfinite(v) for v in values):
                mods[index] = values
    except (IndexError, struct.error):
        pass
    if not all(k in base for k in (AV_HEALTH, AV_MAGICKA, AV_STAMINA, AV_CARRY)):
        return None, None
    return base, mods


def attribute_lines(data, level):
    """Health / Magicka / Stamina with level-up split and current damage."""
    base, mods = actor_values(data)
    if base is None:
        yield "Attributes: actor value layout not recognized in this save."
        return
    names = ((AV_HEALTH, "Health"), (AV_MAGICKA, "Magicka"), (AV_STAMINA, "Stamina"))
    raised = sum(base[av] for av, _ in names) - 300
    split = raised == 10 * (level - 1)  # every race starts 100/100/100 except Altmer magicka
    yield "Attributes (base, + bonuses from abilities/gear):"
    for av, label in names:
        perm, temp, damage = mods.get(av, (0.0, 0.0, 0.0))
        line = "  %-8s %4.0f" % (label, base[av])
        if perm or temp:
            line += "  %+.0f bonus" % (perm + temp)
        if split:
            line += "   (%d level-ups)" % round((base[av] - 100) / 10)
        if damage:
            line += "   currently %.0f below max" % abs(damage)
        yield line
    if not split:
        yield "  %.0f points raised by level-ups or other effects" % raised


def carry_limit(data):
    base, mods = actor_values(data)
    if base is None:
        return None
    perm, temp, _ = mods.get(AV_CARRY, (0.0, 0.0, 0.0))
    return base[AV_CARRY] + perm + temp, base[AV_CARRY], perm + temp


def ref_at(save, data, offset):
    return save.resolve(int.from_bytes(data[offset : offset + 3], "big"))


def inventory_at(save, data, offset, end, forms):
    r = ess.R(data, offset)
    count = r.vsval()
    if not 0 < count <= (end - r.o) // 8:
        return None
    entries = []
    for _ in range(count):
        fid = save.resolve(r.refid())
        delta = r.i32()
        groups = r.vsval()
        if not fid or (fid >> 24 != 0xFF and forms.get(fid, (None,))[0] not in ITEM_TYPES) or groups > end - r.o:
            return None
        equipped = []
        for _ in range(groups):
            worn, temper, custom = False, None, None
            for _ in range(r.vsval()):
                kind = r.u8()
                if kind == 153:
                    first, second, mode = r.refid(), r.refid(), r.i32()
                    if first == second == 0 and mode == -2:
                        custom = r.ws()
                elif kind == 136:
                    r.take(7 * r.vsval())
                elif kind == 37:
                    temper = r.f32()
                elif kind in EXTRA_SIZES:
                    worn |= kind in (22, 23)
                    r.take(EXTRA_SIZES[kind])
                else:
                    return None
                if r.o > end:
                    return None
            if worn:
                equipped.append((custom, temper))
        entries.append((fid, delta, equipped))
    return entries if r.o == end else None


def player_inventory(save, data, forms):
    """Find the counted inventory which ends at the player's animation block."""
    graph = data.find(GRAPH_NAME)
    header = b"\x01" + struct.pack("<IH", 2, len(GRAPH_NAME))
    if graph < len(header) + 4 or data[graph - len(header) : graph] != header:
        return None
    payload = graph - len(header)
    matches = []
    for width in (1, 2, 4):
        end = payload - width
        r = ess.R(data, end)
        size = r.vsval()
        if r.o != payload or size < len(header) + len(GRAPH_NAME) or payload + size > len(data):
            continue
        for offset in range(end):
            try:
                entries = inventory_at(save, data, offset, end, forms)
            except (IndexError, ValueError, struct.error):
                continue
            if entries:
                matches.append(entries)
    if not matches:
        return None
    largest = max(map(len, matches))
    winners = [entries for entries in matches if len(entries) == largest]
    return winners[0] if len(winners) == 1 else None


def crafted_alchemy(save):
    """Read the created potion and poison lists from global data type 4."""
    data = save.global_data().get(4)
    if data is None:
        return None
    r = ess.R(data)
    alchemy = {}
    try:
        for table in range(4):
            count = r.vsval()
            if count > (len(data) - r.o) // 8:
                return None
            for _ in range(count):
                fid = save.resolve(r.refid())
                r.u32()
                count_effects = r.vsval()
                if count_effects > (len(data) - r.o) // 19:
                    return None
                effects = []
                for _ in range(count_effects):
                    effect = save.resolve(r.refid())
                    magnitude, duration = r.f32(), r.u32()
                    r.take(8)
                    effects.append((effect, magnitude, duration))
                if table >= 2:
                    alchemy[fid] = (table == 3, effects)
    except (IndexError, ValueError, struct.error):
        return None
    return alchemy if r.o == len(data) else None


def saved_spells(save, data, skills_start, forms):
    """Validate the counted spell array before the player skill data by form type."""
    matches = []
    for offset in range(skills_start - 4):
        count = struct.unpack_from("<I", data, offset)[0]
        end = offset + 4 + 3 * count
        if count < 3 or end > skills_start:
            continue
        refs = []
        for pos in range(offset + 4, end, 3):
            fid = ref_at(save, data, pos)
            if forms.get(fid, (None,))[0] != "SPEL":
                break
            refs.append(fid)
        if len(refs) == len(set(refs)) == count:
            matches.append(refs)
    if not matches:
        return None
    largest = max(map(len, matches))
    winners = [refs for refs in matches if len(refs) == largest]
    return winners[0] if len(winners) == 1 else None


def inventory_state(save, order, data):
    forms, editor_ids, starters, base = records(save, order)
    entries = player_inventory(save, data, forms)
    if entries is None:
        return forms, editor_ids, starters, None, {}, crafted_alchemy(save)
    counts = collections.Counter(base)
    worn = collections.defaultdict(list)
    for fid, delta, equipped in entries:
        counts[fid] += delta
        worn[fid].extend(equipped)
    return forms, editor_ids, starters, counts, worn, crafted_alchemy(save)


def alchemy_label(forms, poison, effects):
    parts = []
    for effect, magnitude, duration in effects:
        label = forms.get(effect, (None, None))[1] or "effect %08X" % (effect or 0)
        parts.append("%s %g%s" % (label, magnitude, " for %ds" % duration if duration else ""))
    return "Crafted %s: %s" % ("poison" if poison else "potion", ", ".join(parts))


def equipped_labels(name, worn):
    for custom, temper in worn:
        label = custom or name
        if temper is not None and math.isfinite(temper) and temper > 1:
            label += " (tempered)"
        yield label


def inventory(save, order, data):
    forms, editor_ids, _, counts, worn, alchemy = inventory_state(save, order, data)
    if counts is None:
        yield "Player inventory layout unavailable in this save."
        return
    category_for = {
        "WEAP": "Weapons",
        "ARMO": "Armor, clothing and jewelry",
        "AMMO": "Ammunition",
        "ALCH": "Potions, food and drink",
        "INGR": "Ingredients",
        "BOOK": "Books and notes",
        "NOTE": "Books and notes",
        "SCRL": "Scrolls",
        "KEYM": "Keys",
        "SLGM": "Soul gems",
    }
    weights = item_weights(save, order)
    groups = collections.defaultdict(list)
    group_weight = collections.Counter()
    heaviest, estimated = [], 0
    for fid, count in counts.items():
        if count <= 0:
            continue
        kind, name, flags = forms.get(fid, (None, None, None))
        weight = weights.get(fid)
        if weight is None and alchemy is not None and fid in alchemy:
            weight = CRAFTED_WEIGHT
            estimated += count
        category = category_for.get(kind, "Miscellaneous") if kind else "Unresolved items"
        label = name or editor_ids.get(fid) or "%08X" % fid
        if fid == 0xF:
            category = "Currency"
        elif kind == "ALCH" and flags & 0x20000:
            category = "Poisons"
        elif alchemy is not None and fid in alchemy:
            poison, effects = alchemy[fid]
            category = "Poisons" if poison else "Potions, food and drink"
            label = alchemy_label(forms, poison, effects)
        groups[category].append((label, fid, count))
        if weight:
            group_weight[category] += weight * count
            heaviest.append((weight * count, count, weight, label))
    total = sum(group_weight.values())
    limit = carry_limit(data)
    if limit is None:
        yield "Carried weight: %.0f lbs  (carry limit not recognized in this save)" % total
    else:
        cap, base, bonus = limit
        yield "Carried weight: %.0f / %.0f lbs  (%s)" % (
            total,
            cap,
            "%.0f to spare" % (cap - total) if cap >= total else "OVER by %.0f" % (total - cap),
        )
        yield "  limit = %.0f base %+.0f from Stamina level-ups, worn gear and abilities" % (base, bonus)
        yield "  (any Fortify Carry Weight effect active at save time is counted in the bonus)"
    if estimated:
        yield "  includes %d player-made potions/poisons counted at %.1f lbs each" % (estimated, CRAFTED_WEIGHT)
    yield ""
    for category in (
        "Currency",
        "Weapons",
        "Armor, clothing and jewelry",
        "Ammunition",
        "Poisons",
        "Potions, food and drink",
        "Ingredients",
        "Books and notes",
        "Scrolls",
        "Keys",
        "Soul gems",
        "Miscellaneous",
        "Unresolved items",
    ):
        if not groups[category]:
            continue
        yield "%s:%s" % (category, "  (%.1f lbs)" % group_weight[category] if group_weight[category] else "")
        for label, fid, count in sorted(groups[category], key=lambda row: (row[0].casefold(), row[1])):
            equipped = list(equipped_labels(label, worn[fid]))
            suffix = ""
            if equipped:
                descriptions = ", ".join(dict.fromkeys(equipped))
                suffix = " [equipped]" if descriptions == label else " [equipped: %s]" % descriptions
            yield "  %5d x %s%s" % (count, label, suffix)
        yield ""
    yield "Heaviest stacks:"
    for stack, count, weight, label in sorted(heaviest, key=lambda row: (-row[0], row[3].casefold()))[:12]:
        yield "  %6.1f lbs  %4d x %-5g %s" % (stack, count, weight, label)


def details(save, order, data, skills_start, stats):
    forms, _, starters, counts, worn, alchemy = inventory_state(save, order, data)
    yield "Equipped gear:"
    if counts is None:
        yield "  Player inventory layout unavailable in this save."
    else:
        gear = []
        for fid, equipped in worn.items():
            kind, name, _ = forms.get(fid, (None, None, None))
            if kind in ("WEAP", "ARMO", "AMMO"):
                for label in equipped_labels(name or "%08X" % fid, equipped):
                    if kind == "AMMO":
                        label += " x%d" % counts[fid]
                    gear.append(label)
        yield from ("  " + name for name in sorted(gear))
        if not gear:
            yield "  None recorded"

    yield ""
    yield "Carried poisons:"
    if counts is None:
        yield "  Player inventory layout unavailable in this save."
    else:
        poisons = collections.Counter()
        for fid, count in counts.items():
            kind, name, alchemy_flags = forms.get(fid, (None, None, None))
            if kind == "ALCH" and alchemy_flags & 0x20000:
                poisons[name or "%08X" % fid] += count
            elif alchemy is not None and fid in alchemy and alchemy[fid][0]:
                poisons[alchemy_label(forms, *alchemy[fid])] += count
        for label, count in sorted(poisons.items()):
            if count > 0:
                yield "  %3d x %s" % (count, label)
        if not any(count > 0 for count in poisons.values()):
            yield "  None recorded"
        if alchemy is None:
            yield "  Crafted poison data unavailable in this save."

    yield ""
    yield "Spells:"
    learned = saved_spells(save, data, skills_start, forms) if skills_start is not None else None
    for label in sorted({forms[fid][1] for fid in starters if fid in forms and forms[fid][1] and forms[fid][2] == 0}):
        yield "  %s (starting spell)" % label
    if learned is None:
        yield "  Saved spell list unavailable in this save."
    else:
        labels = {forms[fid][1] for fid in learned if forms[fid][1] and forms[fid][2] == 0}
        for label in sorted(labels):
            yield "  " + label
        if not labels:
            yield "  No additional ordinary spells recorded"

    yield ""
    yield "Shouts:"
    count = stats.get("Shouts Unlocked")
    if count == 0:
        yield "  None unlocked"
        return
    # Corroborate shout IDs in the actor and interface blocks against the unlocked total.
    interface = save.global_data().get(102, b"")
    ui_refs = {ref_at(save, interface, offset) for offset in range(len(interface) - 2)}
    actor_refs = collections.Counter(ref_at(save, data, offset) for offset in range(len(data) - 2))
    shouts = [
        (label, words)
        for fid, (kind, label, words) in forms.items()
        if kind == "SHOU" and label and fid in ui_refs and actor_refs[fid] >= 2
    ]
    if count == 1 and len(shouts) == 1:
        label, words = shouts[0]
        yield "  " + label
        if (
            stats.get("Words Of Power Learned") == stats.get("Words Of Power Unlocked") == 1
            and len(words) == 3
            and all(forms.get(fid, (None,))[0] == "WOOP" for fid in words)
        ):
            # Shout words unlock in order. With one known shout and one word learned,
            # only the first word in this shout's plugin record can be unlocked.
            for index, fid in enumerate(words):
                _, word, meaning = forms[fid]
                name = "%s (%s)" % (word, meaning) if meaning else word
                yield "    %-18s %s" % (name, "unlocked" if index == 0 else "not learned")
        else:
            yield "    Individual word status unavailable"
    else:
        yield "  %s unlocked; saved shout names unavailable" % (count if count is not None else "Unknown number")
