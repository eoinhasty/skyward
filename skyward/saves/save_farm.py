"""Goldenhills Plantation: upgrades, prices and planted crops (the 'farm' report section)."""

import collections
import struct

from . import skydata
from .ess import saved_globals
from .save_quests import QuestNames

# ---------------------------------------------------------------------------------------- farm
FARM_FLAGS = [  # (script variable, label, price global or None)
    ("HasOverseer", "Overseer / steward", None),
    ("HasFarmHand1", "Farmhand 1", None),
    ("HasFarmHand2", "Farmhand 2", None),
    ("HasAnimalPen", "Animal pen", None),
    ("HasAllChickens", "Chickens (all)", "AnimChick"),
    ("HasAllGoats", "Goats (all)", "AnimGoat"),
    ("HasAllCows", "Cows (all)", "AnimCow"),
    ("HasWindmill", "Windmill", None),
    ("HasApiary", "Apiary", None),
    ("HasBunkhouse", "Bunkhouse", None),  # VSVGLO_FH (250) is probably the farmhand fee, not verified
    ("HasStable", "Stable", None),
    ("HasHorse", "Horse", "Horse"),
    ("HasGuardDog", "Guard dog", None),
    ("HasShrine", "Shrine", None),
    ("HasCraftingArea", "Crafting area", None),
    ("HasExtDeco", "Exterior decoration", None),
    ("UpgradedKitchen", "Kitchen", "Kitchen"),
    ("UpgradedDining", "Dining room", "Dining"),
    ("UpgradedBedroom", "Bedroom", "Bedroom"),
    ("UpgradedKidRoom", "Kid's room", "KidRoom"),
    ("UpgradedKidRoomAlt", "Kid's room (alt)", "KidRoomAlt"),
    ("UpgradedLoft", "Loft", "Loft"),
    ("UpgradedLaboratory", "Laboratory", "Lab"),
]


def farm_variables(variables):
    return {key.strip(":").removesuffix("_var"): value for key, value in variables.items()}


def farm_crops(s, lo):
    """Follow each planted soil script to its container and saved plant-list index."""
    soils = s.script_vars("ccvsvsse004_plantersoilscript")
    if not soils:
        yield "Crop plots: no Goldenhills planter records found."
        return
    vm = s.papyrus()
    instances = {handle: s.resolve(ref) for handle, _, ref in vm["instances"]}
    containers = {
        handle for handle, script, _ in vm["instances"] if script.casefold() == "ccvsvsse004_plantercontainerscript"
    }
    plant_lists = {}
    names = QuestNames(lo)
    crops = collections.Counter()
    empty = unresolved = unknown = 0
    for _, soil in soils:
        planted = soil.get("::IsPlanted_var")
        if planted is False:
            empty += 1
            continue
        if planted is not True:
            unknown += 1
            continue
        container = soil.get("::PlanterContainer_var", ("ref", 0))[1]
        variables = vm["vars"].get(container, {}) if container in containers else {}
        index = variables.get("plantedItemIndex")
        handle = variables.get("::listPlantableItems_var", ("ref", 0))[1]
        list_id = instances.get(handle)
        if list_id and list_id not in plant_lists:
            rec = lo.record(list_id)
            entries = []
            if rec and rec[1] == "FLST":
                owner = rec[0]
                entries = [lo.runtime_id(owner, struct.unpack("<I", entry)[0]) for entry in rec[3].get("LNAM", [])]
            plant_lists[list_id] = entries
        items = plant_lists.get(list_id, [])
        item = items[index] if type(index) is int and 0 <= index < len(items) else None
        label = names.name(item) if item else None
        if label:
            crops[label] += 1
        else:
            unresolved += 1

    yield "Crop plots: %d planted, %d empty (%d recorded)" % (sum(crops.values()) + unresolved, empty, len(soils))
    for label, count in sorted(crops.items(), key=lambda row: (-row[1], row[0].casefold())):
        yield "  %3d x %s" % (count, label)
    if unresolved:
        yield "  %3d x planted crop unidentified" % unresolved
    if unknown:
        yield "  %3d x planting state unavailable" % unknown


