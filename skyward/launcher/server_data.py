"""What the launcher shows, built from the save tools: character, progress, journal, chronicle (with your
screenshots), backups, atlas, quest priorities. server.py serves these; the launcher log lives here too."""

import datetime
import io
import logging
import os
import shutil
import struct
import sys
import traceback
import zlib

from .. import paths
from ..saves import ess, save_backup, save_plan
from ..saves import save_changes as sc
from ..saves import save_report as sr

# caches, this PC's own: in %LOCALAPPDATA%\Skyward, apart from the player's records in the reports folder
# a test run (--dry-launch, the self-test, pytest) keeps its own log, as it keeps its own settings
LOG = os.path.join(paths.LOCAL, "launcher.dry.log" if "--dry-launch" in sys.argv else "launcher.log")
THUMBS = os.path.join(paths.LOCAL, "thumbs")  # screenshots scaled for the Chronicle


def move_caches():
    """The log and the thumbnails kept in the reports folder before 0.5.2 move to LOG and THUMBS, once."""
    for old, new in ((os.path.join(sr.OUT_DIR, "launcher.log"), LOG), (os.path.join(sr.OUT_DIR, "thumbs"), THUMBS)):
        if os.path.exists(old) and not os.path.exists(new):
            os.makedirs(os.path.dirname(new), exist_ok=True)
            shutil.move(old, new)


GROUPS = {
    "Warrior": ["One-Handed", "Two-Handed", "Archery", "Block", "Smithing", "Heavy Armor"],
    "Thief": ["Light Armor", "Pickpocket", "Lockpicking", "Sneak", "Alchemy", "Speech"],
    "Mage": ["Alteration", "Conjuration", "Destruction", "Enchanting", "Illusion", "Restoration"],
}


STAT_KEYS = [
    "Locations Discovered",
    "Dungeons Cleared",
    "Quests Completed",
    "Misc Objectives Completed",
    "Dragon Souls Collected",
    "Words Of Power Learned",
    "Books Read",
    "Chests Looted",
    "People Killed",
    "Animals Killed",
    "Potions Mixed",
    "Weapons Made",
    "Armor Made",
    "Items Enchanted",
    "Gold Found",
    "Most Gold Carried",
    "Days Passed",
]


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.datetime.now().strftime("%H:%M:%S"), msg))
    except OSError:
        pass


class LogHandler(logging.Handler):
    """Warnings from the save tools (logging) go to launcher.log too."""

    def emit(self, record):
        log(self.format(record))


# ------------------------------------------------------------------------------------ data builders
def as_local(saved):
    """A save's time (UTC, ISO) -> this PC's local time. One with no real time (year 1601) stays in UTC: Windows
    can't place it in a zone."""
    t = datetime.datetime.fromisoformat(saved).replace(tzinfo=datetime.UTC)
    try:
        return t.astimezone()
    except (OSError, OverflowError):
        return t


def local_time(snap):
    return as_local(snap["saved"]).isoformat(timespec="minutes")


def short(name):
    return sc.short(name)


def build_character(s, cur):
    h = s.header
    return {
        "name": h["name"],
        "level": h["level"],
        "race": h["race"].replace("Race", ""),
        "sex": "female" if h["sex"] else "male",
        "location": h["location"],
        "playtime": cur["playtime"],
        "xp": h["xp"],
        "xp_needed": h["xp_needed"],
        "save": short(cur["save"]),
        "saved": local_time(cur),
        "gold": cur["gold"],
        "days": cur["stats"].get("Days Passed"),
        "attributes": attributes(s),
    }


def attributes(s):
    """Health / Magicka / Stamina: base plus permanent bonuses (abilities, worn enchantments)."""
    from ..saves import save_build_details as bd

    base, mods = bd.actor_values(sr.player_actor_data(s))
    if base is None:
        return None
    out = {}
    for av, name in ((bd.AV_MAGICKA, "magicka"), (bd.AV_HEALTH, "health"), (bd.AV_STAMINA, "stamina")):
        perm, _temp, _dmg = mods.get(av, (0.0, 0.0, 0.0))
        out[name] = round(base[av] + perm)
    return out


