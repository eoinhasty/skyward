r"""Preflight: one look at everything worth knowing before you start playing. Read-only apart from the save backup (and --fix).

Run:  python -m skyward.launch.preflight [--fix] [--updates] [--profile Default]
Checks (the profile's newest save):
  running     is the game / MO2 already running
  masters     every active plugin's masters are active (masters_check)
  plugins     plugin slots used (full plugins max 254), and the newest save vs the profile now: plugins the save
              uses that won't load (its data would be orphaned) and plugins added since it was made
  skse        every SKSE DLL in the last launch loaded (a game update or a bad install leaves one out)
  crashes     Crash Logger logs from the last 7 days, with the exception line (WARN if one is < 24 h old)
  save        save bloat of the newest save (script data, unattached instances) and its growth since earlier
              saves - history in the reports folder (health_history.json)
  mods        mods whose quests / interiors have never started in this playthrough (save_report.py mods)
  overwrite   game content (plugins, meshes, textures, scripts) in MO2's overwrite folder - a tool's output
              that belongs in its own mod; settings, caches and logs there are normal
  backup      copies new saves to the backup folder (save_backup.py) - always, even without --fix
  co-saves    orphaned .skse co-saves (--fix deletes them, same as clean_cosaves.py --go)
  disk        free space on the saves and game drives
--updates  also run update_check.py (asks Nexus; about 20 s)
Exit code 1 if anything is marked FAIL."""

import collections
import datetime
import glob
import json
import logging
import os
import re
import shutil
import subprocess
import sys

from .. import paths
from ..saves import clean_cosaves, ess, save_backup, save_mods, skydata
from ..saves import save_report as sr
from . import masters_check, mod_update

logger = logging.getLogger(__name__)

HISTORY = os.path.join(sr.OUT_DIR, "health_history.json")
SKSE_DIR = os.path.join(paths.DOCS, "SKSE")
results = []  # (status, check, message, [details])


def plural(n, one, many):
    return "%d %s" % (n, one if n == 1 else many)


def report(status, check, message, details=()):
    results.append((status, check, message, list(details)))


# ---------------------------------------------------------------------------------------- checks
def check_running():
    game = "RUNNING" if paths.is_running("SkyrimSE.exe") else "not running"
    if paths.PLAIN:
        report("INFO", "running", "game " + game)
    else:
        report(
            "INFO", "running", "game %s, MO2 %s" % (game, "open" if paths.is_running("ModOrganizer.exe") else "closed")
        )


def check_masters():
    lines, n_active = masters_check.problems(paths.PROFILE)
    if lines:
        report(
            "FAIL",
            "masters",
            "%s in %d active plugins - the game would crash at start"
            % (plural(len(lines), "problem", "problems"), n_active),
            lines,
        )
    else:
        report("OK", "masters", "all masters present (%d active plugins)" % n_active)


def check_plugins(s):
    full, light = len(s.plugins), len(s.light_plugins)
    status = "FAIL" if full > 254 else "WARN" if full >= 240 else "OK"
    report(status, "plugins", "%d full plugins (max 254), %d light, in the newest save" % (full, light))
    missing, added = sr.plugin_diff(s)
    if missing:
        report(
            "WARN",
            "plugins",
            "%s in %s won't load now - their data in the save gets dropped"
            % (plural(len(missing), "plugin", "plugins"), short(s.path)),
            missing,
        )
    if added:
        report(
            "INFO",
            "plugins",
            "%s active now that %s never had (added since)" % (plural(len(added), "plugin", "plugins"), short(s.path)),
            added,
        )
    if not missing and not added:
        report("OK", "plugins", "profile matches the plugins of %s" % short(s.path))


def check_skse():
    log = os.path.join(SKSE_DIR, "skse64.log")
    if not paths.skse():
        report("INFO", "skse", "SKSE isn't installed in the game folder: mods that need it won't run")
        return
    if not os.path.exists(log):
        report("INFO", "skse", "no skse64.log yet")
        return
    text = open(log, encoding="utf-8", errors="replace").read()
    when = datetime.datetime.fromtimestamp(os.path.getmtime(log)).strftime("%b %d %H:%M")
    checked = [
        d for d in re.findall(r"^checking plugin (.+\.dll)\s*$", text, re.M | re.I) if d.lower() != "msdia140.dll"
    ]  # debug-symbol helper, not an SKSE plugin
    loaded = len(set(re.findall(r'^loading plugin "(.+)"', text, re.M)))
    bad = [
        line.strip()
        for line in text.splitlines()
        if re.search(r"couldn't load|incompatible|disabled, |failed to load|unable to load", line, re.I)
    ]
    if bad or loaded < len(checked):
        report(
            "WARN",
            "skse",
            "launch of %s: %d of %d SKSE DLLs loaded" % (when, loaded, len(checked)),
            bad or ["compare 'checking plugin' and 'loading plugin' lines in " + log],
        )
    else:
        report("OK", "skse", "launch of %s: all %d SKSE DLLs loaded" % (when, loaded))


