"""Read a Crash Logger SSE log and say, in plain words, what was probably involved.

Offline and heuristic. Crash Logger already resolves the stack: each slot that points into a module is written
as "Module.dll+offset", and the objects found in registers and on the stack are listed with the plugin they
come from. This ranks what it finds:
  1. the module the crash happened in (SkyrimSE.exe itself says little: the game's code was running)
  2. mod DLLs (SKSE plugins) close to the top of the stack: the nearer the top, the likelier involved
  3. plugins (.esp/.esm/.esl) of the objects Crash Logger lists as possibly relevant
  4. mesh / texture paths mentioned anywhere near the top
and maps each DLL and plugin to the MO2 mod that provides it. It also reports where the player was and
which menus were open. It is a first look, not a verdict: for a deeper second opinion paste the log into
Phostwood's analyser (runs in your browser): https://phostwood.github.io/crash-analyzer/skyrim.html

Run:  python -I crash_report.py [log]     (default: the newest crash-*.log)
"""

import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tools folder

import paths  # noqa: E402

SKSE_DIR = os.path.join(paths.DOCS, "SKSE")
ANALYZER = "https://phostwood.github.io/crash-analyzer/skyrim.html"
# Modules that are always on the stack or belong to Windows / drivers / overlays: not mod suspects.
SYSTEM = {
    "skyrimse.exe",
    "ntdll.dll",
    "kernel32.dll",
    "kernelbase.dll",
    "user32.dll",
    "ucrtbase.dll",
    "msvcp140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "d3d11.dll",
    "dxgi.dll",
    "win32u.dll",
    "gdi32.dll",
    "combase.dll",
    "crashlogger.dll",
    "tbb.dll",
    "tbbmalloc.dll",
    "bink2w64.dll",
    "xinput1_3.dll",
    "steam_api64.dll",
    "x3daudio1_7.dll",
    "xaudio2_7.dll",
    "ole32.dll",
    "rpcrt4.dll",
    "advapi32.dll",
    "msvcrt.dll",
}
OVERLAYS = {
    "gameoverlayrenderer64.dll": "Steam overlay",
    "discordhook64.dll": "Discord overlay",
    "nvspcap64.dll": "NVIDIA overlay",
    "rtsshooks64.dll": "RivaTuner overlay",
}
DRIVERS = ("nvwgf2umx", "nvldumdx", "amdxx64", "atidxx64", "igd10iumd64", "nvgpucomp64")
TOP_SLOTS = 80  # stack slots counted as "near the top"
BASE_GAME = re.compile(r"^(skyrim|update|dawnguard|hearthfires|dragonborn)\.esm$|^cc\w+\.es[lm]$", re.I)


def file_owner(rel):
    """MO2 mod that provides the winning loose copy of a data file, or None (from a game archive)."""
    try:
        import skydata

        hit = skydata.find(rel.replace("\\", "/"))
    except Exception:
        return None
    mods = os.path.join(paths.MO2, "mods") + os.sep
    if hit and hit.lower().startswith(mods.lower()):
        return hit[len(mods) :].split(os.sep)[0]
    return None


def newest(since=None):
    """Newest crash log path (optionally only one written after the timestamp `since`), or None."""
    logs = sorted(glob.glob(os.path.join(SKSE_DIR, "crash-*.log")), key=os.path.getmtime)
    if not logs:
        return None
    if since is not None and os.path.getmtime(logs[-1]) < since:
        return None
    return logs[-1]


_OWNERS = None


def owners():
    """{lower-case file name: MO2 mod name} for SKSE plugin DLLs and plugins of the enabled mods."""
    global _OWNERS
    if _OWNERS is None:
        _OWNERS = {}
        try:
            mods = paths.enabled_mods("Default")
        except Exception:
            mods = []
        for mod in reversed(list(mods)):  # later (higher priority) mods win
            root = os.path.join(paths.MO2, "mods", mod)
            for pattern in (
                "*.esp",
                "*.esm",
                "*.esl",
                os.path.join("SKSE", "Plugins", "*.dll"),
                os.path.join("skse", "plugins", "*.dll"),
            ):
                for f in glob.glob(os.path.join(root, pattern)):
                    _OWNERS[os.path.basename(f).lower()] = mod
    return _OWNERS


def section(text, name):
    m = re.search(r"^%s:\s*\n(.*?)(?=^\S[^\n]*:\s*$|\Z)" % re.escape(name), text, re.M | re.S)
    return m.group(1) if m else ""


