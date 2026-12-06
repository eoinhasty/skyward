"""Save health: size, Papyrus load, busiest scripts, plugin list (the 'health', 'scripts' and 'plugins' report sections)."""

import collections
import os

from .. import paths
from . import skydata


# -------------------------------------------------------------------------------------- health
def papyrus(s):
    p = s.papyrus()
    return p["size"], len(p["strings"]), len(p["scripts"]), [(nm, ref) for _iid, nm, ref in p["instances"]]


# ------------------------------------------------------------------------------------- scripts
def scripts(s, lo, name=None):
    """--script NAME: every instance of that script with its variables; otherwise the busiest scripts."""
    p = s.papyrus()
    if name:
        inst = s.script_vars(name)
        yield "%d instance(s) of %s" % (len(inst), name)
        for ref, vals in inst:
            fid = s.resolve(ref)
            owner = lo.owner(fid)[0] if fid else None
            yield "-- on %s%s" % ("%08X" % fid if fid else "(no object)", "  [%s]" % owner if owner else "")
            for k, val in sorted(vals.items(), key=lambda kv: kv[0].lower()):
                if isinstance(val, tuple):
                    continue  # object/array handles are not meaningful outside the game
                yield "     %-40s %s" % (k.strip(":").replace("_var", ""), val)
        return
    c = collections.Counter(nm for _iid, nm, _ref in p["instances"])
    yield "Most common scripts (use --script NAME to see one's variables):"
    for nm, n in c.most_common(25):
        yield "  %6d  %s" % (n, nm)


def health_numbers(s):
    """Save-bloat numbers: file sizes, script data, instances, unattached instances, change forms."""
    pap_size, nstr, nscripts, insts = papyrus(s)
    return {
        "size": os.path.getsize(s.path),
        "body": len(s.body),
        "papyrus": pap_size,
        "strings": nstr,
        "scripts": nscripts,
        "instances": len(insts),
        "unattached": sum(1 for _n, ref in insts if ref == 0),
        "changeforms": s.flt["changeform_count"],
        "_insts": insts,
    }


def health(s, lo):
    size = os.path.getsize(s.path)
    pap_size, nstr, nscripts, insts = papyrus(s)
    yield "Save file        %.1f MB on disk, %.1f MB unpacked" % (size / 1e6, len(s.body) / 1e6)
    yield "Script data      %.1f MB (%d%% of the save)" % (pap_size / 1e6, 100 * pap_size / len(s.body))
    yield "Change forms     %d (objects the game remembers changes for)" % s.flt["changeform_count"]
    yield "Scripts / inst.  %d script types, %d attached instances, %d strings" % (nscripts, len(insts), nstr)
    unatt = collections.Counter(name for name, ref in insts if ref == 0)
    yield "Unattached       %d instance(s)%s" % (
        sum(unatt.values()),
        "  (fine: normal for a modded game below a few hundred)"
        if sum(unatt.values()) < 300
        else "  (high - worth a ReSaver clean)",
    )
    for name, c in unatt.most_common(8):
        yield "                   %5d  %s" % (c, name)
    # which plugin's objects carry the instances
    per = collections.Counter()
    for _name, ref in insts:
        fid = s.resolve(ref)
        if not fid:
            continue
        owner, _ = lo.owner(fid)
        per[owner or ("created in game" if fid >> 24 == 0xFF else "unknown")] += 1
    yield "Instances by plugin of the object they sit on (top 12):"
    for p, c in per.most_common(12):
        yield "  %6d  %s" % (c, p)
    verdict = "healthy" if pap_size < 15e6 and sum(unatt.values()) < 300 else "check"
    yield "Verdict          %s (warning signs: script data > 15 MB, or many unattached instances)" % verdict


# ------------------------------------------------------------------------------------- plugins
def profile_plugins():
    """(active plugins of the profile, lower case; checker(name) -> True if the game would load it now)."""
    cur = set()
    for line in open(os.path.join(paths.profile_dir(), "plugins.txt"), encoding="utf-8").read().splitlines():
        if line.startswith("*"):
            cur.add(line[1:].lower())
    base = {"skyrim.esm", "update.esm", "dawnguard.esm", "hearthfires.esm", "dragonborn.esm"}
    # Creations listed in Skyrim.ccc load automatically when present
    ccc = os.path.join(os.path.dirname(skydata.GAME_DATA), "Skyrim.ccc")
    auto = {line.strip().lower() for line in open(ccc, encoding="utf-8")} if os.path.exists(ccc) else set()
    return cur, lambda p: p.lower() in cur or p.lower() in base or bool(p.lower() in auto and skydata.find(p))


def plugin_diff(s):
    """(plugins in the save that won't load now, active plugins the save has never had)."""
    cur, ok = profile_plugins()
    in_save = {p.lower() for p in (*s.plugins, *s.light_plugins)}
    return ([p for p in (*s.plugins, *s.light_plugins) if not ok(p)], sorted(p for p in cur if p not in in_save))


def plugins(s, lo):
    _cur, is_ok = profile_plugins()
    missing = []
    yield "Full plugins: %d   light (ESL) plugins: %d" % (len(s.plugins), len(s.light_plugins))
    for kind, lst in (("full", s.plugins), ("light", s.light_plugins)):
        for i, p in enumerate(lst):
            ok = is_ok(p)
            flag = "" if ok else "  <-- not active now"
            if flag:
                missing.append(p)
            yield "  %s %3s  %s%s" % (
                "FE" if kind == "light" else "  ",
                ("%03X" % i) if kind == "light" else ("%02X" % i),
                p,
                flag,
            )
    yield ""
    yield (
        "All plugins in this save are still active."
        if not missing
        else "%d plugin(s) in the save are no longer active - their data in the save is orphaned." % len(missing)
    )