def check_crashes():
    cutoff = datetime.datetime.now() - datetime.timedelta(days=7)
    logs = []
    for path in glob.glob(os.path.join(SKSE_DIR, "crash-*.log")):
        m = re.search(r"crash-(\d{4}-\d\d-\d\d-\d\d-\d\d-\d\d)", path)
        if m:
            t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d-%H-%M-%S")
            if t >= cutoff:
                logs.append((t, path))
    if not logs:
        report("OK", "crashes", "no crash logs in the last 7 days")
        return
    details = []
    for t, path in sorted(logs, reverse=True):
        head = open(path, encoding="utf-8", errors="replace").read(6000)
        exc = re.search(r'^Unhandled exception "([^"]+)" at \S+ (\S+)', head, re.M)
        details.append("%s  %s" % (t.strftime("%b %d %H:%M"), " ".join(exc.groups()) if exc else "?"))
    try:  # plain-words first look at the newest one (crash_report.py)
        from ..saves import crash_report

        details.insert(0, "newest: " + crash_report.analyze(max(logs)[1])["summary"])
    except Exception:
        logger.warning("crash log summary failed", exc_info=True)
    details.append("full logs: " + SKSE_DIR)
    newest = max(t for t, _ in logs)
    recent = datetime.datetime.now() - newest < datetime.timedelta(days=1)
    days = (datetime.datetime.now() - newest).days
    report(
        "WARN" if recent else "INFO",
        "crashes",
        "%s this week, the last %s"
        % (
            plural(len(logs), "crash", "crashes"),
            "today" if recent else "yesterday" if days == 1 else "%d days ago" % days,
        ),
        details,
    )


def short(path):
    return re.sub(r"_[0-9A-F]{8}_.*", "", os.path.basename(path))


def check_save(s, char):
    hist = paths.read_json(HISTORY, {})
    folder = os.path.dirname(s.path)
    for name in sorted(os.listdir(folder)):  # backfill saves of this character still in the folder (~1 s each)
        if name.endswith(".ess") and name not in hist and f"_{char}_" in name:
            try:
                x = s if os.path.basename(s.path) == name else ess.Save(os.path.join(folder, name))
                h = sr.health_numbers(x)
                h.pop("_insts")
                h["playtime"] = ess.playtime_seconds(x.header["game_time"])
                hist[name] = h
            except (OSError, ValueError, IndexError):
                continue
    paths.write_json(HISTORY, hist)
    cur = hist.get(os.path.basename(s.path))
    if not cur:
        report("INFO", "save", "could not read the newest save")
        return
    mine = sorted((v["playtime"], k) for k, v in hist.items() if f"_{char}_" in k and v.get("playtime") is not None)
    older = [hist[k] for pt, k in mine if pt < cur["playtime"]]
    msg = "%s: script data %.1f MB, %d unattached instances, %d change forms, %.1f MB file" % (
        short(s.path),
        cur["papyrus"] / 1e6,
        cur["unattached"],
        cur["changeforms"],
        cur["size"] / 1e6,
    )
    details, status = [], "OK"
    if cur["papyrus"] > 15e6 or cur["unattached"] >= 300:
        status = "WARN"
        details.append("above the warning line (script data > 15 MB or 300+ unattached) - see save_report.py health")
    if older:
        first = older[0]
        hours = (cur["playtime"] - first["playtime"]) / 3600
        growth = (cur["papyrus"] - first["papyrus"]) / 1e6
        details.append(
            "script data %+.1f MB over the last %.1f h played (%d earlier saves on record)"
            % (growth, hours, len(older))
        )
        prev = older[-1]
        jump = cur["papyrus"] - prev["papyrus"]
        if jump > 1.5e6 and jump > 0.2 * prev["papyrus"]:
            status = "WARN"
            details.append("jumped %+.1f MB since the save before - a mod may be piling up script data" % (jump / 1e6))
    report(status, "save", msg, details)


