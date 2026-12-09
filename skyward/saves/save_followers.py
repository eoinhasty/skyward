"""Followers, adopted pets, horses and farm staff from a save (the 'followers' report section)."""

import math
import re
import struct

from . import ess, save_build_details, save_collection, skydata
from .ess import misc_stats, saved_globals
from .save_farm import farm_variables
from .save_quests import QuestNames, quest_records, quest_state


def farm_staff(s, lo, quest_data):
    """Read the saved reference overrides for the farm manager's three staff aliases."""
    flags, data = quest_data
    if flags != 0x9C000002 or not quest_state(data, flags):
        return {}
    try:
        r = ess.R(data, 2)
        r.take(3 * r.vsval())
        r.take(8 * r.vsval())
        # Find the reference-override table after the initial alias state.
        marker = bytes.fromhex("00000000010000000401000000")
        offset = data.find(marker, r.o)
        if offset < 0 or data.find(marker, offset + 1) >= 0:
            return {}
        r.o = offset + len(marker)
        refs = {}
        for _ in range(r.vsval()):
            alias = r.u32()
            refs[alias] = s.resolve(r.refid())
        if len(refs) > 11 or any(alias not in range(1, 12) for alias in refs):
            return {}
    except (IndexError, ValueError, struct.error):
        return {}

    names = {}
    for fid in {refs.get(alias) for alias in (2, 3, 4)} - {None, 0}:
        owner, _ = lo.owner(fid)
        if owner is None:
            continue
        rec = lo.record(fid)
        if rec and rec[1] == "NPC_":
            names[fid] = lo.plugin(owner).text(rec[3].get("FULL", [None])[0])
    return {alias: names.get(fid) for alias, fid in refs.items()}


def horse_location(s, lo, owner, suffix):
    """Resolve a placed Wild Horses actor and its saved Tamriel position."""
    plugin = lo.plugin(owner)
    edid = ("ccBGSSSE034_WildHorse" + suffix).lower()
    bases = {fid for fid, _, subs in plugin.records("NPC_") if skydata.edid(subs).lower() == edid}
    actors = {
        lo.runtime_id(owner, fid)
        for fid, _, subs in plugin.all_of("ACHR")
        if "NAME" in subs and struct.unpack("<I", subs["NAME"][0])[0] in bases
    }
    if len(actors) != 1:
        return None
    for fid, _, flags, _, data in s.change_forms({1}):
        if fid not in actors or not flags & 0x06 or len(data) < 27:
            continue
        r = ess.R(data)
        cell = s.resolve(r.refid())
        x, y, z = struct.unpack_from("<fff", data, r.o)
        if cell != 0x3C or not all(math.isfinite(value) for value in (x, y, z)):
            return None
        grid = (math.floor(x / 4096), math.floor(y / 4096))
        if any("ccvsvsse004-beafarmer.esl" == name.lower() for name in (*s.plugins, *s.light_plugins)):
            farm = lo.plugin("ccvsvsse004-beafarmer.esl")
            for _, _, subs in farm.all_of("CELL"):
                editor_id = subs.get("EDID", [b""])[0].lower()
                if editor_id.startswith(b"ccvsvsse004farmexterior") and subs.get("XCLC", [b""])[0][:8] == struct.pack(
                    "<ii", *grid
                ):
                    return "Goldenhills Plantation exterior (Tamriel cell %d, %d)" % grid
        return "Tamriel cell %d, %d" % grid
    return None


def actor_base(lo, fid):
    """Runtime id of the NPC_ base of a plugin-placed actor reference, or None."""
    ref = lo.record(fid) if fid and fid >> 24 != 0xFF else None
    if not ref or ref[1] != "ACHR" or "NAME" not in ref[3]:
        return None
    return lo.runtime_id(ref[0], struct.unpack("<I", ref[3]["NAME"][0][:4])[0])


# Followers on their own framework (not the vanilla follower slot): (plugin, quest EDID, stage set once
# the player has met them, NPC_ EDID). They are listed from the first meeting on; companion_status()
# says whether they are with the player right now.
OWN_FRAMEWORK_FOLLOWERS = (("Inigo.esp", "InigofollowerDialogue", 10, "Inigounique"),)

