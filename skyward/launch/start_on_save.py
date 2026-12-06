"""Start On Save (po3_StartOnSave) loads your newest save as the game starts. For a launch that should stop at
the main menu instead, its INI is pointed at a character no save belongs to: the plugin then loads nothing. It
reads the INI once, early in start-up (and writes it back), so the old lines go back as soon as it has.

The old lines wait in a small file beside the reports until then, so a launcher that closes or crashes in
between puts them back the next time it starts or launches.
Usage: python -m skyward.launch.start_on_save [--restore]   (shows which INI the profile uses)"""

import os
import re
import sys

from .. import paths

REL = os.path.join("SKSE", "Plugins", "po3_StartOnSave.ini")
NOBODY = "Skyward main menu"  # a character name no save has
CHANGED = {"sCharacterName": NOBODY, "bStartNewGame": "false"}  # (a new game: only when there are no saves at all)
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
    """Point the profile's INI at nobody for the next start. -> the INI changed, or None without Start On Save."""
    restore()  # anything an earlier launch left first
    path = ini_path(profile)
    if not path:
        return None
    paths.write_json(pending_file(), {"ini": path, "lines": read(path)})
    write(path, {key: "%s = %s" % (key, value) for key, value in CHANGED.items()})
    return path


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
