"""Quests from a save: journal state, objectives with their aliases filled in (the 'quests' section)."""

import re
import struct

from . import ess, skydata
from .ess import saved_globals

QUEST_TYPES = {
    0: "Background",
    1: "Main Quest",
    2: "College of Winterhold",
    3: "Thieves Guild",
    4: "Dark Brotherhood",
    5: "Companions",
    6: "Miscellaneous",
    7: "Daedric",
    8: "Side Quest",
    9: "Civil War",
    10: "Dawnguard",
    11: "Dragonborn",
}
OBJ_DISPLAYED = {1, 3, 5}


class QuestInfo:
    def __init__(self, plugin, subs):
        self.plugin = plugin.name
        self.edid = skydata.edid(subs, "?")
        self.name = plugin.text(subs.get("FULL", [None])[0]) or ""
        dn = subs.get("DNAM", [b""])[0]
        self.type = struct.unpack_from("<I", dn, 8)[0] if len(dn) >= 12 else 0
        self.objectives, self.log_stages = {}, set()
        self.aliases = {}
        self.targets = {}  # objective -> [alias ids its quest markers point at] (QSTA)
        cur_obj = cur_stage = alias_id = None
        for t, d in subs["_seq"]:
            if t in ("ALST", "ALLS"):
                alias_id = struct.unpack("<I", d)[0]
            elif t == "ALID" and alias_id is not None:
                self.aliases[d.rstrip(b"\0").decode("cp1252").casefold()] = alias_id
            elif t == "INDX":
                cur_stage = struct.unpack_from("<H", d, 0)[0]
            elif t == "CNAM" and cur_stage is not None:
                self.log_stages.add(cur_stage)
            elif t == "QOBJ":
                cur_obj = struct.unpack_from("<H", d, 0)[0]
            elif t == "NNAM" and cur_obj is not None and cur_obj not in self.objectives:
                self.objectives[cur_obj] = plugin.text(d) or ""
            elif t == "QSTA" and cur_obj is not None and alias_id is None:
                self.targets.setdefault(cur_obj, []).append(struct.unpack_from("<i", d, 0)[0])


_QCACHE = {}


def quest_records(lo, plugin_name):
    if plugin_name not in _QCACHE:
        p = lo.plugin(plugin_name)
        own = len(p.masters)
        light = plugin_name.lower() in {x.lower() for x in lo.light}
        recs = {}
        for fid, _fl, subs in p.records("QUST"):
            if fid >> 24 == own:
                recs[fid & (0xFFF if light else 0xFFFFFF)] = QuestInfo(p, subs)
        _QCACHE[plugin_name] = recs
    return _QCACHE[plugin_name]


def quest_state(data, cflags):
    """-> (runtime flags, {stage: done}, {objective: state}) or None if the layout isn't understood."""
    try:
        r, qf, stages, objs = quest_state_cursor(data, cflags)
    except (IndexError, struct.error):  # truncated record (seen 2026-11-30, an 84-byte quest form)
        return None
    if any(v > 1 for v in stages.values()) or any(v > 5 for v in objs.values()):
        return None
    return qf, stages, objs


def quest_state_cursor(data, cflags):
    r = ess.R(data)
    if cflags & 0x1:
        r.u32()
        r.u16()
    qf = r.u16() if cflags & 0x2 else 0
    stages, objs = {}, {}
    if cflags & 0x80000000:
        for _ in range(r.vsval()):
            stage = r.u16()
            stages[stage] = r.u8()
        for _ in range(r.vsval()):
            index = r.u32()
            objs[index] = r.u32()
    return r, qf, stages, objs


def location_aliases(s, r, known, data):
    """Location alias fills, stored right after the reference aliases: u32 count, then (u32 alias, refid).
    (2026-11-30, CR05: locationhold -> Falkreath, location -> Crossroads Watchtower.) Leaves r where the
    table ends, or untouched (and returns {}) when the bytes there don't look like the table."""
    start = r.o
    try:
        count = r.u32()
        if not 0 < count <= len(known) or r.o + count * 7 > len(data):
            raise ValueError
        out = {}
        for _ in range(count):
            alias = r.u32()
            if alias not in known or alias in out:
                raise ValueError
            out[alias] = s.resolve(r.refid())
        return out
    except (IndexError, ValueError, struct.error):
        r.o = start
        return {}