def session_base(cur, snaps):
    sess = sc.sessions([x for x in snaps if x["playtime"] <= cur["playtime"]])
    if len(sess) >= 2:
        return sess[-2][-1], sess
    return (sess[0][0] if sess else cur), sess


def skill_tree(tree, perks, before):
    """One skill's perk tree for the page: each star with the ranks you have, and whether one came this session."""
    if not tree:
        return None
    stars = []
    for st in tree["stars"]:
        names = {r["name"] for r in st["ranks"]}
        have = max([perks.get(n, 0) for n in names] + [0])
        had = max([before.get(n, 0) for n in names] + [0])
        stars.append(
            {
                "x": round(st["x"], 3),
                "y": round(st["y"], 3),
                "name": st["ranks"][0]["name"],
                "levels": [r["level"] or 0 for r in st["ranks"]],
                "have": have,
                "new": have > had,
                "entry": st.get("entry", False),
            }
        )
    return {"stars": stars, "links": tree["links"]}


def build_progress(cur, snaps, trees=None):
    base, sess = session_base(cur, snaps)
    trees = trees or {}
    perks_now, perks_before = cur["perks"] or {}, base["perks"] or {}
    first = snaps[0] if snaps else cur
    skills = cur["skills"] or {}
    groups = [
        {
            "name": g,
            "skills": [
                {
                    "name": k,
                    "value": skills.get(k, 0),
                    "session": skills.get(k, 0) - (base["skills"] or {}).get(k, skills.get(k, 0)),
                    "since_start": skills.get(k, 0) - (first["skills"] or {}).get(k, skills.get(k, 0)),
                    "tree": skill_tree(trees.get(k), perks_now, perks_before),
                }
                for k in names
            ],
        }
        for g, names in GROUPS.items()
    ]
    perks = cur["perks"] or {}
    new_perks = sorted(k for k in perks if k not in (base["perks"] or {}))
    timeline = [
        {
            "playtime": x["playtime"],
            "level": x["level"],
            "skills": sum((x["skills"] or {}).values()),
            "saved": local_time(x),
            "save": short(x["save"]),
        }
        for x in snaps
        if x["playtime"] <= cur["playtime"]
    ]
    coll = cur["collection"]
    sets = [
        {
            "title": t,
            "have": len(names),
            "total": total,
            "names": names,
            "new": [n for n in names if n not in base["collection"]["sets"].get(t, [0, []])[1]],
        }
        for t, (total, names) in coll["sets"].items()
    ]
    counters = [
        {"label": k, "value": v, "total": total, "session": v - base["collection"]["counters"].get(k, [v])[0]}
        for k, (v, total) in coll["counters"].items()
    ]
    stats = [
        {"label": k, "value": cur["stats"][k], "session": cur["stats"][k] - base["stats"].get(k, 0)}
        for k in STAT_KEYS
        if k in cur["stats"]
    ]
    return {
        "groups": groups,
        "perks": sorted(perks.items()),
        "new_perks": new_perks,
        "timeline": timeline,
        "sets": sets,
        "counters": counters,
        "unique": coll["unique"],
        "stats": stats,
        "session": {
            "from": short(base["save"]),
            "played": cur["playtime"] - base["playtime"],
            "level_from": base["level"],
            "gold_from": base["gold"],
            "count": len(sess),
        },
    }


def parse_diff(lines):
    """diff_lines output -> {"summary": [[key, value]], "sections": [{"title", "rows": [[depth, text]]}]}."""
    summary, sections = [], []
    for line in lines:
        if not line.strip():
            continue
        if line.startswith(" "):
            if sections:
                depth = (len(line) - len(line.lstrip(" "))) // 2
                sections[-1]["rows"].append([depth, line.strip()])
        elif line.split(" ")[0].isupper() and len(line.split(" ")[0]) > 2:  # QUESTS, COLLECTION, ITEMS GAINED (n)
            sections.append({"title": line.strip(), "rows": []})
        else:
            key, _, val = line.partition(" ")
            summary.append([key, val.strip()])
    return {"summary": summary, "sections": sections}


SHOT_DIRS = [os.path.join(paths.GAME, "Screenshots"), paths.GAME]  # Community Shaders' folder, then the game's own
shot_index = {}  # file name -> full path (only these may be served)


