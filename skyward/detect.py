r"""Finds the folders Skyward needs on a PC it hasn't seen: Mod Organizer, the game, the profile and the saves.

The first-run setup page shows what this finds, and the player confirms or changes it. Nothing here writes
anything. Every lookup is cheap and bounded; a folder that can't be read is skipped."""

import glob
import os
import re

GAME_EXE = "SkyrimSE.exe"
GAME_NAME = "Skyrim Special Edition"  # MO2's gameName for the game, and Steam's folder name


# ------------------------------------------------------------------------------------- Windows
def reg(root, key, value=""):
    """A registry value as a string, or None. root is 'HKCU' or 'HKLM'."""
    try:
        import winreg

        hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[root]
        with winreg.OpenKey(hive, key) as k:
            return str(winreg.QueryValueEx(k, value)[0])
    except (OSError, ImportError):
        return None


def reg_subkeys(root, key):
    """The names of a registry key's subkeys ([] if it isn't there)."""
    try:
        import winreg

        hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[root]
        with winreg.OpenKey(hive, key) as k:
            return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except (OSError, ImportError):
        return []


def documents():
    """The Documents folder where Windows really keeps it (OneDrive can move it), else ~/Documents."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        folder = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            if path:
                return path
    except (AttributeError, OSError):
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def fixed_drives():
    r"""Local hard drives such as C:\ and D:\ (no network or removable drives: they can be slow or absent)."""
    try:
        import ctypes

        kind = ctypes.windll.kernel32.GetDriveTypeW
    except (AttributeError, OSError):
        return []
    return [d + ":\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if kind(d + ":\\") == 3]


# ---------------------------------------------------------------------------------- Mod Organizer
def read_ini(path):
    """{section: {key: value}} of an INI file, keys lower-cased; MO2's @ByteArray(...) and doubled
    backslashes undone. {} if it can't be read."""
    out = {}
    sec = out.setdefault("", {})
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    sec = out.setdefault(line[1:-1].lower(), {})
                elif "=" in line and not line.startswith(";"):
                    k, v = line.split("=", 1)
                    v = v.strip()
                    if v.startswith("@ByteArray(") and v.endswith(")"):
                        v = v[11:-1]
                    sec[k.strip().lower()] = v.replace("\\\\", "\\")
    except OSError:
        return {}
    return out


def mo2_instance(folder, exe=None, name=""):
    """{path, exe, instance, game, profile} if folder holds a Mod Organizer instance for this game, else None.
    path is where its profiles and mods are; exe is ModOrganizer.exe (None if not found); instance is the
    global instance's name ('' for a portable one)."""
    ini = read_ini(os.path.join(folder, "ModOrganizer.ini"))
    general = ini.get("general", {})
    if general.get("gamename", GAME_NAME) != GAME_NAME:
        return None
    base = ini.get("settings", {}).get("base_directory") or folder
    base = os.path.normpath(base.replace("/", "\\"))
    if not os.path.isdir(os.path.join(base, "profiles")):
        return None
    if exe is None and os.path.isfile(os.path.join(folder, "ModOrganizer.exe")):
        exe = os.path.join(folder, "ModOrganizer.exe")
    game = general.get("gamepath") or None
    return {
        "path": base,
        "exe": exe,
        "instance": name,
        "game": os.path.normpath(game) if game else None,
        "profile": general.get("selected_profile") or None,
    }


def launch_shortcut(ini):
    """The title of the Mod Organizer executable that starts the game: the one running SKSE's loader, else the
    game itself, else "SKSE". ini is read_ini() of ModOrganizer.ini; players name these entries as they like."""
    exes = ini.get("customexecutables", {})
    titles = {k.split("\\")[0]: v for k, v in exes.items() if k.endswith("\\title")}
    binaries = {k.split("\\")[0]: v.replace("/", "\\").lower() for k, v in exes.items() if k.endswith("\\binary")}
    for name in ("skse64_loader.exe", GAME_EXE.lower()):
        for n in sorted(binaries, key=lambda s: int(s) if s.isdigit() else 0):
            if binaries[n].endswith("\\" + name) and titles.get(n):
                return titles[n]
    return "SKSE"