def quest_aliases(s, data, flags, quest):
    """Read recognized quest alias assignments and the later reference overrides."""
    if not flags & 0x08000000:
        return {}
    known = set(quest.aliases.values())
    try:
        r, _, _, _ = quest_state_cursor(data, flags)
        if r.u8() != 0:
            return {}
        count = r.u32()
        if count > len(known) or r.o + count * 8 > len(data):
            return {}
        refs = {}
        for _ in range(count):
            alias = r.u32()
            if r.u8() != 0 or alias not in known or alias in refs:
                return {}
            refs[alias] = s.resolve(r.refid())
        refs.update(location_aliases(s, r, known, data))
        marker = bytes.fromhex("010000000401000000")
        offset = data.find(marker, r.o)
        if offset < 0 or data.find(marker, offset + 1) >= 0:
            return refs
        r.o = offset + len(marker)
        count = r.vsval()
        if count > len(known) or r.o + count * 7 > len(data):
            return refs
        overrides = {r.u32(): s.resolve(r.refid()) for _ in range(count)}
        if len(overrides) == count and overrides.keys() <= known:
            refs.update(overrides)
        return refs
    except (IndexError, ValueError, struct.error):
        return {}


class QuestNames:
    def __init__(self, lo):
        self.lo = lo
        self.cache = {}

    def name(self, fid):
        if fid not in self.cache:
            self.cache[fid] = None
            self.cache[fid] = self.lookup(fid)
        return self.cache[fid]

    NAMED = {
        "LCTN",
        "NPC_",
        "BOOK",
        "MISC",
        "ALCH",
        "WEAP",
        "ARMO",
        "AMMO",
        "SLGM",
        "SCRL",
        "INGR",
        "KEYM",
        "CELL",
        "ACHR",
        "REFR",
    }

    def lookup(self, fid):
        rec = self.lo.record(fid)
        if rec is None or rec[1] not in self.NAMED:
            return None
        owner, kind, _, fields = rec
        name = self.lo.plugin(owner).text(fields.get("FULL", [None])[0])
        if name:
            return name
        base = fields.get("NAME")
        if kind in ("ACHR", "REFR") and base:
            base_id = self.lo.runtime_id(owner, struct.unpack("<I", base[0])[0])
            return self.name(base_id) if base_id else None
        return None


def global_values(s, lo):
    """-> {global editor id (casefolded): value} for the globals stored in the save. Cached per save."""
    cached = getattr(s, "_global_values", None)
    if cached is None:
        cached = s._global_values = {}
        # Plugin defaults first (the save only stores globals that changed), then the saved values.
        for name in (*s.plugins, *s.light_plugins):
            plugin = lo.plugin(name)
            for _, _, subs in plugin.records("GLOB"):
                edid = skydata.edid(subs)
                fltv = subs.get("FLTV", [b""])[0]
                if edid and len(fltv) >= 4:
                    cached[edid.casefold()] = struct.unpack("<f", fltv[:4])[0]
        for fid, value in saved_globals(s):
            rec = lo.record(fid) if fid else None
            if rec:
                edid = skydata.edid(rec[3])
                cached[edid.casefold()] = value
    return cached


def tidy(text, aliases=None, refs=None, names=None, globals_=None):
    if globals_:

        def glob(match):
            value = globals_.get(match.group(1).casefold())
            return match.group(0) if value is None else "%g" % value

        text = re.sub(r"<Global=([^>]+)>", glob, text)

    def rep(match):
        key = match.group(1)
        if aliases is not None:
            fid = refs.get(aliases.get(key.casefold()))
            name = names.name(fid) if fid else None
            if name:
                return name
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key.split(".")[0]).lower()
        return "[%s]" % words.replace("alias ", "")

    return re.sub(r"<Alias[^=]*=([^>]+)>", rep, text)


