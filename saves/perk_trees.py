"""The skill perk trees as the game draws them, from the winning AVIF records in your load order.

Each skill's AVIF (Skyrim.esm 0x44C One-Handed .. 0x45D Enchanting, overridable by mods) lists the tree's
stars, each as a run of subrecords:
  PNAM perk, FNAM, XNAM grid column, YNAM grid row, HNAM/VNAM fine offsets (floats), SNAM skill,
  CNAM index of a star it links up to (repeated), INAM this star's index.
Star 0 is the invisible root; its links point at the tree's entry perks. A perk's further ranks follow its
NNAM chain; the skill level each rank asks for is its GetBaseActorValue (277) condition.

Run:  python -I perk_trees.py [Skill]     prints the trees (names and positions only)
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tools folder
import paths  # noqa: E402,F401  (first: it puts the other tools folders on the path)

import skydata  # noqa: E402

SKILL_AVIF = 0x44C  # Skyrim.esm local id of One-Handed's AVIF; the 18 skills follow in save_report.SKILLS order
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
GET_BASE_AV = 277


def _required_level(subs):
    """Lowest skill level a perk rank asks for (its GetBaseActorValue >= N condition), or None."""
    best = None
    for c in subs.get("CTDA", []):
        if len(c) < 12:
            continue
        op = c[0] >> 5  # 0 ==, 1 !=, 2 >, 3 >=, 4 <, 5 <=
        value, func = struct.unpack_from("<fH", c, 4)
        if func == GET_BASE_AV and op in (2, 3) and value > 0:
            best = value if best is None else max(best, value)
    return None if best is None else int(round(best))


def _nodes(seq):
    """Split an AVIF's ordered subrecords into tree stars."""
    nodes, cur = [], None
    for t, d in seq:
        if t == "PNAM":
            cur = {"perk": struct.unpack("<I", d)[0] if len(d) == 4 else 0, "links": []}
            nodes.append(cur)
        elif cur is None:
            continue
        elif t in ("XNAM", "YNAM", "INAM") and len(d) == 4:
            cur[t] = struct.unpack("<I", d)[0]
        elif t in ("HNAM", "VNAM") and len(d) == 4:
            cur[t] = struct.unpack("<f", d)[0]
        elif t == "CNAM" and len(d) == 4:
            cur["links"].append(struct.unpack("<I", d)[0])
    return nodes


def trees(lo):
    """{skill: {"stars": [{"x", "y", "ranks": [{"name", "level"}]}], "links": [[i, j]]}} with x, y in the game's
    grid units (x grows to the LEFT on screen, y grows up). Skills whose tree can't be read are left out."""
    avifs = lo.winning("AVIF")
    perks = lo.winning("PERK")

    def perk_info(rid):
        rec = perks.get(rid)
        if rec is None:
            return None
        plugin, _flags, subs = rec
        return lo.plugin(plugin).text(subs.get("FULL", [None])[0]), subs, plugin

    out = {}
    base = lo.runtime_id("Skyrim.esm", SKILL_AVIF)
    if base is None:
        return out
    for i, skill in enumerate(SKILLS):
        rec = avifs.get(base + i)
        if rec is None:
            continue
        plugin, _flags, subs = rec
        nodes = _nodes(subs.get("_seq", []))
        stars, pos = [], {}
        for n in nodes:
            if not n["perk"]:
                continue  # the root
            ranks, rid, seen = [], lo.runtime_id(plugin, n["perk"]), set()
            while rid and rid not in seen and len(ranks) < 10:
                seen.add(rid)
                info = perk_info(rid)
                if info is None:
                    break
                name, psubs, pplugin = info
                ranks.append({"name": name or "?", "level": _required_level(psubs)})
                nxt = psubs.get("NNAM")
                nxt = struct.unpack("<I", nxt[0])[0] if nxt and len(nxt[0]) == 4 else 0
                rid = lo.runtime_id(pplugin, nxt) if nxt else None
            if not ranks:
                continue
            pos[n.get("INAM")] = len(stars)
            stars.append(
                {"x": n.get("XNAM", 0) + n.get("HNAM", 0.0), "y": n.get("YNAM", 0) + n.get("VNAM", 0.0), "ranks": ranks}
            )
        links, entry = [], set()
        for n in nodes:
            a = pos.get(n.get("INAM"))
            if a is None:
                if not n["perk"]:  # the root: its links are the perks the tree starts from
                    entry.update(pos[c] for c in n["links"] if c in pos)
                continue
            for c in n["links"]:  # a leads on to b
                b = pos.get(c)
                if b is not None and b != a and [b, a] not in links:
                    links.append([a, b])
        for k, st in enumerate(stars):
            st["entry"] = k in entry
        if stars:
            out[skill] = {"stars": stars, "links": links}
    return out


def main():
    import ess
    import save_report as sr

    s = ess.Save(sr.pick_save(None))
    lo = skydata.LoadOrder(s)
    want = sys.argv[1] if len(sys.argv) > 1 else None
    for skill, t in trees(lo).items():
        if want and skill.lower() != want.lower():
            continue
        print("%s: %d perks, %d links" % (skill, len(t["stars"]), len(t["links"])))
        for k, st in enumerate(t["stars"]):
            print(
                "  %2d (%5.2f, %5.2f) %s"
                % (
                    k,
                    st["x"],
                    st["y"],
                    ", ".join("%s%s" % (r["name"], " @%d" % r["level"] if r["level"] else "") for r in st["ranks"]),
                )
            )


if __name__ == "__main__":
    main()