def check_mods(s, lo):
    nothing = save_mods.never_started(save_mods.content_data(s, lo, sr))
    if nothing:
        report(
            "INFO",
            "mods",
            "%s not started yet" % plural(len(nothing), "mod", "mods"),
            sorted({r[1] for r in nothing}, key=str.lower),
        )
    else:
        report("OK", "mods", "every content mod has started something")


CONTENT = (".esp", ".esm", ".esl", ".bsa", ".nif", ".dds", ".pex", ".hkx", ".tri")


def check_overwrite():
    """Settings, logs and caches in overwrite are normal; game content there means a tool's output
    (xEdit, Nemesis, DynDOLOD, a generator) was never moved into its own mod."""
    if paths.PLAIN:
        return  # no overwrite folder without MO2
    root = paths.OVERWRITE
    files = []
    for d, _dirs, names in os.walk(root):
        files += [os.path.relpath(os.path.join(d, n), root) for n in names]
    content = [f for f in files if f.lower().endswith(CONTENT)]
    if content:
        by_dir = collections.Counter(os.path.dirname(f) or "(top)" for f in content)
        report(
            "WARN",
            "overwrite",
            "%s in MO2's overwrite folder - a tool's output that "
            "belongs in its own mod" % plural(len(content), "game-content file", "game-content files"),
            ["%5d  %s" % (n, d) for d, n in by_dir.most_common(10)],
        )
    else:
        kinds = collections.Counter(
            f.split(os.sep)[0] if f.split(os.sep)[0] != "SKSE" else "SKSE settings" for f in files
        )
        report(
            "OK",
            "overwrite",
            "no game content in overwrite (%d settings / cache / log files: %s)"
            % (len(files), ", ".join("%s %d" % kv for kv in kinds.most_common(4))),
        )


def check_cosaves(fix):
    todo = clean_cosaves.orphans(paths.saves_dir())
    if not todo:
        report("OK", "co-saves", "no orphaned .skse co-saves")
    elif fix:
        for p in todo:
            os.remove(p)
        report("OK", "co-saves", "deleted %s" % plural(len(todo), "orphaned .skse co-save", "orphaned .skse co-saves"))
    else:
        report(
            "INFO",
            "co-saves",
            "%s - harmless, and cleared on the next check with --fix"
            % plural(len(todo), "orphaned .skse co-save", "orphaned .skse co-saves"),
        )


def has_saves():
    """True if the save folder holds at least one save (a new game has none until its first save)."""
    try:
        return any(n.lower().endswith(".ess") for n in os.listdir(paths.saves_dir()))
    except OSError:
        return False


def check_disk():
    for label, path in (("saves", paths.saves_dir()), ("game", paths.GAME)):
        while not os.path.isdir(path) and os.path.dirname(path) != path:
            path = os.path.dirname(path)  # a save folder the game hasn't made yet: the drive it will be on
        free = shutil.disk_usage(path).free / 1e9
        report(
            "WARN" if free < 10 else "OK",
            "disk",
            "%.0f GB free on %s (%s)" % (free, os.path.splitdrive(path)[0], label),
        )


def check_updates():
    report(*update_row())


def update_row():
    """-> one check row (status, "updates", message, details); see update_result."""
    return update_result()[0]


