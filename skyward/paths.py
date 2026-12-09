r"""Shared paths and small helpers for Skyward.

Folders differ per PC, so they are read from paths.json in Skyward's data folder (%APPDATA%\Skyward, with the
launcher's settings and caches). The launcher's first-run setup writes it; paths.example.json shows the keys. Mod Organizer and the game, if left
out, are looked for (detect.py); the rest fall back to the defaults below."""

import csv
import json
import os
import shutil
import subprocess

from . import detect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repository folder
HOME = os.path.expanduser("~")
DATA = os.path.join(os.environ.get("APPDATA") or os.path.join(HOME, "AppData", "Roaming"), "Skyward")


def data_file(name, old=None):
    """A file in Skyward's own data folder (%APPDATA%\\Skyward): the folders, settings and caches, kept apart
    from the code. One still at its old place beside the code (before 0.4.0) is moved here first."""
    path = os.path.join(DATA, name)
    if old and os.path.isfile(old) and not os.path.exists(path):
        os.makedirs(DATA, exist_ok=True)
        shutil.move(old, path)
    return path


CONFIG_FILE = data_file("paths.json", os.path.join(ROOT, "paths.json"))

# Big, rebuildable and this PC's own: the Edge window's profile and the art and sound built from the game
LOCAL = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(HOME, "AppData", "Local"), "Skyward")
ASSETS = os.path.join(LOCAL, "assets")  # build_assets.py writes here; the server serves it as /assets/...
BUILT = ("game", "bg", "emblem.png", "fog.png")  # what's built, by its first part under /assets/


def asset(rel):
    """The built file for a path under /assets/ (e.g. 'bg/bg0.jpg'), or None if it isn't one of the built ones.
    Parts that could climb out of the folder (.., drive letters, backslashes) are dropped."""
    parts = [p for p in rel.split("/") if p and p not in (".", "..") and not os.path.dirname(p) and ":" not in p]
    return os.path.join(ASSETS, *parts) if parts and parts[0] in BUILT else None


def move_old_assets():
    """Built art still beside the code (before 0.4.0) moves to ASSETS, once; anything already there wins."""
    old = os.path.join(ROOT, "skyward", "launcher", "assets")
    for name in BUILT:
        src, dst = os.path.join(old, name), os.path.join(ASSETS, name)
        if os.path.exists(src) and not os.path.exists(dst):
            os.makedirs(ASSETS, exist_ok=True)
            shutil.move(src, dst)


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
# looked for only when something is missing; "mo2": "" means set up without Mod Organizer
_found = {} if _cfg.get("game") and "mo2" in _cfg else detect.suggest(_cfg)
MO2 = _cfg.get("mo2", _found.get("mo2")) or ""  # where the MO2 instance keeps its profiles and mods
PLAIN = not MO2  # no Mod Organizer: mods go straight into the game's Data folder, the game keeps the plugin list
MO2_EXE = _cfg.get("mo2_exe") or _found.get("mo2_exe") or os.path.join(MO2, "ModOrganizer.exe")
MO2_INSTANCE = _cfg.get("mo2_instance") or _found.get("mo2_instance") or ""  # a global instance's name; "" = portable
MODS = os.path.join(MO2, "mods") if MO2 else ""
PROFILES = os.path.join(MO2, "profiles") if MO2 else ""
OVERWRITE = os.path.join(MO2, "overwrite") if MO2 else ""  # where MO2 puts files the game and tools write
DOWNLOADS = _cfg.get("downloads") or (os.path.join(MO2, "downloads") if MO2 else "")
GAME = _cfg.get("game") or _found.get("game") or ""
GAME_DATA = os.path.join(GAME, "Data")
BACKUPS = _cfg.get("backups") or os.path.join(HOME, "Skyward", "save backups")  # best on another drive
REPORTS = _cfg.get("reports") or os.path.join(HOME, "Skyward", "reports")  # snapshots, history, the diary
NOTES = _cfg.get("notes") or REPORTS  # optional Quest Priority.md
SEVENZIP = _cfg.get("sevenzip") or r"C:\Program Files\7-Zip\7z.exe"
DOCS = _cfg.get("docs") or detect.docs_folder(GAME)  # Documents\My Games\<game>: INIs, SKSE logs, saves
GAME_LOCAL = detect.local_folder(GAME)  # %LOCALAPPDATA%\<game>: the game's own plugins.txt (without MO2)


