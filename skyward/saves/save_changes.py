r"""'changes' section of save_report.py: what changed between two saves of the same character.

Each save read here leaves a small JSON snapshot in the reports folder, snapshots\<character id>\,
so a comparison still works after the game has rotated the quicksave or an autosave away. Snapshots of
saves still in the folder are made on first use (about 5 s each, once).

Baseline (--since):
  default   the last save of your previous play session. A session ends where the real time between two
            saves exceeds the playtime between them by more than SESSION_BREAK (you were away from the game).
  6 / quick / auto / auto2 / a path    that save (same choices as --save)
  3h / 2d   the newest snapshot saved at least that much real time before the compared save
  start     the oldest snapshot of this character
Spoiler-free like the rest of the report: only things the save already shows you are named."""

import collections
import datetime
import os
import re
import sys

from .. import paths
from . import ess, save_collection, skydata
from . import save_build_details as bd

SESSION_BREAK = 3600  # seconds away from the game that end a session
SNAP_VERSION = 1


# ------------------------------------------------------------------------------------ snapshot
def char_id(path):
    m = re.search(r"_([0-9A-F]{8})_", os.path.basename(path))
    return m.group(1) if m else "unknown"


def saved_at(header):
    """Real time of the save (UTC) as a datetime."""
    return datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=header["filetime"] // 10)


def take_snapshot(sr, s, lo):
    """Everything 'changes' compares, as plain JSON data."""
    h = s.header
    data = sr.player_actor_data(s)
    end, rows = sr.skill_rows(s, data)
    perks = sr.selected_perks(s, lo, data, end)
    forms, editor_ids, _, counts, _, alchemy = bd.inventory_state(s, lo, data)
    items, gold = collections.Counter(), None
    for fid, n in (counts or {}).items():
        if n <= 0:
            continue
        if fid == 0xF:
            gold = n
            continue
        if alchemy is not None and fid in alchemy:
            label = bd.alchemy_label(forms, *alchemy[fid])
        else:
            label = forms.get(fid, (None, None))[1] or editor_ids.get(fid)
        if label:  # unnamed runtime ids differ between saves, so they can't be compared
            items[label] += n
    q = sr.quest_data(s, lo)

    def keyed(rows_):
        out, seen = {}, collections.Counter()
        for row in rows_:
            key = "%s%s" % (row[1], row[2])
            seen[key] += 1
            out[key if seen[key] == 1 else "%s #%d" % (key, seen[key])] = list(row[3]) if len(row) > 3 else row[0]
        return out

    c = save_collection.collection_data(s, lo, data)
    stats = sr.misc_stats(s)
    return {
        "version": SNAP_VERSION,
        "save": os.path.basename(s.path),
        "char": char_id(s.path),
        "name": h["name"],
        "saved": saved_at(h).isoformat(),
        "playtime": ess.playtime_seconds(h["game_time"]),
        "level": h["level"],
        "location": h["location"],
        "skills": {name: int(row[0]) for name, row in zip(sr.SKILLS, rows, strict=True)} if rows else None,
        "perks": perks,
        "gold": gold,
        "items": dict(items) if counts is not None else None,
        "quests": {
            "active": keyed(q["active"]),
            "completed": sorted(keyed(q["completed"])),
            "ended": sorted(keyed(q["ended"])),
            "failed": sorted(keyed(q["failed"])),
        },
        "collection": {
            "sets": {t: [total, [n for n, _ in found]] for t, found, total in c["sets"]},
            "counters": {label: [v, total] for label, v, total, _ in c["counters"]},
            "unique": sorted({n for n, _ in c["unique"]}),
        },
        "stats": {k: v for k, v in stats.items() if v},
    }


def snap_dir(sr, char):
    d = os.path.join(sr.OUT_DIR, "snapshots", char)
    os.makedirs(d, exist_ok=True)
    return d


def snap_path(sr, save_path):
    return os.path.join(snap_dir(sr, char_id(save_path)), os.path.splitext(os.path.basename(save_path))[0] + ".json")


def load_snapshot(path):
    snap = paths.read_json(path)
    return snap if isinstance(snap, dict) and snap.get("version") == SNAP_VERSION else None


def save_snapshot(path, snap):
    paths.write_json(path, snap)


def snapshot_for(sr, save_path, s=None, lo=None, share=None):
    """Snapshot of a save, from disk if already taken (save names carry a timestamp, so they don't change)."""
    path = snap_path(sr, save_path)
    snap = load_snapshot(path)
    if snap is None:
        if s is None:
            s = ess.Save(save_path)
            lo = skydata.LoadOrder(s, share=share)
        snap = take_snapshot(sr, s, lo)
        save_snapshot(path, snap)
    return snap