# The actor's running AI procedure, saved in its process data as u16-length names under the root
# "Stacked" procedure; a Follow procedure is followed by the 3-byte refid of whom it follows.
# Checked 2026-12-09 on three saves taken follow / wait / follow in one spot.
PROCEDURE = re.compile(rb"\x07\x00Stacked([\x01-\x20])\x00([A-Za-z]+)")
AV_WAITING_FOR_PLAYER = 95


def companion_status(s, data):
    """'following you', 'waiting' or 'not with you' for an actor's ACHR change form data."""
    base, _ = save_build_details.actor_values(data)
    if base and base.get(AV_WAITING_FOR_PLAYER):
        return "waiting"
    for m in PROCEDURE.finditer(data):
        name = m.group(2)[: m.group(1)[0]]
        if name == b"Wait":
            return "waiting"
        end = m.start(2) + len(name)
        if name == b"Follow" and end + 3 <= len(data) and s.resolve(int.from_bytes(data[end : end + 3], "big")) == 0x14:
            return "following you"
    return "not with you"


def placed_actor(lo, plugin_name, npc_edid):
    """Runtime id of the one actor reference a plugin places for an NPC_ EDID, or None."""
    plugin = lo.plugin(plugin_name)
    bases = {fid for fid, _, subs in plugin.records("NPC_") if skydata.edid(subs).lower() == npc_edid.lower()}
    refs = [
        lo.runtime_id(plugin_name, fid)
        for fid, _, subs in plugin.all_of("ACHR")
        if "NAME" in subs and struct.unpack("<I", subs["NAME"][0][:4])[0] in bases
    ]
    return refs[0] if len(refs) == 1 else None


def current_companions(s, lo):
    """{actor ref: label} for the hired follower / animal (refs held by the vanilla DialogueFollower quest),
    adopted Pets of Skyrim pets (their PetControlQuest has stage 10 done) and recruited followers on their
    own framework (OWN_FRAMEWORK_FOLLOWERS). Quest-only companions such as Farkas in Proving Honor are not
    included."""
    out = {}
    loaded = {name.lower() for name in (*s.plugins, *s.light_plugins)}
    own = {
        quest.lower(): (plugin, stage, npc)
        for plugin, quest, stage, npc in OWN_FRAMEWORK_FOLLOWERS
        if plugin.lower() in loaded
    }
    for fid, _t, cflags, _v, data in s.change_forms({8}):
        rec = lo.record(fid) if fid else None
        edid = skydata.edid(rec[3]) if rec else ""
        if edid.lower() in own:
            plugin, stage, npc = own[edid.lower()]
            state = quest_state(data, cflags)
            ref = placed_actor(lo, plugin, npc) if state and state[1].get(stage) else None
            if ref:
                out.setdefault(ref, "own follower system")
            continue
        if edid == "DialogueFollower":
            label = "hired follower"
        elif edid.startswith("ccVSVSSE002_PetControlQuest_"):
            state = quest_state(data, cflags)
            if not (state and state[1].get(10)):
                continue
            label = "pet"
        else:
            continue
        # Alias fills are not decoded; take every saved reference in the quest data that is an actor.
        for o in range(len(data) - 2):
            ref = s.resolve(int.from_bytes(data[o : o + 3], "big"))
            if ref and ref != 0x14 and actor_base(lo, ref):
                out.setdefault(ref, label)
    return out


