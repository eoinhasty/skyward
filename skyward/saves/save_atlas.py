"""Atlas data: the map markers you have found, where they are, and which hold they belong to.

Spoiler-free by design: only markers the save already shows on your map (discovered, or "heard of" from
a rumour or a quest) are returned. Undiscovered places are never listed, and no totals are given.

How a marker's state is stored: a map marker reference's change form (type 0, REFR) carries an extra-data
list (change flag 0x80000000). Its ExtraMapMarker entry is type 0x2C followed by one flags byte:
1 = shown on the map, 2 = can fast travel (discovered). When change flag 0x1 (form flags) is also set,
6 bytes of form flags come first. Checked against the save's "Locations Discovered" stat (63-65 vs 64).

Run:  python -m skyward.saves.save_atlas      prints the found markers by hold (no spoilers: found ones only)
"""

import collections
import logging
import struct
import sys

from . import ess, save_plan, skydata
from . import save_report as sr

logger = logging.getLogger(__name__)

TAMRIEL_EDID = "Tamriel"
# TNAM marker type -> icon group. Groups only (no per-type names needed for display).
GROUP = {
    0: "landmark",
    1: "city",
    2: "town",
    3: "town",
    4: "cave",
    5: "camp",
    6: "fort",
    7: "ruin",
    8: "dwemer",
    9: "shipwreck",
    10: "grove",
    11: "landmark",
    12: "dragon",
    13: "farm",
    14: "mill",
    15: "mine",
    16: "camp",
    17: "camp",
    18: "stone",
    19: "farm",
    20: "mill",
    21: "farm",
    22: "tower",
    23: "grove",
    24: "pass",
    25: "landmark",
    26: "landmark",
    27: "tower",
    28: "orc",
    29: "giant",
    30: "shack",
    31: "tower",
    32: "ruin",
    33: "docks",
    34: "shrine",
    53: "ruin",
    55: "stone",
    56: "town",
}
for _t in range(35, 53):  # the holds' capitals and their palaces
    GROUP.setdefault(_t, "city")
GROUP[54] = "town"


def _scan_markers(lo):
    """{runtime ref id: (plugin, local id, name, tnam)} for every placed map marker in the load order."""
    out = {}
    for name in lo.full + lo.light:
        p = lo.plugin(name)
        if not p or not p.buf:
            continue
        b = p.buf
        for fid, (t, o) in p.index().items():
            if t != "REFR":
                continue
            size, flags = struct.unpack_from("<II", b, o + 4)
            if flags & 0x40000 or b.find(b"XMRK", o + 24, o + 24 + size) < 0:
                continue
            _fl, subs = p._parse(o)
            full = subs.get("FULL", [None])[0]
            tnam = subs.get("TNAM", [b""])[0]
            rid = lo.runtime_id(name, fid)
            if rid is not None:
                out[rid] = (name, fid, p.text(full) if full else None, tnam[0] if tnam else 0)
    return out


def marker_state(data, cflags):
    """ExtraMapMarker flags byte from a REFR change form, or None when the save holds none."""
    if not cflags & 0x80000000 or not data:
        return None
    r = ess.R(data)
    try:
        if cflags & 0x1:
            r.take(6)
        n = r.vsval()
        if n and r.u8() == 0x2C:
            return r.u8()
    except Exception:
        return None
    return None


def marker_states(s, all_markers):
    """{marker ref id: ExtraMapMarker flags} for every marker the save shows on the map."""
    states = {}
    for fid, _t, cflags, _v, data in s.change_forms({0}):
        if fid in all_markers:
            st = marker_state(data, cflags)
            if st:
                states[fid] = st
    return states