def update_result():
    """Only real update signals: the installed file was moved to old versions / archived, or a newer file
    has the installed file's name or the mod's own name. update_check's other 'similar name' matches are
    mostly variants (other sizes, patches).
    -> (check row, [mods the Update button can update]); the launcher runs it in the background."""
    r = subprocess.run(
        [sys.executable, "-E", "-s", "-m", "skyward.launch.update_check", paths.PROFILE, "--json"],
        cwd=paths.ROOT,  # -m finds the package from here
        stdin=subprocess.DEVNULL,  # not the app's pipe: Python's start-up blocks on it while the server reads it
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        mods = json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        mods = None
    if not isinstance(mods, list):
        return ("INFO", "updates", "could not ask Nexus for updates (offline?)", []), []
    return update_summary(mods)


def update_summary(mods):
    """update_check's --json list -> (check row, [every mod in the row: those with a fileid get an Update button])."""
    found, updatable = [], []
    for m in mods:
        reasons = []
        for note in m.get("notes", []):
            gone = re.match(r"installed file now (\w+)", note)
            newer = re.match(r"newer: '([^']+)' v(\S+)", note)
            if gone:
                reasons.append(gone.group(0)[len("installed file now ") :])
            elif newer and newer.group(1).lower() == m["name"].lower():
                reasons.append("new file v%s" % newer.group(2))
        up = m.get("update")
        if up:  # the one file the Update button installs, not every file in between
            reasons = [r for r in reasons if not r.startswith("new file")] + ["new file v%s" % up["version"]]
        if not reasons:
            continue
        nexus = m.get("nexus") or (up and up["version"]) or "?"
        found.append("%-44s %s -> %s  (%s)" % (m["name"][:44], m["version"], nexus, ", ".join(reasons)))
        new = up["version"] if up else nexus
        updatable.append(
            {
                "name": m["name"],
                "version": m["version"],
                "new_version": new,
                "fileid": up["fileid"] if up else None,  # None: no file to install here (Mod Organizer's job)
                "flags": mod_update.flags(m["version"], new),
            }
        )
    total = "%d mods checked, %d flagged" % (len(mods), sum(1 for m in mods if m.get("modid", 0) > 0 and m["notes"]))
    row = (
        "INFO" if found else "OK",
        "updates",
        "%s on Nexus (%s)" % (plural(len(found), "mod has a newer version", "mods have a newer version"), total),
        found,
    )
    return row, updatable


def check_backup(copy=True):
    if not save_backup.ENABLED:
        return report("OK", "backup", "save backups are off (Settings)")
    copied, pruned = save_backup.backup() if copy else ([], [])
    n, size, newest = save_backup.summary()
    report(
        "OK" if n else "WARN",
        "backup",
        "%s copied to %s (%d kept, %.0f MB%s)"
        % (
            plural(len(copied), "new save", "new saves"),
            save_backup.dest_dir(),
            n,
            size / 1048576,
            ", %d old pruned" % len(pruned) if pruned else "",
        ),
    )


# ------------------------------------------------------------------------------------------ main
def show(row):
    status, check, message, details = row
    print("  %-4s  %-9s %s" % (status, check, message))
    for d in details:
        print("                     " + d)


def run(fix=False, updates=False, *, save_context=None, dry=False):
    """Run every check, printing each result as it comes. -> {"FAIL": n, "WARN": n, "INFO": n}.
    dry (a test run): look only; nothing is copied to the vault or deleted from the save folder."""
    fix = fix and not dry
    del results[:]
    if save_context is None:
        s = ess.Save(sr.pick_save(None)) if has_saves() else None
        lo = skydata.LoadOrder(s) if s else None
    else:
        s, lo = save_context
    now = datetime.datetime.now().strftime("%a %b %d %H:%M")
    if s is None:  # before the first save: only the checks of the setup itself
        print("PREFLIGHT - %s, no saves yet" % now)
        print()
        steps = [check_running, check_masters, check_skse, check_crashes, check_overwrite, check_disk]
    else:
        m = re.search(r"_([0-9A-F]{8})_", os.path.basename(s.path))
        char = m.group(1) if m else "unknown"  # a save renamed by hand (or by a test tool) has no character id
        print("PREFLIGHT - %s, newest save %s (%s played)" % (now, short(s.path), sr.playtime(s.header["game_time"])))
        print()
        steps = [
            check_running,
            check_masters,
            lambda: check_plugins(s),
            check_skse,
            check_crashes,
            lambda: check_save(s, char),
            lambda: check_backup(copy=not dry),
            lambda: check_mods(s, lo),
            check_overwrite,
            lambda: check_cosaves(fix),
            check_disk,
        ]
    if updates:
        steps.append(check_updates)
    for step in steps:
        before = len(results)
        try:
            step()
        except Exception as e:  # one broken check must not hide the others
            report("FAIL", getattr(step, "__name__", "check"), "check crashed: %r" % e)
        for row in results[before:]:
            show(row)
        sys.stdout.flush()
    counts = {k: sum(1 for r in results if r[0] == k) for k in ("FAIL", "WARN", "INFO")}
    print()
    verdict = "NOT READY" if counts["FAIL"] else "READY TO PLAY"
    print("  %s  %d fail, %d warning, %d note(s)" % (verdict, counts["FAIL"], counts["WARN"], counts["INFO"]))
    return counts


def main():
    args = sys.argv[1:]
    if "--profile" in args:
        paths.PROFILE = args[args.index("--profile") + 1]
    counts = run(fix="--fix" in args, updates="--updates" in args)
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