def installed_mo2_exe():
    """ModOrganizer.exe of an installed (not portable) Mod Organizer: where its download handler is
    registered, or the usual install folders."""
    cmd = reg("HKCU", r"Software\Classes\nxm\shell\open\command") or ""
    m = re.match(r'\s*"?([^"]+?nxmhandler\.exe)', cmd, re.I)
    tries = [os.path.join(os.path.dirname(m.group(1)), "ModOrganizer.exe")] if m else []
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(var):
            tries += [
                os.path.join(os.environ[var], n, "ModOrganizer.exe") for n in ("Mod Organizer", "Mod Organizer 2")
            ]
    return next((t for t in tries if os.path.isfile(t)), None)


SKIP = {"windows", "$recycle.bin", "system volume information", "programdata", "recovery", "perflogs", "appdata"}


def _child_dirs(folder):
    try:
        with os.scandir(folder) as it:
            return [e.path for e in it if e.is_dir(follow_symlinks=False) and e.name.lower() not in SKIP]
    except OSError:
        return []


def portable_folders(roots, depth=2):
    """Folders up to `depth` levels below the roots that hold ModOrganizer.exe and ModOrganizer.ini."""
    found, level = [], list(roots)
    for _ in range(depth + 1):
        found += [d for d in level if os.path.isfile(os.path.join(d, "ModOrganizer.exe"))]
        level = [c for d in level for c in _child_dirs(d)]
    return found


def mo2_instances(roots=None):
    """Every Mod Organizer instance for Skyrim SE found: global ones (in %LOCALAPPDATA%) and portable ones
    in the usual places (the home folder, the top of each hard drive, Program Files)."""
    out = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        exe = installed_mo2_exe()
        for folder in sorted(glob.glob(os.path.join(local, "ModOrganizer", "*"))):
            inst = mo2_instance(folder, exe=exe, name=os.path.basename(folder))
            if inst:
                out.append(inst)
    if roots is None:
        home = os.path.expanduser("~")
        roots = [home, os.path.join(home, "Documents"), os.path.join(home, "Desktop")] + fixed_drives()
        roots += [os.environ[v] for v in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(v)]
    seen = {os.path.normcase(i["path"]) for i in out}
    for folder in portable_folders(roots):
        inst = mo2_instance(folder)
        if inst and os.path.normcase(inst["path"]) not in seen:
            seen.add(os.path.normcase(inst["path"]))
            out.append(inst)
    return out


def profiles(mo2):
    """A Mod Organizer folder's profiles (folders with a modlist.txt), sorted by name."""
    folder = os.path.join(mo2, "profiles")
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted((n for n in names if os.path.isfile(os.path.join(folder, n, "modlist.txt"))), key=str.lower)


# ------------------------------------------------------------------------------------------ the game
def is_game(folder):
    return bool(folder) and os.path.isfile(os.path.join(folder, GAME_EXE))


def steam_libraries():
    """Steam's library folders: its own, plus those listed in libraryfolders.vdf."""
    steam = reg("HKCU", r"Software\Valve\Steam", "SteamPath") or reg(
        "HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"
    )
    if not steam:
        return []
    steam = os.path.normpath(steam)
    libs = [steam]
    try:
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
            for m in re.finditer(r'"path"\s+"([^"]+)"', f.read()):
                lib = os.path.normpath(m.group(1).replace("\\\\", "\\"))
                if os.path.normcase(lib) not in map(os.path.normcase, libs):
                    libs.append(lib)
    except OSError:
        pass
    return libs


def gog_folders():
    """Install folders of the GOG games in the registry."""
    key = r"SOFTWARE\WOW6432Node\GOG.com\Games"
    return [p for p in (reg("HKLM", key + "\\" + s, "path") for s in reg_subkeys("HKLM", key)) if p]