def follower_inventories(s, lo):
    """Items given to (or taken from) the current follower and adopted pets. The save stores only changes
    against the actor's starting inventory, so what they came with is not listed unless it was removed."""
    companions = current_companions(s, lo)
    forms = save_build_details.records(s, lo)[0]
    weights = save_build_details.item_weights(s, lo)
    names = QuestNames(lo)
    found = []
    for fid, _t, cflags, _v, data in s.change_forms({1}):
        if fid not in companions:
            continue
        worn = set()
        entries = [(item, n) for item, n in save_collection.any_inventory(s, data, forms, worn) if n and cflags & 0x20]
        who = "%s (%s; %s)" % (
            names.name(actor_base(lo, fid)) or "%08X" % fid,
            companions[fid],
            companion_status(s, data),
        )
        found.append((who, entries, worn))
    yield "Follower and pet inventories (items given or taken; their starting gear is not listed):"
    if not found:
        yield "  no hired follower or adopted pet"
    for who, entries, worn in sorted(found, key=lambda e: e[0].casefold()):
        given = [(names.name(i) or "%08X" % i, n, weights.get(i, 0.0) * n, i in worn) for i, n in entries if n > 0]
        taken = [(names.name(i) or "%08X" % i, -n, i in worn) for i, n in entries if n < 0]
        total = sum(g[2] for g in given)
        yield "  %s  (%.1f lbs given%s)" % (
            who,
            total,
            ", %d starting item(s) gone" % sum(t[1] for t in taken) if taken else "",
        )
        for label, n, w, on in sorted(given, key=lambda g: (-g[2], g[0].casefold())):
            yield "    %4d x %-38s %6.1f lbs%s" % (n, label, w, "  [equipped]" if on else "")
        for label, n, on in taken:
            yield "    %4d x %-38s gone from starting gear (taken, or used up)%s" % (
                n,
                label,
                "  [equipped]" if on else "",
            )


def followers(s, lo):
    counters = misc_stats(s)
    labels = {"PlayerFollowerCount": "Humanoid followers", "PlayerAnimalCount": "Animal followers"}
    values = dict(saved_globals(s))
    yield "Vanilla follower counts:"
    for fid, _, subs in lo.plugin("Skyrim.esm").records("GLOB"):
        label = labels.get(skydata.edid(subs))
        if label:
            yield "  %-22s %s" % (label, int(values[fid]) if fid in values else "unknown")

    yield ""
    yield from follower_inventories(s, lo)

    yield ""
    yield "Horses:"
    if "Horses Owned" in counters:
        yield "  %-22s %d" % ("Horses Owned (stat)", counters["Horses Owned"])
    horse_plugin = "ccbgssse034-mntuni.esl"
    farm_quest = None
    for fid, _, flags, _, data in s.change_forms({8}):
        owner, local = lo.owner(fid or 0)
        if not owner:
            continue
        if owner.lower() == "ccvsvsse004-beafarmer.esl":
            info = quest_records(lo, owner).get(local)
            if info and info.edid.lower() == "ccvsvsse004_modmanagerquest":
                farm_quest = flags, data
        if owner.lower() != horse_plugin:
            continue
        info = quest_records(lo, owner).get(local)
        if not info or not info.edid.lower().startswith("ccbgssse034_misc_horse"):
            continue
        state = quest_state(data, flags)
        if state:
            quest_flags, _, objectives = state
            for index, status in sorted(objectives.items()):
                objective = info.objectives.get(index, "")
                if objective.startswith("Find and tame ") and (quest_flags & 2 or status == 1):
                    label = objective.removeprefix("Find and tame ").removeprefix("the ")
                    yield "  %-22s %s" % ("Tamed" if quest_flags & 2 else "To tame", label)
                    if quest_flags & 2:
                        suffix = info.edid.split("_Horse", 1)[-1]
                        location = horse_location(s, lo, owner, suffix)
                        yield "  %-22s %s" % ("Last saved location", location or "unknown")

    yield ""
    yield "Homes:"
    inst = s.script_vars("ccvsvsse004_farmmodmanagerscript")
    if inst:
        variables = farm_variables(inst[0][1])
        for key, label in (
            ("FarmOwned", "Goldenhills owned"),
            ("farmTimerRunning", "Farm income running"),
            ("HasOverseer", "Overseer / steward"),
            ("HasFarmHand1", "Farmhand 1"),
            ("HasFarmHand2", "Farmhand 2"),
            ("HasStable", "Farm stable"),
            ("HasHorse", "Farm horse"),
        ):
            value = variables.get(key)
            yield "  %-22s %s" % (label, "unknown" if value is None else "yes" if value else "no")
        if farm_quest:
            staff = farm_staff(s, lo, farm_quest)
            for alias, label in ((4, "Overseer name"), (2, "Farmhand 1 name"), (3, "Farmhand 2 name")):
                if staff.get(alias):
                    yield "  %-22s %s" % (label, staff[alias])
        yield "  See the farm section for the full Goldenhills upgrade list."
    else:
        yield "  Goldenhills ownership unknown (farm manager instance unavailable)."
    yield "  Other home ownership is unverified."