_names = detect.profiles(MO2)
PROFILE = "Default" if "Default" in _names or not _names else _names[0]  # the profile in play; Settings choose it
SETUP_KEYS = ("mo2", "mo2_exe", "mo2_instance", "game", "backups")  # what the first-run setup writes


def configured():
    """True once the setup has run and its folders are still there."""
    return os.path.isfile(CONFIG_FILE) and detect.is_game(GAME) and (PLAIN or os.path.isdir(PROFILES))


def save_config(values):
    """Merge the setup's folders into paths.json (keeping any other keys there). The caller restarts: every
    module reads its folders at import."""
    cfg = _config()
    cfg.update({k: v for k, v in values.items() if k in SETUP_KEYS})
    write_json(CONFIG_FILE, cfg, indent=2)


def profiles():
    """The MO2 profiles there are (folders with a modlist.txt), sorted by name; none without MO2."""
    if PLAIN:
        return []
    try:
        names = os.listdir(PROFILES)
    except OSError:
        return []
    return sorted((n for n in names if os.path.isfile(os.path.join(PROFILES, n, "modlist.txt"))), key=str.lower)


def profile_dir(profile=None):
    """The folder with the plugins.txt in play: the MO2 profile's, or without MO2 the game's own."""
    return GAME_LOCAL if PLAIN else os.path.join(PROFILES, profile or PROFILE)


def active_plugins(profile=None):
    """The plugins ticked in plugins.txt, in load order. None when there's no plugins.txt: the game makes one
    only once there's a mod to list, so a game without mods loads just its own masters and Creations."""
    try:
        with open(os.path.join(profile_dir(profile), "plugins.txt"), encoding="utf-8", errors="replace") as f:
            return [line[1:].strip() for line in f if line.startswith("*")]
    except FileNotFoundError:
        return []


def creations():
    """The Creations listed in the game's Skyrim.ccc (they load by themselves when installed); none without it."""
    try:
        with open(os.path.join(GAME, "Skyrim.ccc"), encoding="utf-8", errors="replace") as f:
            return [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        return []


def skse():
    """True if SKSE is installed in the game folder."""
    return os.path.isfile(os.path.join(GAME, "skse64_loader.exe"))


def game_command():
    """Without MO2: SKSE's loader if it's there, else the game itself."""
    return [os.path.join(GAME, "skse64_loader.exe" if skse() else detect.GAME_EXE)]


def mo2_command(*args):
    """Mod Organizer's command line on the profile in play (and its global instance, if it is one)."""
    return [MO2_EXE] + (["-i", MO2_INSTANCE] if MO2_INSTANCE else []) + ["-p", PROFILE] + list(args)


def mo2_ini():
    """ModOrganizer.ini: in the portable folder, or in a global instance's folder under %LOCALAPPDATA%."""
    if MO2_INSTANCE:
        return os.path.join(os.environ.get("LOCALAPPDATA", ""), "ModOrganizer", MO2_INSTANCE, "ModOrganizer.ini")
    return os.path.join(MO2, "ModOrganizer.ini")


def saves_dir(profile=None):
    """The profile's own saves folder if MO2 keeps one for it, else the game's usual one under Documents."""
    if not PLAIN and detect.local_saves(profile_dir(profile)):
        return os.path.join(profile_dir(profile), "saves")
    return os.path.join(DOCS, "Saves")


# ---------------------------------------------------------------------------------- processes
def _tasklist(flt):
    """[(image name, pid)] of the processes matching a tasklist filter such as 'imagename eq SkyrimSE.exe'."""
    r = subprocess.run(
        ["tasklist", "/fi", flt, "/fo", "csv", "/nh"],
        stdin=subprocess.DEVNULL,  # never the app's pipe, which the launcher is reading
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
    subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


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
    """Enabled mods of a profile, highest priority first (modlist.txt order); none without MO2."""
    if PLAIN:
        return []
    with open(os.path.join(profile_dir(profile), "modlist.txt"), encoding="utf-8") as f:
        return [line[1:].strip() for line in f if line.startswith("+")]


def data_dirs(profile=None):
    """Where the game finds loose files, highest priority first: MO2's overwrite folder and the profile's enabled
    mods, then the game's own Data folder (the only one without MO2)."""
    mods = [OVERWRITE] + [os.path.join(MODS, m) for m in enabled_mods(profile)] if MO2 else []
    return mods + [GAME_DATA]