def screenshots():
    """[(local naive datetime, file name)] of your in-game screenshots, oldest first."""
    import re

    out = []
    for d in SHOT_DIRS:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            low = n.lower()
            if not (low.endswith(".png") or low.endswith(".jpg") or low.endswith(".bmp")):
                continue
            m = re.match(r"CS_(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)", n)
            if m:
                t = datetime.datetime(*map(int, m.groups()))
            elif low.startswith("screenshot"):
                t = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(d, n)))
            else:
                continue
            shot_index[n] = os.path.join(d, n)
            out.append((t, n))
    return sorted(out)


def session_shots(sess, shots):
    """Screenshots per session. A session's window opens when its first save's playtime says you started
    (first save time minus the playtime since the previous session's last save) and closes 30 min after its
    last save or when the next session starts. Test runs on the Test profile fall outside these windows."""

    def local(snap):
        return as_local(snap["saved"]).replace(tzinfo=None)

    out = []
    for n, ss in enumerate(sess):
        first, last = local(ss[0]), local(ss[-1])
        lead = ss[0]["playtime"] - sess[n - 1][-1]["playtime"] if n else 1800
        lo = first - datetime.timedelta(seconds=max(0, min(lead, 6 * 3600)) + 300)
        hi = last + datetime.timedelta(minutes=30)
        if n + 1 < len(sess):
            hi = min(
                hi,
                local(sess[n + 1][0])
                - datetime.timedelta(seconds=max(0, sess[n + 1][0]["playtime"] - ss[-1]["playtime"])),
            )
        if n:
            lo = max(lo, local(sess[n - 1][-1]))
        out.append([name for t, name in shots if lo <= t <= hi])
    return out


def build_chronicle(snaps):
    sess = sc.sessions(snaps)
    try:
        per_session = session_shots(sess, screenshots())
    except Exception:
        log("screenshots: " + traceback.format_exc())
        per_session = [[] for _ in sess]
    out = []
    for n in range(len(sess) - 1, -1, -1):
        start, last = sess[n][0], sess[n][-1]
        entry = {
            "n": n + 1,
            "started": local_time(start),
            "ended": local_time(last),
            "save": short(last["save"]),
            "location": last["location"],
            "saves": len(sess[n]),
            "level": last["level"],
            "first": n == 0,
            "shots": per_session[n][-60:],
            "ended_utc": last["saved"],
        }
        if n:
            base = sess[n - 1][-1]
            lines = list(sc.diff_lines(base, last))
            cut = [i for i, line in enumerate(lines) if line.startswith("ITEMS GONE")]
            entry.update(parse_diff(lines[: cut[0]] if cut else lines))
            entry["played"] = last["playtime"] - base["playtime"]
            entry["level_from"] = base["level"]
        else:
            entry["played"] = last["playtime"]
        out.append(entry)
    return out


def build_journal(s, lo, cur, snaps, loc=None):
    q = sr.quest_data(s, lo)
    loc = loc if loc is not None else save_plan.Locator(s, lo)
    quests = []
    for (cat, label, src, _cur), objs in zip(q["active"], q["targets"], strict=True):
        objectives = []
        for line, fids in objs:
            where = {}
            for fid in fids:
                hit = loc.location(fid)
                if hit:
                    hold, place = loc.hold(hit)
                    hold = hold or "Beyond the holds"
                    if place and place not in where.setdefault(hold, []):
                        where[hold].append(place)
            objectives.append({"text": line, "where": [{"hold": h, "places": p} for h, p in where.items()]})
        quests.append({"name": label, "category": cat, "mod": src.strip(" []"), "objectives": objectives})
    stale = [
        {"name": key.split("  [")[0].split(" #")[0], "sessions": idle, "played": secs, "or_longer": oldest}
        for key, _objs, idle, secs, oldest in save_plan.stale_quests(cur, snaps)
    ]
    return {
        "quests": quests,
        "stale": stale,
        "stale_min": save_plan.SESSIONS_STALE,
        "sessions": len(sc.sessions(snaps)),
    }


_plugin_lists = {}  # (path, size, mtime) -> plugins of a vault save, so each backup is read once