def quest_data(s, lo, all_quests=False):
    """-> dict active [(cat, label, src, [objective lines])], completed / ended / failed [(cat, label, src)],
    odd (count of entries with an unexpected layout), targets (one list per active entry, same order:
    [(objective line, [runtime ids of the references / locations its quest markers point at])])."""
    active, done, ended, failed, odd, targets = [], [], [], [], 0, []
    names = QuestNames(lo)
    for fid, _t, cflags, _v, data in s.change_forms({8}):
        if fid is None:
            continue
        owner, local = lo.owner(fid)
        if not owner:
            continue
        q = quest_records(lo, owner).get(local)
        if q is None:
            continue
        st = quest_state(data, cflags)
        if st is None:
            odd += 1
            continue
        qf, stages, objs = st
        myrwatch = owner.lower() == "cceejsse002-tower.esl" and q.edid.casefold() == "cceejsse002_magetowerquest"
        done_stages = {k for k, v in stages.items() if v}
        shown = (done_stages & q.log_stages) or any(v in OBJ_DISPLAYED for v in objs.values())
        # Untyped (type 0) quests still appear in the journal once they log an entry or show an
        # objective - most Creation Club quests and some vanilla ones (Forbidden Legend) are untyped.
        journal = bool(q.name and (q.type != 0 or myrwatch or any(v in OBJ_DISPLAYED for v in objs.values())))
        if not journal and not all_quests:
            continue
        myrwatch_started = myrwatch and 10 in done_stages
        running = qf & 0x1
        label = q.name or q.edid
        cat = "Side Quest" if myrwatch or q.type == 0 else QUEST_TYPES.get(q.type, str(q.type))
        src = "" if owner.lower() in ("skyrim.esm", "update.esm") else "  [%s]" % owner
        if qf & 0x40:
            failed.append((cat, label, src))
        elif qf & 0x2:
            done.append((cat, label, src))
        elif running and (shown or myrwatch_started or (all_quests and not journal)):
            shown_objs = [i for i, v in sorted(objs.items()) if v == 1]
            current = [q.objectives.get(i, "objective %d" % i) for i in shown_objs]
            want_refs = any("<Alias" in line for line in current) or any(q.targets.get(i) for i in shown_objs)
            refs = quest_aliases(s, data, cflags, q) if want_refs else {}
            globals_ = global_values(s, lo) if any("<Global=" in line for line in current) else None
            cur = [tidy(line, q.aliases, refs, names, globals_) for line in current]
            targets.append(
                [
                    (line, [refs[a] for a in q.targets.get(i, []) if refs.get(a)])
                    for i, line in zip(shown_objs, cur, strict=True)
                ]
            )
            if not cur and myrwatch_started and 60 not in done_stages:
                cur = ["Investigate Myrwatch reached; Enter Myrwatch pending (saved stages)"]
            elif not cur and journal:
                cur = ["No displayed objective recorded"]
            active.append((cat, label, src, cur))
        elif not running and done_stages and shown:
            ended.append((cat, label, src))
    return {"active": active, "completed": done, "ended": ended, "failed": failed, "odd": odd, "targets": targets}


def quests(s, lo, all_quests=False):
    q = quest_data(s, lo, all_quests)
    active, done, ended, failed, odd = q["active"], q["completed"], q["ended"], q["failed"], q["odd"]
    yield "ACTIVE (%d)" % len(active)
    for cat, label, src, cur in sorted(active):
        yield "  %-22s %s%s" % (cat, label, src)
        for c in cur:
            yield "  %22s   -> %s" % ("", c)
    yield ""
    yield "COMPLETED (%d)" % len(done)
    for cat, label, src in sorted(done):
        yield "  %-22s %s%s" % (cat, label, src)
    if ended:
        yield ""
        yield "ENDED without a 'completed' mark (%d) - finished misc tasks or quests closed by another path" % len(
            ended
        )
        for cat, label, src in sorted(ended):
            yield "  %-22s %s%s" % (cat, label, src)
    if failed:
        yield ""
        yield "FAILED (%d)" % len(failed)
        for cat, label, src in sorted(failed):
            yield "  %-22s %s%s" % (cat, label, src)
    if odd:
        yield ""
        yield "(%d quest entries had an unexpected layout and were skipped)" % odd
