r"""Shared paths and small helpers for Skyward.

Folders differ per PC, so they are read from paths.json in the repository folder (not committed; copy
paths.example.json and fill it in). Anything left out falls back to the default below."""

import csv
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repository folder
HOME = os.path.expanduser("~")
CONFIG_FILE = os.path.join(ROOT, "paths.json")


def _config():
    """paths.json as a dict; {} when there is none. A broken file stops here rather than send saves elsewhere."""
    if not os.path.exists(CONFIG_FILE):
        return {}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except ValueError as e:
        raise SystemExit("paths.json is not valid JSON (%s); fix it or delete it" % e) from e
    if not isinstance(cfg, dict):
        raise SystemExit("paths.json must hold an object like paths.example.json")
    return cfg


_cfg = _config()
MO2 = _cfg.get("mo2") or os.path.join(HOME, "Mod Organizer 2")  # the portable MO2 instance
MODS = os.path.join(MO2, "mods")
PROFILES = os.path.join(MO2, "profiles")
DOWNLOADS = _cfg.get("downloads") or os.path.join(MO2, "downloads")
GAME = _cfg.get("game") or r"C:\Program Files (x86)\Steam\steamapps\common\Skyrim Special Edition"
GAME_DATA = os.path.join(GAME, "Data")
BACKUPS = _cfg.get("backups") or os.path.join(HOME, "Skyward", "save backups")  # best on another drive
REPORTS = _cfg.get("reports") or os.path.join(HOME, "Skyward", "reports")  # snapshots, history, the diary
NOTES = _cfg.get("notes") or REPORTS  # optional Quest Priority.md
SEVENZIP = _cfg.get("sevenzip") or r"C:\Program Files\7-Zip\7z.exe"
DOCS = os.path.join(HOME, "Documents", "My Games", "Skyrim Special Edition")


PROFILE = "Default"  # the MO2 profile in play: its mods, saves and vault; the launcher's settings choose it


def profiles():
    """The MO2 profiles there are (folders with a modlist.txt), sorted by name."""
    try:
        names = os.listdir(PROFILES)
    except OSError:
        return []
    return sorted((n for n in names if os.path.isfile(os.path.join(PROFILES, n, "modlist.txt"))), key=str.lower)


def profile_dir(profile=None):
    return os.path.join(PROFILES, profile or PROFILE)


def saves_dir(profile=None):
    return os.path.join(profile_dir(profile), "saves")


# ---------------------------------------------------------------------------------- processes
def _tasklist(flt):
    """[(image name, pid)] of the processes matching a tasklist filter such as 'imagename eq SkyrimSE.exe'."""
    r = subprocess.run(
        ["tasklist", "/fi", flt, "/fo", "csv", "/nh"],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )  # no console flash when run from pythonw
    return [(row[0], int(row[1])) for row in csv.reader(r.stdout.splitlines()) if len(row) > 1 and row[1].isdigit()]


def pids(exe):
    """Process ids of every running process with this image name (e.g. 'ModOrganizer.exe')."""
    return [pid for name, pid in _tasklist("imagename eq " + exe) if name.lower() == exe.lower()]


def is_running(exe):
    """True if a process with this image name (e.g. 'ModOrganizer.exe') is running."""
    return bool(pids(exe))


def pid_alive(pid, exe=None):
    """True if this process id still runs (and, given exe, is still that program)."""
    return any(exe is None or name.lower() == exe.lower() for name, _ in _tasklist("pid eq %d" % pid))


def kill(pid=None, exe=None, force=False):
    """End one process by id, or every process with an image name. force = /f (no chance to save or clean up)."""
    cmd = ["taskkill"] + (["/pid", str(pid)] if pid is not None else ["/im", exe]) + (["/f"] if force else [])
    subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


# --------------------------------------------------------------------------------------- json
def read_json(path, default=None):
    """The JSON in a file, or default if it is missing or not valid JSON."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj, indent=1):
    """Write JSON so a reader never sees half a file: write a temporary file beside it, then swap it in."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


def enabled_mods(profile=None):
    """Enabled mods of a profile, highest priority first (modlist.txt order)."""
    with open(os.path.join(profile_dir(profile), "modlist.txt"), encoding="utf-8") as f:
        return [line[1:].strip() for line in f if line.startswith("+")]