def all_snapshots(sr, char, lo):
    """Snapshot every save of this character still in the folder, then return all stored snapshots."""
    todo = [
        os.path.join(paths.saves_dir(), f)
        for f in os.listdir(paths.saves_dir())
        if f.endswith(".ess") and char_id(f) == char and load_snapshot(snap_path(sr, f)) is None
    ]
    for i, path in enumerate(sorted(todo), 1):
        print("  (snapshotting %d/%d: %s)" % (i, len(todo), os.path.basename(path)[:40]), file=sys.stderr)
        try:
            snapshot_for(sr, path, share=lo)
        except FileNotFoundError:  # rotated away by the game meanwhile
            pass
    d = snap_dir(sr, char)
    snaps = [load_snapshot(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".json")]
    return sorted((x for x in snaps if x and x.get("playtime") is not None), key=lambda x: x["playtime"])


# ------------------------------------------------------------------------------------ baseline
def away(a, b):
    """Seconds of real time between snapshots a and b that were not spent playing."""
    real = (datetime.datetime.fromisoformat(b["saved"]) - datetime.datetime.fromisoformat(a["saved"])).total_seconds()
    return real - (b["playtime"] - a["playtime"])


def pick_baseline(sr, cur, snaps, since):
    earlier = [x for x in snaps if x["playtime"] < cur["playtime"] and x["save"] != cur["save"]]
    if since and since != "start":
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([hd])", since)
        if m:
            secs = float(m.group(1)) * (3600 if m.group(2) == "h" else 86400)
            limit = datetime.datetime.fromisoformat(cur["saved"]) - datetime.timedelta(seconds=secs)
            older = [x for x in earlier if datetime.datetime.fromisoformat(x["saved"]) <= limit]
            return (older[-1] if older else None), "saved at least %s earlier" % since
        path = sr.pick_save(since)
        return snapshot_for(sr, path), "chosen with --since %s" % since
    if not earlier:
        return None, ""
    if since == "start":
        return earlier[0], "oldest snapshot of this character"
    chain = earlier + [cur]
    for i in range(len(chain) - 1, 0, -1):
        if away(chain[i - 1], chain[i]) > SESSION_BREAK:
            return chain[i - 1], "last save of your previous play session"
    return earlier[0], "oldest snapshot (no session break found)"


