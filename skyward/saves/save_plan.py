r"""'next' section of save_report.py, plus the play diary.

next   WHERE TO GO: the open journal objectives grouped by hold, using the places their quest markers point at
       (the same targets the in-game map shows - nothing you couldn't already see).
       GOING STALE: active quests whose objectives haven't moved for SESSIONS_STALE or more play sessions.
diary  Playthrough Log.md in the reports folder - one entry per play session, newest first, rebuilt from the
       snapshots (save_changes.py) whenever 'changes', 'next' or 'diary' runs.

Locating a marker target (best effort, plugin data + the save):
  location alias -> that location; actor/object the save shows as moved -> its saved cell or map position;
  placed reference -> the location lists (LCTN persistent / unique refs), else its cell's location, else (exterior)
  the map cell at its position, else (interior without one) where the cell's exit door leads.
  The hold is the nearest parent location with the LocTypeHold keyword."""

import collections
import math
import os
import re
import struct
import textwrap

from . import save_changes as sc
from . import skydata

SESSIONS_STALE = 2  # no progress across at least this many earlier play sessions
HOLD_NAMES = {
    "whiterun": "Whiterun Hold",
    "falkreath": "Falkreath Hold",
    "the rift": "The Rift",
    "the pale": "The Pale",
    "the reach": "The Reach",
}
DIARY = "Playthrough Log.md"


