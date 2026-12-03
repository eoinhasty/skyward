"""'enchant' section of save_report: learned enchantments, and carried gear worth disenchanting.

A learned enchantment is an ENCH change form whose form flags have 0x40 (known) set. The game teaches
the item enchantment's base enchantment (ENIT field at byte 28) when there is one, else the enchantment itself.
"""

import struct

from . import save_build_details, skydata

KNOWN_FLAG = 0x40
NO_DISENCHANT = 0x000C27BD  # keyword MagicDisallowEnchanting (Skyrim.esm): uniques that can't be disenchanted
ENCH_CHANGE_TYPE = 48


def u32(raw, offset=0):
    return struct.unpack_from("<I", raw, offset)[0] if raw and len(raw) >= offset + 4 else None


def known_enchantments(save):
    known = set()
    for fid, _, change_flags, _, data in save.change_forms({ENCH_CHANGE_TYPE}):
        if fid and change_flags & 1 and (u32(data) or 0) & KNOWN_FLAG:
            known.add(fid)
    return known


def enchantment_table(save, order):
    """-> {runtime ENCH id: (label, runtime base id or None)}, later plugins overriding earlier ones."""
    table, effect_names = {}, {}
    plugins = (*save.plugins, *save.light_plugins)
    for name in plugins:
        plugin = order.plugin(name)
        for local, _, subs in plugin.records("MGEF"):
            fid = order.runtime_id(name, local)
            if fid is not None:
                effect_names[fid] = plugin.text(subs.get("FULL", [None])[0])
    for name in plugins:
        plugin = order.plugin(name)
        for local, flags, subs in plugin.records("ENCH"):
            fid = order.runtime_id(name, local)
            if fid is None or flags & 0x20:
                continue
            base = u32(subs.get("ENIT", [b""])[0], 28)
            base = order.runtime_id(name, base) if base else None
            effects = [effect_names.get(order.runtime_id(name, u32(e))) for e in subs.get("EFID", [])]
            label = (
                " & ".join(dict.fromkeys(e for e in effects if e))
                or plugin.text(subs.get("FULL", [None])[0])
                or skydata.edid(subs, "?")
            )
            table[fid] = label, base
    return table


def item_enchantment(order, fid):
    """-> (enchantment id or None, can be disenchanted) for a WEAP/ARMO."""
    rec = order.record(fid)
    if rec is None:
        return None, False
    owner, _, _, subs = rec
    eitm = u32(subs.get("EITM", [b""])[0])
    if not eitm:
        return None, False
    kwda = subs.get("KWDA", [b""])[0]
    keywords = {order.runtime_id(owner, u32(kwda, i)) for i in range(0, len(kwda) - 3, 4)}
    return order.runtime_id(owner, eitm), NO_DISENCHANT not in keywords


def enchant(save, order, data):
    known = known_enchantments(save)
    table = enchantment_table(save, order)
    forms, _, _, counts, worn, _ = save_build_details.inventory_state(save, order, data)

    def learned(ench):
        label, base = table.get(ench, (None, None))
        return (base or ench), label

    learned_labels = sorted({table[f][0] for f in known if f in table}, key=str.casefold)
    yield "Learned enchantments: %d" % len(learned_labels)
    for label in learned_labels:
        yield "  %s" % label
    yield ""
    if counts is None:
        yield "Player inventory layout unavailable in this save."
        return
    new, old, locked = [], [], []
    for fid, count in counts.items():
        kind, name, _ = forms.get(fid, (None, None, None))
        if count <= 0 or kind not in ("WEAP", "ARMO") or fid >> 24 == 0xFF:
            continue
        ench, allowed = item_enchantment(order, fid)
        if ench is None:
            continue
        target, label = learned(ench)
        row = "%s%s  (%s)%s" % (
            name,
            " x%d" % count if count > 1 else "",
            label or "unknown effect",
            " [equipped]" if worn.get(fid) else "",
        )
        (locked if not allowed else new if target not in known else old).append(row)
    yield "Carried gear that teaches a NEW enchantment (disenchant it):"
    yield from ("  " + r for r in sorted(new, key=str.casefold)) if new else ["  None"]
    yield ""
    yield "Carried enchanted gear whose enchantment you already know (sell or keep):"
    yield from ("  " + r for r in sorted(old, key=str.casefold)) if old else ["  None"]
    if locked:
        yield ""
        yield "Unique gear that can't be disenchanted:"
        yield from ("  " + r for r in sorted(locked, key=str.casefold))
