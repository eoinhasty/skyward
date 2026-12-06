"""Start On Save (po3_StartOnSave) loads your newest save as the game starts, unless its skip key (Shift) is held
as the game starts. For a launch that should stop at the main menu, the skip key becomes F24 (a key no keyboard
has) and the launcher holds F24 down until the plugin has read its INI: it reads it once, early in start-up, and
writes it straight back, so the old line goes back as soon as it has. Skipping this way leaves the menu as it is;
pointing the plugin at no save instead makes it build the save list first, which leaves a stray save panel open.

The old line waits in a small file beside the reports until then, so a launcher that closes or crashes in
between puts it back the next time it starts or launches.
Usage: python -m skyward.launch.start_on_save [--restore]   (shows which INI the profile uses)"""

import ctypes
import os
import re
import sys

from .. import paths

REL = os.path.join("SKSE", "Plugins", "po3_StartOnSave.ini")
SKIP_KEY = 0x87  # VK_F24
CHANGED = {"iSkipAutoLoadHotkey": str(SKIP_KEY)}
SECTION = re.compile(r"^\[Settings\][^\r\n]*", re.M)


def pending_file():
    return os.path.join(paths.REPORTS, "start_on_save.json")


def ini_path(profile=None):
    """The INI the game reads for this profile: MO2's overwrite folder wins, then the enabled mods by priority.
    None when Start On Save isn't installed there (the game then starts at the main menu anyway)."""
    try:
        mods = paths.enabled_mods(profile)
    except OSError:
        return None
    for d in [os.path.join(paths.MO2, "overwrite")] + [os.path.join(paths.MODS, m) for m in mods]:
        p = os.path.join(d, REL)
        if os.path.isfile(p):
            return p
    return None


def _line(key):
    return re.compile(r"^[ \t]*%s[ \t]*=[^\r\n]*" % re.escape(key), re.M | re.I)


def read(path):
    """{key: its whole line} for the settings a main-menu launch changes."""
    text = open(path, encoding="utf-8-sig").read()
    return {key: m.group(0) for key in CHANGED if (m := _line(key).search(text))}


def write(path, lines):
    """Replace these keys' lines ({key: whole line}), keeping everything else (comments, BOM, line ends)."""
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    for key, line in lines.items():
        pat = _line(key)
        if pat.search(text):
            text = pat.sub(lambda m, line=line: line, text, count=1)
        else:  # not there yet: under [Settings]
            text = SECTION.sub(lambda m, line=line: m.group(0) + nl + line, text, count=1)
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def stop_at_menu(profile=None):
    """Make F24 the skip key for the next start. -> the INI changed, or None without Start On Save."""
    restore()  # anything an earlier launch left first
    path = ini_path(profile)
    if not path:
        return None
    paths.write_json(pending_file(), {"ini": path, "lines": read(path)})
    write(path, {key: "%s = %s" % (key, value) for key, value in CHANGED.items()})
    return path


def hold_skip_key(down):
    """Press (or release) F24. The plugin asks Windows whether the key is down, so the game needn't have focus."""
    ctypes.windll.user32.keybd_event(SKIP_KEY, 0, 0 if down else 2, 0)  # 2: KEYEVENTF_KEYUP


def restore():
    """Put back what a main-menu launch changed. -> the INI put back, or None if nothing was waiting."""
    pending = paths.read_json(pending_file())
    if not isinstance(pending, dict) or not pending.get("ini"):
        return None
    if os.path.isfile(pending["ini"]):
        write(pending["ini"], pending.get("lines") or {})
    os.remove(pending_file())
    return pending["ini"]


def main():
    if "--restore" in sys.argv:
        print("put back:", restore() or "nothing was waiting")
    path = ini_path()
    print("%s: %s" % (paths.PROFILE, path or "Start On Save isn't installed"))
    if path:
        print(read(path))


if __name__ == "__main__":
    main()