# ------------------------------------------------------------------------------------- locator
class Locator:
    def __init__(self, s, lo):
        self.s, self.lo = s, lo
        self._moved = None
        self._rev, self._grid, self._edid, self._hold = {}, {}, {}, {}

    # -- plugin data helpers
    def edid(self, fid):
        if fid not in self._edid:
            r = self.lo.record(fid) if fid else None
            self._edid[fid] = skydata.edid(r[3]) if r else None
        return self._edid[fid]

    def name(self, fid):
        r = self.lo.record(fid) if fid else None
        return self.lo.plugin(r[0]).text(r[3].get("FULL", [None])[0]) if r else None

    def field_id(self, owner, subs, tag, offset=0):
        """A form-id field of a record (master-relative in `owner`) as a runtime id, or None."""
        d = subs.get(tag)
        if not d or len(d[0]) < offset + 4:
            return None
        return self.lo.runtime_id(owner, struct.unpack_from("<I", d[0], offset)[0])

    def ref_locations(self, owner):
        """{runtime ref or unique NPC id: runtime LCTN id} from a plugin's location reference lists."""
        if owner not in self._rev:
            m = {}
            for lfid, _f, subs in self.lo.plugin(owner).records("LCTN"):
                loc = self.lo.runtime_id(owner, lfid)
                for tag, step, offs in (
                    ("ACPR", 12, (0,)),
                    ("LCPR", 12, (0,)),
                    ("RCPR", 4, (0,)),
                    ("ACUN", 12, (0, 4)),
                    ("LCUN", 12, (0, 4)),
                    ("ACEP", 12, (0,)),
                    ("LCEP", 12, (0,)),
                    ("ACID", 8, (0,)),
                    ("LCID", 8, (0,)),
                ):
                    for d in subs.get(tag, []):
                        for o in range(0, len(d) - step + 1, step):
                            for off in offs:
                                ref = self.lo.runtime_id(owner, struct.unpack_from("<I", d, o + off)[0])
                                if ref is not None:
                                    m.setdefault(ref, loc)
            self._rev[owner] = m
        return self._rev[owner]

    def moved(self):
        """{runtime ref id: (cell or worldspace id, x, y)} for references the save stores a position for."""
        if self._moved is None:
            self._moved = {}
            for fid, _t, flags, _v, data in self.s.change_forms({0, 1}):
                if fid is None or not flags & 0x06 or len(data) < 15:
                    continue
                b0, b1, b2 = data[0:3]
                space = self.s.resolve((b0 << 16) | (b1 << 8) | b2)
                x, y = struct.unpack_from("<ff", data, 3)
                if space and all(map(math.isfinite, (x, y))):
                    self._moved[fid] = (space, x, y)
        return self._moved

    def grid_location(self, world, x, y, near=False):
        """Location of the exterior map cell at a position, from the plugin that defines the worldspace.
        near=True: the nearest map cell that has one (only good enough to tell the hold)."""
        if world not in self._grid:
            owner, low = self.lo.owner(world)
            grid = {}
            if owner:
                p = self.lo.plugin(owner)
                wlocal = (len(p.masters) << 24) | low
                p.index()
                for cell, w in p._world.items():
                    if w != wlocal:
                        continue
                    rec = p.record(cell)
                    xclc = rec[2].get("XCLC") if rec else None
                    loc = self.field_id(owner, rec[2], "XLCN") if xclc else None
                    if loc:
                        grid[struct.unpack_from("<ii", xclc[0])] = loc
            self._grid[world] = grid
        grid, gx, gy = self._grid[world], math.floor(x / 4096), math.floor(y / 4096)
        if not near:
            return grid.get((gx, gy))
        for radius in range(0, 7):  # nearest map cell that has a location, ring by ring
            ring = [
                (gx + dx, gy + dy)
                for dx in range(-radius, radius + 1)
                for dy in range(-radius, radius + 1)
                if max(abs(dx), abs(dy)) == radius and (gx + dx, gy + dy) in grid
            ]
            if ring:
                return grid[min(ring, key=lambda c: (c[0] - gx) ** 2 + (c[1] - gy) ** 2)]
        return None

    # -- the lookup
    def location(self, fid, depth=0, lists=True):
        """Runtime LCTN id for a quest marker target, or None. lists=False skips the LCTN reference lists
        and goes by where the reference stands (for a location's own map marker)."""
        if not fid or depth > 3:
            return None
        if fid in self.moved():
            space, x, y = self.moved()[fid]
            hit = self.space_location(space, x, y, depth)
            if hit:
                return hit
        rec = self.lo.record(fid) if fid >> 24 != 0xFF else None
        if rec is None:
            return None
        owner, kind, _fl, subs = rec
        if kind == "LCTN":
            return fid
        if kind not in ("REFR", "ACHR", "NPC_"):
            return None
        hit = self.ref_locations(owner).get(fid) if lists or kind == "NPC_" else None
        if hit or kind == "NPC_":
            return hit
        cell = self.lo.parent_cell(fid)
        if not cell:
            return None
        data = subs.get("DATA")
        x, y = struct.unpack_from("<ff", data[0]) if data and len(data[0]) >= 8 else (None, None)
        return self.cell_location(cell, x, y, depth)

    def marker_location(self, marker):
        """Location around a map marker standing in the open world (nearest map cell with a location)."""
        rec = self.lo.record(marker)
        cell = self.lo.parent_cell(marker) if rec else None
        crec = self.lo.record(cell) if cell else None
        data = rec[3].get("DATA") if rec else None
        if not crec or not data or len(data[0]) < 8:
            return None
        p = self.lo.plugin(crec[0])
        world = p.cell_world((len(p.masters) << 24) | (cell & 0xFFFFFF))
        if world is None:
            return None
        return self.grid_location(self.lo.runtime_id(crec[0], world), *struct.unpack_from("<ff", data[0]), near=True)

    def space_location(self, space, x, y, depth):
        rec = self.lo.record(space)
        if rec and rec[1] == "WRLD":
            return self.grid_location(space, x, y)
        if rec and rec[1] == "CELL":
            return self.cell_location(space, x, y, depth)
        return None

    def cell_location(self, cell, x, y, depth):
        rec = self.lo.record(cell)
        if rec is None:
            return None
        owner, _k, _f, subs = rec
        loc = self.field_id(owner, subs, "XLCN")
        if loc:
            return loc
        p = self.lo.plugin(owner)
        local = (len(p.masters) << 24) | (cell & (0xFFF if cell >> 24 == 0xFE else 0xFFFFFF))
        world = p.cell_world(local)
        if world is not None:  # exterior (or a worldspace's persistent cell): use the map position
            return self.grid_location(self.lo.runtime_id(owner, world), x, y) if x is not None else None
        for ref in p.cells_in(local):  # interior without a location: follow its exit door
            r = p.record(ref)
            if r and r[0] == "REFR" and "XTEL" in r[2]:
                dest = self.field_id(owner, r[2], "XTEL")
                hit = self.location(dest, depth + 1) if dest else None
                if hit:
                    return hit
        return None

    def hold(self, loc):
        """(hold name or None, place name) for a location."""
        if loc in self._hold:
            return self._hold[loc]
        place, cur, seen = None, loc, set()
        while cur and cur not in seen:
            seen.add(cur)
            rec = self.lo.record(cur)
            if rec is None:
                break
            owner, _k, _f, subs = rec
            name = self.lo.plugin(owner).text(subs.get("FULL", [None])[0])
            place = place or name
            kws = subs.get("KWDA", [b""])[0]
            if any(
                self.edid(self.lo.runtime_id(owner, k)) == "LocTypeHold"
                for (k,) in struct.iter_unpack("<I", kws[: len(kws) // 4 * 4])
            ):
                hold = HOLD_NAMES.get((name or "").lower(), name)
                self._hold[loc] = (hold, place if cur != loc else hold)
                return self._hold[loc]
            parent = self.field_id(owner, subs, "PNAM")
            if parent is None or self.edid(parent) == "TamrielLocation":
                # no hold above it (e.g. a DLC area): try where its map marker stands
                marker = self.field_id(owner, subs, "MNAM")
                hit = self.marker_location(marker) if marker else None
                if hit and hit not in seen:
                    held = self.hold(hit)
                    self._hold[loc] = (held[0], place or held[1])
                    return self._hold[loc]
                break
            cur = parent
        self._hold[loc] = (None, place)
        return self._hold[loc]


# --------------------------------------------------------------------------------------- next
def where_to_go(s, lo, sr):
    q = sr.quest_data(s, lo)
    loc = Locator(s, lo)
    by_hold = collections.defaultdict(list)  # hold -> [(quest, objective, places)]
    nowhere = []
    for (_cat, label, _src, _cur), objs in zip(q["active"], q["targets"], strict=True):
        for line, fids in objs:
            places = collections.defaultdict(list)
            for fid in fids:
                where = loc.location(fid)
                if where:
                    hold, place = loc.hold(where)
                    if place and place not in places[hold]:
                        places[hold].append(place)
            if places:
                for hold, names in places.items():
                    by_hold[hold or "Outside the holds"].append((label, line, names))
            else:
                nowhere.append((label, line))
    return by_hold, nowhere, q


def stale_quests(cur, snaps):
    """[(quest key, objectives, sessions without progress, playtime since, oldest-snapshot flag)]."""
    sess = sc.sessions([x for x in snaps if x["playtime"] <= cur["playtime"]])
    if not sess:
        return []
    flat = [(i, snap) for i, group in enumerate(sess) for snap in group]
    out = []
    for key, objs in cur["quests"]["active"].items():
        since_i, since_snap = None, None
        for i, snap in reversed(flat):
            if snap["quests"]["active"].get(key) != objs:
                break
            since_i, since_snap = i, snap
        if since_snap is None:
            continue
        idle = len(sess) - 1 - since_i  # earlier sessions it went through untouched
        if idle >= SESSIONS_STALE:
            out.append((key, objs, idle, cur["playtime"] - since_snap["playtime"], since_snap is flat[0][1]))
    return sorted(out, key=lambda r: (-r[3], r[0]))


def next_up(s, lo, sr):
    cur = sc.snapshot_for(sr, s.path, s, lo)
    snaps = sc.all_snapshots(sr, cur["char"], lo)
    sess = sc.sessions([x for x in snaps if x["playtime"] <= cur["playtime"]])
    if sess and sess[-1]:
        first = sess[-1][0]
        prev = [x for x in snaps if x["playtime"] < first["playtime"]]
        played = cur["playtime"] - (prev[-1]["playtime"] if prev else first["playtime"])
        yield "This session: %d save(s) since %s, about %s played (%d session(s) on record)" % (
            len(sess[-1]),
            sc.when(first),
            sc.hms(played),
            len(sess),
        )
        yield ""
    by_hold, nowhere, q = where_to_go(s, lo, sr)
    yield "WHERE TO GO - open objectives by the hold their quest markers are in (%d quests)" % len(q["active"])
    for hold, rows in sorted(by_hold.items(), key=lambda kv: (-len({r[0] for r in kv[1]}), kv[0])):
        yield ""
        yield "  %s (%d)" % (hold.upper(), len({r[0] for r in rows}))
        for quest, line, places in sorted(rows, key=lambda r: (", ".join(r[2]), r[0])):
            yield "    %-30s %-26s %s" % (quest[:30], ", ".join(places)[:26], line)
    if nowhere:
        yield ""
        yield "  NO MAP TARGET I CAN PLACE (%d) - marker on a carried item, a person who travels, or none" % len(
            nowhere
        )
        for quest, line in sorted(nowhere):
            yield "    %-30s %s" % (quest[:30], line)
    yield ""
    stale = stale_quests(cur, snaps)
    if len(sess) <= SESSIONS_STALE:
        yield "GOING STALE: needs %d+ earlier play sessions on record (have %d); shows up as snapshots build up." % (
            SESSIONS_STALE + 1,
            len(sess),
        )
    elif stale:
        yield "GOING STALE - active quests whose objectives haven't moved for %d+ play sessions (%d of %d)" % (
            SESSIONS_STALE,
            len(stale),
            len(cur["quests"]["active"]),
        )
        groups = collections.OrderedDict()
        for key, _objs, idle, secs, oldest in stale:
            groups.setdefault((idle, oldest), [secs, []])[1].append(re.sub(r"\s+\[.*$|\s+#\d+$", "", key))
        for (idle, oldest), (secs, names) in groups.items():
            yield ""
            yield (
                "  untouched since the oldest snapshot (%d sessions, %s+ played):" % (idle, sc.hms(secs))
                if oldest
                else "  no progress in the last %d sessions (%s played):" % (idle, sc.hms(secs))
            )
            for row in textwrap.wrap(", ".join(sorted(set(names))), 104):
                yield "    " + row
    else:
        yield "GOING STALE: none - every active quest moved within the last %d sessions." % SESSIONS_STALE
    write_diary(sr, snaps)


# -------------------------------------------------------------------------------------- diary
def diary_text(snaps):
    sess = sc.sessions(snaps)
    if not sess:
        return None
    name = snaps[-1]["name"]
    out = [
        "# Playthrough Log - %s" % name,
        "",
        "One entry per play session, newest first. Rebuilt by `python -m skyward.saves.save_report changes` "
        "(or `next` / `diary`) from the save snapshots - don't edit by hand. Items you used, sold or stored "
        "are left out; `changes --since` shows those.",
        "",
    ]
    for n in range(len(sess) - 1, -1, -1):
        last = sess[n][-1]
        start = sess[n][0]
        stamp = sc.datetime.datetime.fromisoformat(start["saved"]).strftime("%a %b %d %Y, %H:%M")
        if n == 0:
            out += [
                "## Session %d - %s" % (n + 1, stamp),
                "",
                "Oldest save on record: %s, level %d, %s played, in %s."
                % (sc.short(last["save"]), last["level"], sc.hms(last["playtime"]), last["location"]),
                "",
            ]
            continue
        base = sess[n - 1][-1]
        head = "+%s played" % sc.hms(last["playtime"] - base["playtime"])
        if last["level"] != base["level"]:
            head += ", level %d -> %d" % (base["level"], last["level"])
        out += [
            "## Session %d - %s (%s)" % (n + 1, stamp, head),
            "",
            "Ended at %s in %s (%d save%s this session)."
            % (sc.short(last["save"]), last["location"], len(sess[n]), "" if len(sess[n]) == 1 else "s"),
            "",
            "```text",
        ]
        lines = list(sc.diff_lines(base, last))
        cut = [i for i, line in enumerate(lines) if line.startswith("ITEMS GONE")]  # always the last block
        lines = lines[: cut[0]] if cut else lines
        while lines and not lines[-1]:
            lines.pop()
        out += lines + ["```", ""]
    return "\n".join(out)


def write_diary(sr, snaps):
    text = diary_text(snaps)
    if text:
        with open(os.path.join(sr.OUT_DIR, DIARY), "w", encoding="utf-8") as f:
            f.write(text)


def diary(s, lo, sr):
    cur = sc.snapshot_for(sr, s.path, s, lo)
    snaps = sc.all_snapshots(sr, cur["char"], lo)
    write_diary(sr, snaps)
    sess = sc.sessions(snaps)
    yield "Wrote %s (%d sessions, %d saves on record)." % (os.path.join(sr.OUT_DIR, DIARY), len(sess), len(snaps))