def farm(s, lo):
    """Goldenhills Plantation (Creation ccvsvsse004-beafarmer) from its manager script."""
    inst = s.script_vars("ccvsvsse004_farmmodmanagerscript")
    if not inst:
        yield "Goldenhills Plantation script not found in this save (Creation not started)."
        return
    v = farm_variables(inst[0][1])
    yield "Goldenhills Plantation  (owned: %s, daily timer running: %s)" % (
        "yes" if v.get("FarmOwned") else "no",
        "yes" if v.get("farmTimerRunning") else "no",
    )
    have = [lab for key, lab, _ in FARM_FLAGS if v.get(key)]
    missing = [(lab, price) for key, lab, price in FARM_FLAGS if key in v and not v.get(key)]
    prices = farm_prices(s, lo)
    recipes = farm_recipes(lo)
    yield "Built / hired:"
    for lab in have:
        yield "  [x] %s" % lab
    yield "Not yet:"
    for lab, price in missing:
        cost = prices.get(price) if price else None
        yield "  [ ] %-22s %s" % (lab, ("%d gold" % cost) if cost else recipes.get(lab, ""))
    yield ""
    yield (
        "Daily income sources (gold per day, from the script): windmill %s, apiary %s, cow %s, goat %s, chicken %s"
        % (v.get("valWindmill"), v.get("valApiary"), v.get("valCow"), v.get("valGoat"), v.get("valChicken"))
    )
    yield "Multipliers: one farmhand x%s, two x%s, bunkhouse x%s" % (
        v.get("valMultFarmhand"),
        v.get("valMultTwoFarmhand"),
        v.get("valMultBunkhouse"),
    )
    yield "Pantry caps: %s per crop, %s eggs, %s milk, %s honey" % (
        v.get("maxCropPerTypeInPantry"),
        v.get("maxEggsInPantry"),
        v.get("maxMilkInPantry"),
        v.get("maxHoneyInPantry"),
    )
    if "FarmGoldValue" in v:
        yield "Uncollected value counter: %s" % v.get("FarmGoldValue")
    yield ""
    yield from farm_crops(s, lo)


FARM_RECIPES = {
    "Apiary": "Apiary",
    "AnimalPen": "Animal pen",
    "Windmill": "Windmill",
    "Bunkhouse": "Bunkhouse",
    "Deco": "Exterior decoration",
    "Stable": "Stable",
    "Crafting": "Crafting area",
}


def farm_recipes(lo):
    """Exterior upgrades are built at the farm's exterior workbench from materials (COBJ ccVSVSSE004_COBJ_ExtFeat_*)."""
    pl = "ccvsvsse004-beafarmer.esl"
    names = QuestNames(lo)
    out = {}
    for _fid, _fl, subs in lo.plugin(pl).records("COBJ"):
        ed = subs["EDID"][0].rstrip(bytes(1)).decode()
        label = FARM_RECIPES.get(ed.rsplit("_", 1)[-1]) if "_ExtFeat_" in ed else None
        if not label:
            continue
        parts = []
        for c in subs.get("CNTO", []):
            item, n = struct.unpack("<Ii", c[:8])
            parts.append("%d %s" % (n, names.name(lo.runtime_id(pl, item)) or "?"))
        out[label] = "build: " + ", ".join(parts)
    return out


def farm_prices(s, lo):
    pl = "ccvsvsse004-beafarmer.esl"
    p = lo.plugin(pl)
    own = len(p.masters)
    names = {}
    for fid, _fl, subs in p.records("GLOB"):
        if fid >> 24 == own:
            names[fid & 0xFFF] = skydata.edid(subs).replace("VSVGLO_", "")
    out = {}
    for fid, val in saved_globals(s):
        if fid:
            o, loc = lo.owner(fid)
            if o == pl and loc in names:
                out[names[loc]] = val
    return out