def missing_plugins(path, loads):
    """Plugins a save uses that won't load now (loads(name) -> bool), or None if the save can't be read."""
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime)
    if key not in _plugin_lists:
        try:
            full, light = ess.read_plugins(path)
            _plugin_lists[key] = full + light
        except (OSError, ValueError, IndexError, struct.error, zlib.error):
            _plugin_lists[key] = None
    used = _plugin_lists[key]
    return None if used is None else [p for p in used if not loads(p)]


def build_backups():
    d = save_backup.dest_dir()
    try:
        _, loads = sr.profile_plugins()
    except OSError:  # no profile to compare with: mark nothing
        loads = None
    rows = []
    for name in os.listdir(d) if os.path.isdir(d) else []:  # no vault yet: nothing backed up
        if name.lower().endswith(".ess"):
            p = os.path.join(d, name)
            rows.append(
                {
                    "name": short(name),
                    "file": name,
                    "size": os.path.getsize(p),
                    "time": datetime.datetime.fromtimestamp(os.path.getmtime(p)).isoformat(timespec="minutes"),
                    "missing": missing_plugins(p, loads) if loads else None,
                }
            )
    rows.sort(key=lambda r: r["time"], reverse=True)
    n, size, _ = save_backup.summary()
    return {"folder": d, "count": n, "size": size, "saves": rows, "keep_days": save_backup.KEEP_DAYS}


PRIORITY_FILE = os.path.join(paths.NOTES, "Quest Priority.md")
_priority = {"mtime": None, "data": None}


def priorities(limit=6):
    """Top picks from Quest Priority.md (kept up to date after each save check): the first items not yet
    ticked off, in the file's order, skipping "Hold for now". Re-read whenever the file changes."""
    import re

    try:
        mtime = os.path.getmtime(PRIORITY_FILE)
    except OSError:
        return None
    if _priority["mtime"] == mtime:
        return _priority["data"]
    lines = open(PRIORITY_FILE, encoding="utf-8").read().splitlines()
    updated = next(
        (re.sub(r"\(.*", "", line).strip().rstrip(".") for line in lines if line.startswith("Updated")), None
    )
    tier, items = None, []
    for line in lines:
        if line.startswith("## "):
            tier = line[3:].strip()
            continue
        if tier is None or tier.lower().startswith("hold") or line.startswith((" ", "\t")):
            continue
        m = re.match(r"(?:\d+\.|-)\s+(.*)", line)
        if not m:
            continue
        body = m.group(1)
        if body.startswith("\u2705"):  # ticked off
            continue
        head, _, rest = body.partition(":")
        names = re.findall(r"\*\*(.+?)\*\*", head)
        if not names:
            continue
        note = re.sub(r"\*\*|\u2705|\u26a0\ufe0f?", "", rest).strip()
        note = re.split(r"(?<=[.!?])\s", note)[0] if note else ""
        if len(note) > 120:
            note = note[:117].rsplit(" ", 1)[0] + "..."
        where = re.search(r"\(([^)]*)\)", head)
        items.append(
            {
                "name": " + ".join(names),
                "where": where.group(1) if where else None,
                "note": note,
                "choice": "\u26a0" in body,
                "tier": tier.split(":")[0],
            }
        )
    data = {"updated": updated, "items": items[:limit], "more": max(0, len(items) - limit)}
    _priority.update(mtime=mtime, data=data)
    return data


def shot_image(name, width):
    """JPEG bytes of a screenshot scaled to `width` (cached), or None if it is not one of yours."""
    path = shot_index.get(name)
    if not path or not os.path.exists(path):
        return None
    width = max(120, min(1920, int(width)))
    os.makedirs(THUMBS, exist_ok=True)
    cached = os.path.join(THUMBS, "%s_%d.jpg" % (os.path.splitext(name)[0], width))
    if os.path.exists(cached) and os.path.getmtime(cached) >= os.path.getmtime(path):
        return open(cached, "rb").read()
    from PIL import Image

    im = Image.open(path).convert("RGB")
    im.thumbnail((width, width * 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    open(cached, "wb").write(buf.getvalue())
    return buf.getvalue()


def thumb_png(s):
    from PIL import Image

    h = s.header
    mode = "RGBA" if len(s.shot) == h["shot_w"] * h["shot_h"] * 4 else "RGB"
    im = Image.frombytes(mode, (h["shot_w"], h["shot_h"]), s.shot).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