def clearable(s, lo):
    """({marker ref id: location id}, {location name: location id}, {location ids cleared}) for the locations
    carrying the game's LocTypeClearable keyword. A cleared location's change form (type 38) has flag 0x80000000;
    checked against the save's "Dungeons Cleared" stat (8 of 8)."""
    kw = None
    for fid, _f, subs in lo.plugin("Skyrim.esm").records("KYWD"):
        if skydata.edid(subs) == "LocTypeClearable":
            kw = lo.runtime_id("Skyrim.esm", fid)
    by_marker, by_name = {}, {}
    if kw is None:
        return by_marker, by_name, set()
    for rid, (name, _f, subs) in lo.winning("LCTN").items():
        k = subs.get("KWDA", [b""])[0]
        kws = {lo.runtime_id(name, x) for x in struct.unpack("<%dI" % (len(k) // 4), k[: len(k) // 4 * 4])}
        if kw not in kws:
            continue
        m = subs.get("MNAM", [None])[0]
        if m and len(m) == 4:
            mk = lo.runtime_id(name, struct.unpack("<I", m)[0])
            if mk is not None:
                by_marker[mk] = rid
        full = subs.get("FULL", [None])[0]
        if full:
            by_name[lo.plugin(name).text(full)] = rid
    cleared = {fid for fid, _t, cflags, _v, _d in s.change_forms({38}) if cflags & 0x80000000}
    return by_marker, by_name, cleared


def found_names(path, lo, all_markers):
    """Names of the places another save of this character had found (for "found this session")."""
    try:
        b = ess.Save(path)
    except Exception:
        return None
    return {all_markers[fid][2] for fid, st in marker_states(b, all_markers).items() if st & 2 and all_markers[fid][2]}


def atlas(s, lo, loc=None, before=None):
    """Found markers: {"markers": [...], "holds": {hold: n found}, "found": n, "heard": n, "player": {...}}
    before: names of the places found at the start of this session, or a path to that save (None: unknown)."""
    loc = loc or save_plan.Locator(s, lo)
    all_markers = _scan_markers(lo)
    states = marker_states(s, all_markers)
    if isinstance(before, str):
        before = found_names(before, lo, all_markers)
    try:
        by_marker, by_name, cleared = clearable(s, lo)
    except Exception:
        logger.warning("atlas: could not tell which places are cleared", exc_info=True)
        by_marker, by_name, cleared = {}, {}, set()
    unplaced = []
    rows, holds = [], collections.Counter()
    for fid, st in states.items():
        plugin, local, name, tnam = all_markers[fid]
        if not name:
            continue
        p = lo.plugin(plugin)
        rec = p.record(local)
        data = rec[2].get("DATA") if rec else None
        cell = p.parent_cell(local)
        world = p.cell_world(cell) if cell is not None else None
        if not data or world is None:
            continue
        x, y = struct.unpack_from("<ff", data[0])
        wid = lo.runtime_id(plugin, world)
        hold = None
        try:
            near = loc.marker_location(fid)
            hold = loc.hold(near)[0] if near else None
            if hold is None and on_skyrim_map(lo, wid) and tamriel_id(lo) is not None:
                # walled cities are their own worldspaces: go by where they stand on Tamriel's map
                near = loc.grid_location(tamriel_id(lo), x, y, near=True)
                hold = loc.hold(near)[0] if near else None
        except Exception:
            unplaced.append(name)
        place = by_marker.get(fid) or by_name.get(name)
        found = bool(st & 2)
        rows.append(
            {
                "name": name,
                "type": tnam,
                "group": GROUP.get(tnam, "landmark"),
                "x": round(x),
                "y": round(y),
                "map": on_skyrim_map(lo, wid),
                "found": found,
                "hold": hold,
                "cleared": None if place is None else place in cleared,
                "new": bool(found and before is not None and name not in before),
            }
        )
    if unplaced:
        logger.warning("atlas: no hold found for %d place(s), e.g. %s", len(unplaced), unplaced[0])
    grid = hold_grid(s, lo, loc)
    labels = hold_labels(s, lo, loc, grid)
    for r in rows:  # far from any tagged map cell: the nearest hold's middle decides
        if r["hold"] is None and r["map"] and labels:
            r["hold"] = min(labels, key=lambda h: (labels[h][0] - r["x"]) ** 2 + (labels[h][1] - r["y"]) ** 2)
        if r["found"]:
            holds[r["hold"] or "Elsewhere"] += 1
    rows.sort(key=lambda r: (not r["found"], r["name"]))
    return {
        "markers": rows,
        "holds": dict(holds),
        "found": sum(r["found"] for r in rows),
        "heard": sum(not r["found"] for r in rows),
        "player": player_position(s, lo, loc, all_markers),
        "labels": labels,
        "session_known": before is not None,
        "grid": grid
        and {
            "holds": grid["holds"],
            "x0": grid["x0"],
            "y1": grid["y1"],
            "rows": ["".join(chr(65 + v) if v >= 0 else "." for v in row) for row in filled(grid["rows"])],
        },
    }


_PARENT = {}
_TAMRIEL = []


def tamriel_id(lo):
    if not _TAMRIEL:
        _TAMRIEL.append(None)
        for fid, _f, subs in lo.plugin("Skyrim.esm").records("WRLD"):
            if skydata.edid(subs) == TAMRIEL_EDID:
                _TAMRIEL[0] = lo.runtime_id("Skyrim.esm", fid)
    return _TAMRIEL[0]


def on_skyrim_map(lo, wid):
    """True for Tamriel and the walled cities' worldspaces (they share Tamriel's coordinates)."""
    if wid not in _PARENT:
        rec = lo.record(wid)
        edid = skydata.edid(rec[3]) if rec else ""
        parent = None
        if rec and "WNAM" in rec[3]:
            p = lo.record(lo.runtime_id(rec[0], struct.unpack_from("<I", rec[3]["WNAM"][0])[0]))
            parent = skydata.edid(p[3]) if p else None
        # a child world shares Tamriel's coordinates only with PNAM bit 0x40 (checked: the walled cities,
        # Deepwood and Fallowstone have it; Fort Dawnguard, the Forgotten Vale, Karthspire, Japhet's Folly do not)
        use = struct.unpack_from("<H", rec[3]["PNAM"][0].ljust(2, b"\0"))[0] if rec and "PNAM" in rec[3] else 0
        _PARENT[wid] = edid == TAMRIEL_EDID or (parent == TAMRIEL_EDID and bool(use & 0x40))
    return _PARENT[wid]


def player_position(s, lo, loc, all_markers):
    """{"x", "y", "place", "inside"} on the Skyrim map, or {"place"} when it can't be placed."""
    mv = loc.moved().get(0x14)
    if not mv:
        return None
    space, x, y = mv
    rec = lo.record(space)
    if rec and rec[1] == "WRLD":
        where = loc.space_location(space, x, y, 0)
        place = loc.hold(where)[1] if where else None
        return (
            {"x": round(x), "y": round(y), "place": place, "inside": False}
            if on_skyrim_map(lo, space)
            else {"place": place}
        )
    if rec and rec[1] == "CELL":
        name = loc.name(space)
        where = loc.cell_location(space, x, y, 0)
        seen = set()
        while where and where not in seen:  # the location's own map marker, or its parent's
            seen.add(where)
            lr = lo.record(where)
            if not lr:
                break
            mk = loc.field_id(lr[0], lr[3], "MNAM")
            if mk in all_markers:
                plugin, local, _n, _t = all_markers[mk]
                p = lo.plugin(plugin)
                mrec = p.record(local)
                cell = p.parent_cell(local)
                world = p.cell_world(cell) if cell is not None else None
                if mrec and "DATA" in mrec[2] and world is not None and on_skyrim_map(lo, lo.runtime_id(plugin, world)):
                    mx, my = struct.unpack_from("<ff", mrec[2]["DATA"][0])
                    return {"x": round(mx), "y": round(my), "place": name, "inside": True}
            where = loc.field_id(lr[0], lr[3], "PNAM")
        return {"place": name}
    return None


def filled(rows, reach=6):
    """The hold grid with its gaps filled: only cells holding a location know their hold, so each empty cell
    takes the hold of the nearest known one, up to reach cells away (so the sea stays empty)."""
    h, w = len(rows), len(rows[0])
    out = [list(r) for r in rows]
    edge = [(r, c) for r in range(h) for c in range(w) if out[r][c] >= 0]
    for _ in range(reach):
        nxt = []
        for r, c in edge:
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < h and 0 <= cc < w and out[rr][cc] < 0:
                    out[rr][cc] = out[r][c]
                    nxt.append((rr, cc))
        edge = nxt
    return out


def hold_labels(s, lo, loc, g=None):
    """{hold: [x, y]}: where to write each hold's name (the middle of its map cells)."""
    g = g or hold_grid(s, lo, loc)
    if not g:
        return {}
    acc = collections.defaultdict(lambda: [0, 0, 0])
    for r, row in enumerate(g["rows"]):
        for c, v in enumerate(row):
            if v >= 0:
                a = acc[g["holds"][v]]
                a[0] += g["x0"] + c
                a[1] += g["y1"] - r
                a[2] += 1
    return {h: [round((a[0] / a[2] + 0.5) * 4096), round((a[1] / a[2] + 0.5) * 4096)] for h, a in acc.items()}


def hold_grid(s, lo, loc=None, world_edid=TAMRIEL_EDID, lo_cell=-64, hi_cell=63):
    """Hold of every exterior cell of a worldspace, for drawing hold borders:
    {"holds": [names], "x0": .., "y0": .., "w": .., "h": .., "rows": [[index or -1, ...] top (north) row first]}"""
    loc = loc or save_plan.Locator(s, lo)
    world = None
    for fid, _f, subs in lo.plugin("Skyrim.esm").records("WRLD"):
        if skydata.edid(subs) == world_edid:
            world = lo.runtime_id("Skyrim.esm", fid)
    if world is None:
        return None
    names, rows = [], []
    for cy in range(hi_cell, lo_cell - 1, -1):
        row = []
        for cx in range(lo_cell, hi_cell + 1):
            where = loc.grid_location(world, cx * 4096 + 2048, cy * 4096 + 2048)
            h = loc.hold(where)[0] if where else None
            if h and h not in names:
                names.append(h)
            row.append(names.index(h) if h else -1)
        rows.append(row)
    return {
        "holds": names,
        "x0": lo_cell,
        "y1": hi_cell,
        "w": hi_cell - lo_cell + 1,
        "h": hi_cell - lo_cell + 1,
        "rows": rows,
    }


def main():
    s = ess.Save(sr.pick_save(None))
    lo = skydata.LoadOrder(s)
    a = atlas(s, lo)
    print("found %d, heard of %d, player %s" % (a["found"], a["heard"], a["player"]))
    print("off the Skyrim map:", sum(not m["map"] for m in a["markers"]), "| labels:", a["labels"])
    for hold, n in sorted(a["holds"].items(), key=lambda kv: -kv[1]):
        print("  %-14s %d" % (hold, n))
    if "--grid" in sys.argv:
        g = hold_grid(s, lo)
        print(g["holds"])
        for row in g["rows"][::4]:
            print("".join(".ABCDEFGHIJKLMNOP"[v + 1] for v in row[::2]))


if __name__ == "__main__":
    main()