def analyze(path):
    text = open(path, encoding="utf-8", errors="replace").read()
    out = {"path": path, "file": os.path.basename(path)}
    m = re.search(r"^CRASH TIME:\s*(.+)$", text, re.M)
    out["time"] = m.group(1).strip() if m else None
    m = re.search(r'^Unhandled exception "([^"]+)" at \S+ (\S+)', text, re.M)
    out["exception"] = m.group(1) if m else None
    site = m.group(2) if m else ""
    out["crash_in"] = site.split("+")[0] if site else None
    own = owners()

    suspects, seen = [], set()

    def add(kind, name, why):
        key = name.lower()
        if key in seen:
            return
        seen.add(key)
        suspects.append({"kind": kind, "name": name, "mod": own.get(key), "why": why})

    crash_mod = (out["crash_in"] or "").lower()
    if crash_mod and crash_mod not in SYSTEM:
        label = OVERLAYS.get(crash_mod) or ("graphics driver" if crash_mod.startswith(DRIVERS) else None)
        add(
            "overlay" if label else "dll",
            out["crash_in"],
            "the crash happened inside it" + (" (%s)" % label if label else ""),
        )

    stack = section(text, "STACK").splitlines()[:TOP_SLOTS]
    for i, line in enumerate(stack):
        for mod in re.findall(r"([\w .-]+\.(?:dll|DLL))\+[0-9A-F]+", line):
            mod = mod.strip()
            low = mod.lower()
            if low in SYSTEM:
                continue
            if low in OVERLAYS:
                add("overlay", mod, "%s code on the stack (slot %d)" % (OVERLAYS[low], i))
            elif low.startswith(DRIVERS):
                add("overlay", mod, "graphics driver code on the stack (slot %d)" % i)
            else:
                src = re.search(r"\|\s+\S*?([\w]+\.(?:cpp|h|hpp)):\d+\s+(\S+)", line)
                add(
                    "dll",
                    mod,
                    "its code is on the stack (slot %d%s)" % (i, ", in " + src.group(2).split("(")[0] if src else ""),
                )

    objects = section(text, "POSSIBLE RELEVANT OBJECTS")
    out["objects"] = []
    for line in objects.splitlines():
        m = re.search(r'\((\w+)\*\)\s*(?:"([^"]*)")?.*?\("([^"]+\.es[mpl])"\)', line, re.I)
        if not m:
            continue
        kind, name, plugin = m.groups()
        out["objects"].append({"type": kind, "name": name, "plugin": plugin})
        if kind in ("PlayerCharacter", "TESWorldSpace", "BGSLocation", "TESObjectCELL", "TESRegion"):
            continue  # context (who, where), not causes
        what = re.sub(r"^(BGS|TES|BS|Ni)", "", kind).lower()
        add(
            "game" if BASE_GAME.match(plugin) else "plugin",
            plugin,
            "%s%s comes from it" % (what, ' "%s"' % name if name else ""),
        )
    for f in re.findall(r'"?([\w\\/ .-]+\.(?:nif|dds|hkx))"?', "\n".join(stack) + objects, re.I)[:5]:
        f = f.strip()
        if f.lower() in seen:
            continue
        add(
            "file",
            f,
            "the game was using this %s" % {"nif": "mesh", "dds": "texture", "hkx": "animation"}[f[-3:].lower()],
        )
        suspects[-1]["mod"] = file_owner(f)

    state = section(text, "GAME STATE")
    m = re.search(r"Open menus:\s*(.+)", state)
    out["menus"] = [x.strip() for x in m.group(1).split(",")] if m else []
    m = re.search(r'Player:\s*(exterior|interior) cell "([^"]*)"\s*(?:\[[0-9A-Fa-f]+\])?\s*(?:in ([^,\n]+))?', state)
    out["where"] = None
    if m:
        out["where"] = {"kind": m.group(1), "cell": m.group(2) or None, "world": m.group(3)}
    loc = next((o["name"] for o in out["objects"] if o["type"] == "BGSLocation" and o["name"]), None)
    if loc and out["where"]:
        out["where"]["location"] = loc
    order = {"dll": 0, "plugin": 1, "file": 2, "overlay": 3, "game": 4}
    suspects.sort(key=lambda x: order[x["kind"]])  # stable: keeps stack order inside each kind
    out["suspects"] = suspects[:7]
    out["summary"] = summary(out)
    out["analyzer"] = ANALYZER
    return out


def summary(a):
    """One plain sentence."""
    mods = [s for s in a["suspects"] if s["kind"] in ("dll", "plugin")]
    files = [s for s in a["suspects"] if s["kind"] == "file"]
    where = a.get("where") or {}
    place = where.get("location") or where.get("cell")
    bits = []
    if mods:
        top = mods[0]
        bits.append(
            "Most likely involved: %s%s." % (top["mod"] or top["name"], " (%s)" % top["name"] if top["mod"] else "")
        )
    elif files:
        named = [os.path.basename(f["name"]) + (" (from %s)" % f["mod"] if f["mod"] else "") for f in files[:2]]
        bits.append("No mod's code was involved; the game was drawing %s." % " and ".join(named))
    elif (a["crash_in"] or "").lower() == "skyrimse.exe":
        bits.append("The crash was in the game's own code with no mod named nearby; often a mesh, a save or memory.")
    if any(s["kind"] == "overlay" for s in a["suspects"]):
        bits.append("An overlay or driver was also on the stack.")
    if place:
        bits.append("You were near %s." % place)
    if a.get("menus"):
        loading = [m for m in a["menus"] if m.lower() in ("loading menu", "fader menu", "mist menu")]
        if loading:
            bits.append("It happened during a loading screen or fade.")
    return " ".join(bits) or "Nothing stands out; try the online analyser."


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else newest()
    if not path:
        print("no crash logs in", SKSE_DIR)
        return
    a = analyze(path)
    print("%s  %s in %s" % (a["time"], a["exception"], a["crash_in"]))
    print(a["summary"])
    for s in a["suspects"]:
        print("  - %-8s %-40s %s%s" % (s["kind"], s["name"], s["why"], "  [mod: %s]" % s["mod"] if s["mod"] else ""))
    print("menus:", ", ".join(a["menus"]), "| where:", a["where"])


if __name__ == "__main__":
    main()