def games(hints=()):
    """Skyrim SE folders found: the hints first (such as the one Mod Organizer uses), then Steam, then GOG."""
    tries = list(hints)
    tries += [os.path.join(lib, "steamapps", "common", GAME_NAME) for lib in steam_libraries()]
    tries += gog_folders()
    out = []
    for t in tries:
        if is_game(t) and os.path.normcase(os.path.normpath(t)) not in map(os.path.normcase, out):
            out.append(os.path.normpath(t))
    return out


def is_gog(game):
    """GOG copies keep their settings and saves in a folder of their own name."""
    return bool(glob.glob(os.path.join(game, "goggame-*.info")))


def docs_folder(game, docs=None):
    r"""The game's own folder under Documents\My Games (its INIs, SKSE logs and, without MO2's local saves,
    the saves)."""
    name = GAME_NAME + (" GOG" if game and is_gog(game) else "")
    return os.path.join(docs or documents(), "My Games", name)


def local_folder(game, local=None):
    r"""The game's own folder under %LOCALAPPDATA% (its plugins.txt, when Mod Organizer doesn't keep one)."""
    name = GAME_NAME + (" GOG" if game and is_gog(game) else "")
    return os.path.join(local or os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local"), name)


def local_saves(profile_folder):
    """True if the profile keeps its own saves (MO2's 'use profile-specific game saves')."""
    general = read_ini(os.path.join(profile_folder, "settings.ini")).get("general", {})
    return general.get("localsaves", "false").lower() == "true"


def saves_folder(mo2, profile, game):
    if mo2 and profile and local_saves(os.path.join(mo2, "profiles", profile)):
        return os.path.join(mo2, "profiles", profile, "saves")
    return os.path.join(docs_folder(game), "Saves")


# ----------------------------------------------------------------------------------------- together
def suggest(current=None, roots=None):
    """What the setup page starts from: the folders already set (current) where they still work, else the
    best found. {"mo2", "mo2_exe", "mo2_instance", "game", "profile", "saves", "use_mo2", "found": {"mo2": [...],
    "game": [...]}}. use_mo2 is False when none was found or the game was set up without it ("mo2": "")."""
    current = current or {}
    found_mo2 = mo2_instances(roots)
    pick = next(
        (i for i in found_mo2 if os.path.normcase(i["path"]) == os.path.normcase(current.get("mo2") or "")), None
    )
    if pick is None and current.get("mo2") and os.path.isdir(os.path.join(current["mo2"], "profiles")):
        pick = mo2_instance(current["mo2"]) or {
            "path": current["mo2"],
            "exe": current.get("mo2_exe"),
            "instance": current.get("mo2_instance", ""),
            "game": None,
            "profile": None,
        }
        found_mo2.insert(0, pick)
    pick = pick or (found_mo2[0] if found_mo2 else None)
    hints = [current.get("game")] + [i["game"] for i in found_mo2 if i["game"]]
    if pick and pick["game"]:
        hints.insert(0, pick["game"])
    found_game = games([h for h in hints if h])
    mo2 = pick["path"] if pick else None
    names = profiles(mo2) if mo2 else []
    profile = next((p for p in (current.get("profile"), pick and pick["profile"]) if p in names), None)
    profile = profile or (names[0] if names else None)
    game = found_game[0] if found_game else None
    use_mo2 = bool(mo2) and current.get("mo2") != ""  # "" = set up without it before
    return {
        "mo2": mo2,
        "mo2_exe": pick["exe"] if pick else None,
        "mo2_instance": pick["instance"] if pick else "",
        "game": game,
        "profile": profile,
        "profiles": names,
        "saves": saves_folder(mo2 if use_mo2 else None, profile, game),
        "use_mo2": use_mo2,
        "found": {"mo2": [i["path"] for i in found_mo2], "game": found_game},
        "instances": found_mo2,
    }