# ---------------------------------------------------------------------------------------- diff
def hms(secs):
    secs = int(secs)
    return "%dh %02dm" % (secs // 3600, secs // 60 % 60)


def when(snap):
    return datetime.datetime.fromisoformat(snap["saved"]).strftime("%b %d %H:%M")


def short(name):
    return re.sub(r"_[0-9A-F]{8}_.*", "", name)


def signed(n):
    return "%+d" % n


def changes(s, lo, sr, since=None):
    cur = snapshot_for(sr, s.path, s, lo)
    snaps = all_snapshots(sr, cur["char"], lo)
    base, why = pick_baseline(sr, cur, snaps, since)
    if base is None:
        yield "No earlier save of %s to compare with yet. Snapshots are kept from now on, so the next" % cur["name"]
        yield "run after more play will show changes (or pick one with --since)."
        return
    if base["char"] != cur["char"]:
        yield "The --since save belongs to another character (%s); nothing to compare." % base["name"]
        return
    if base["playtime"] >= cur["playtime"]:
        yield "The --since save (%s, played %s) is not earlier than %s (played %s); pick an older one." % (
            short(base["save"]),
            hms(base["playtime"]),
            short(cur["save"]),
            hms(cur["playtime"]),
        )
        return
    yield "%s (%s, played %s)  ->  %s (%s, played %s)" % (
        short(base["save"]),
        when(base),
        hms(base["playtime"]),
        short(cur["save"]),
        when(cur),
        hms(cur["playtime"]),
    )
    yield "baseline: %s  (pick another with --since 6 | quick | 3h | 2d | start)" % why
    yield ""
    yield from diff_lines(base, cur)
    from . import save_plan  # the play diary is rebuilt from the same snapshots, so it is never stale

    save_plan.write_diary(sr, snaps)


def sessions(snaps):
    """Snapshots (sorted by playtime) split into play sessions: [[snap, ...], ...], oldest first."""
    out = []
    for snap in snaps:
        if out and away(out[-1][-1], snap) <= SESSION_BREAK:
            out[-1].append(snap)
        else:
            out.append([snap])
    return out


def diff_lines(base, cur, items=True):
    """Everything that changed from snapshot base to snapshot cur, as report lines."""
    days = [x["stats"].get("Days Passed") for x in (base, cur)]
    yield "Played    +%s%s" % (
        hms(cur["playtime"] - base["playtime"]),
        "   (game days +%d)" % (days[1] - days[0]) if None not in days else "",
    )
    if cur["level"] != base["level"]:
        yield "Level     %d -> %d" % (base["level"], cur["level"])
    if cur["gold"] != base["gold"]:
        g0, g1 = base["gold"] or 0, cur["gold"] or 0
        yield "Gold      %d -> %d (%s)" % (g0, g1, signed(g1 - g0))
    if base["skills"] and cur["skills"]:
        up = [
            "%s %d -> %d" % (k, base["skills"].get(k, 0), v)
            for k, v in cur["skills"].items()
            if v != base["skills"].get(k, 0)
        ]
        if up:
            yield "Skills    " + ", ".join(up)
    if base["perks"] is not None and cur["perks"] is not None:
        new = [
            "%s%s" % (k, " (rank %d)" % v if v > 1 else "")
            for k, v in sorted(cur["perks"].items())
            if k not in base["perks"]
        ]
        ranked = [
            "%s rank %d -> %d" % (k, base["perks"][k], v)
            for k, v in sorted(cur["perks"].items())
            if k in base["perks"] and v != base["perks"][k]
        ]
        parts = (["new: " + ", ".join(new)] if new else []) + ([", ".join(ranked)] if ranked else [])
        if parts:
            yield "Perks     " + "; ".join(parts)
    yield ""
    yield from quest_changes(base["quests"], cur["quests"])
    yield from collection_changes(base["collection"], cur["collection"])
    shown = {k.lower() for k in cur["collection"]["counters"]} | {"skill books read"}
    yield from stat_changes(base["stats"], cur["stats"], shown)
    if items:
        yield from item_changes(base["items"], cur["items"])


def quest_changes(a, b):
    done = [k for k in b["completed"] if k not in a["completed"]]
    failed = [k for k in b["failed"] if k not in a["failed"]]
    ended = [k for k in b["ended"] if k not in a["ended"]]
    started = [k for k in b["active"] if k not in a["active"]]
    moved = [(k, b["active"][k]) for k in b["active"] if k in a["active"] and a["active"][k] != b["active"][k]]
    if not (done or failed or ended or started or moved):
        return
    yield "QUESTS"
    for title, keys in (
        ("completed", done),
        ("started", started),
        ("failed", failed),
        ("ended without a 'completed' mark", ended),
    ):
        if keys:
            yield "  %s (%d):" % (title, len(keys))
            for k in sorted(keys):
                extra = b["active"].get(k) if title == "started" else None
                yield "    %s%s" % (k, ("  -> " + "; ".join(extra)) if extra else "")
    if moved:
        yield "  new objective (%d):" % len(moved)
        for k, objectives in sorted(moved):
            yield "    %s  -> %s" % (k, "; ".join(objectives) or "(none shown)")
    yield ""


def collection_changes(a, b):
    lines = []
    for title, (total, names) in b["sets"].items():
        old = a["sets"].get(title, [total, []])[1]
        gained = [n for n in names if n not in old]
        if gained or len(names) != len(old):
            lines.append(
                "  %-30s %2d -> %2d / %d%s"
                % (title, len(old), len(names), total, ("   + " + ", ".join(gained)) if gained else "")
            )
    for label, (v, total) in b["counters"].items():
        old = a["counters"].get(label, [0, total])[0]
        if v != old:
            lines.append("  %-30s %2d -> %2d%s" % (label, old, v, " / %d" % total if total else ""))
    new_unique = [n for n in b["unique"] if n not in a["unique"]]
    gone_unique = [n for n in a["unique"] if n not in b["unique"]]
    if new_unique:
        lines.append("  unique gear gained: " + ", ".join(new_unique))
    if gone_unique:
        lines.append("  unique gear no longer owned: " + ", ".join(gone_unique))
    if lines:
        yield "COLLECTION"
        yield from lines
        yield ""


def stat_changes(a, b, shown=()):
    """Changed game stats, minus noise and the ones COLLECTION already showed."""
    rows = [
        (k, a.get(k, 0), v)
        for k, v in sorted(b.items())
        if v != a.get(k, 0)
        and not k.startswith(("Favorite", "Num"))
        and k != "Days Passed"
        and k.lower() not in shown
        and k.lower().replace(" unlocked", " learned") not in shown
    ]
    if rows:
        yield "STATS"
        for k, old, new in rows:
            yield "  %-34s %6d -> %-6d (%s)" % (k, old, new, signed(new - old))
        yield ""


def item_changes(a, b):
    if a is None or b is None:
        yield "ITEMS: inventory layout not recognized in one of the saves."
        return
    delta = collections.Counter()
    for k in set(a) | set(b):
        # player-made potions differ by every effect point; one line each for potions and poisons
        label = re.sub(r"^(Crafted (?:potion|poison)): .*", r"\1s (all kinds)", k)
        delta[label] += b.get(k, 0) - a.get(k, 0)
    gained = sorted((k, d) for k, d in delta.items() if d > 0)
    lost = sorted((k, d) for k, d in delta.items() if d < 0)
    for title, rows in (("ITEMS GAINED", gained), ("ITEMS GONE (used, sold, stored or dropped)", lost)):
        if rows:
            yield "%s (%d)" % (title, len(rows))
            for k, d in sorted(rows, key=lambda r: r[0].casefold()):
                yield "  %+5d  %s" % (d, k)
            yield ""
