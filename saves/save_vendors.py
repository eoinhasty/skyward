"""Gold each merchant holds (the 'vendors' report section)."""

import collections
import struct

import save_build_details
import save_collection
import skydata
from save_quests import QuestNames


# ------------------------------------------------------------------------------------- vendors
def lvli_gold(lo, fid, depth=0):
    """Most gold a levelled list can hand out (gold entries times count, nested lists followed)."""
    rec = lo.record(fid)
    if not rec or rec[1] != "LVLI" or depth > 4:
        return 0
    best = 0
    for entry in rec[3].get("LVLO", []):
        item, count = struct.unpack_from("<IH", entry, 4)
        rid = lo.runtime_id(rec[0], item)
        best = max(best, count if rid == 0xF else count * lvli_gold(lo, rid, depth + 1))
    return best


def vendors(s, lo):
    """Gold in each merchant's chest. Vendor gold comes from levelled lists, so the save's inventory
    change for the chest is the gold it holds now; a chest with no change was never traded with
    (or has restocked) and holds its full amount. Merchants restock about every 48 in-game hours."""
    names = QuestNames(lo)
    factions = {}  # faction runtime id -> (edid, chest runtime id); later plugins override
    for plugin_name in (*lo.full, *lo.light):
        try:
            records = lo.plugin(plugin_name).records("FACT")
        except (OSError, FileNotFoundError):
            continue
        for fid, _fl, subs in records:
            rid = lo.runtime_id(plugin_name, fid)
            if "VENC" in subs:
                chest = lo.runtime_id(plugin_name, struct.unpack("<I", subs["VENC"][0][:4])[0])
                factions[rid] = (skydata.edid(subs), chest)
            else:
                factions.pop(rid, None)
    merchants = collections.defaultdict(list)
    for plugin_name in (*lo.full, *lo.light):
        try:
            records = lo.plugin(plugin_name).records("NPC_")
        except (OSError, FileNotFoundError):
            continue
        for fid, _fl, subs in records:
            for entry in subs.get("SNAM", []):
                fac = lo.runtime_id(plugin_name, struct.unpack("<I", entry[:4])[0])
                if fac in factions:
                    name = names.name(lo.runtime_id(plugin_name, fid))
                    if name and name not in merchants[fac]:
                        merchants[fac].append(name)
    forms = save_build_details.records(s, lo)[0]
    chest_gold = {}
    wanted = {chest for _, chest in factions.values()}
    for fid, _t, cflags, _v, data in s.change_forms({0}):
        if fid in wanted and cflags & 0x20:
            chest_gold[fid] = sum(n for item, n in save_collection.any_inventory(s, data, forms) if item == 0xF)
    by_chest = collections.defaultdict(list)  # several factions can share one chest (Warmaiden's, Arcadia)
    for fac, (_edid, chest) in factions.items():
        by_chest[chest].append(fac)
    rows = []
    for chest, facs in by_chest.items():
        ref = lo.record(chest)
        if not ref or "NAME" not in ref[3]:
            continue
        cont = lo.record(lo.runtime_id(ref[0], struct.unpack("<I", ref[3]["NAME"][0][:4])[0]))
        full = direct = 0
        for entry in cont[3].get("CNTO", []) if cont else []:
            item, count = struct.unpack("<Ii", entry[:8])
            rid = lo.runtime_id(cont[0], item)
            sub = lo.record(rid)
            edid_item = sub[3].get("EDID", [b""])[0] if sub else b""
            if rid == 0xF:
                direct += count
            elif edid_item.startswith(b"VendorGold"):  # PerkMasterTraderGold needs the Master Trader perk
                full += count * lvli_gold(lo, rid)
        full += direct
        if not full:
            continue
        people = []
        for fac in facs:
            people += [n for n in merchants.get(fac, []) if n not in people]
        edid = min((factions[f][0] for f in facs), key=len)
        who = ", ".join(people[:2]) or edid
        now = chest_gold.get(chest)
        if now is not None:
            now += direct
        rows.append((who, edid, now, full))
    yield "Merchant gold (from each merchant's chest in the save; restocks about every 48 in-game hours)."
    yield "  A chest only refills when you next trade there, so 'short of gold' can be stale once 2+ days have passed."
    # Thieves Guild fences' lists include gold tiers unlocked by guild progress, so their 'full' is the top tier.
    low = sorted(
        (
            r
            for r in rows
            if r[2] is not None and r[2] < r[3] and not (r[1].startswith("ServicesThievesGuild") and r[2] >= 1000)
        ),
        key=lambda r: (r[2], r[0].casefold()),
    )
    yield "Short of gold - you sold here recently (%d):    now / full" % len(low)
    for who, edid, gold, full in low:
        yield "  %-40s %6s / %-5d %s" % (who[:40], gold if gold >= 0 else "?", full, edid)
    high = sorted((r for r in rows if r[2] is not None and r[2] > r[3]), key=lambda r: (-r[2], r[0].casefold()))
    if high:
        yield "Above full - you bought here (%d):" % len(high)
        for who, edid, gold, full in high:
            yield "  %-40s %6d / %-5d %s" % (who[:40], gold, full, edid)
    yield "Every other merchant (%d) has full gold. Typical full amounts: blacksmith 1000, general store 750," % (
        len(rows) - len(low) - len(high)
    )
    yield "  apothecary / court wizard / spell vendor 500, inn 100, market stall 50."
