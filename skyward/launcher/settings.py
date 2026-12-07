"""Launcher settings. The page reads and writes them through /api/settings; the server uses the ones that change
what it does (checks, backups, launch gate). Unknown keys and out-of-range values are dropped."""

import os
import sys

from .. import paths
from ..saves import save_atlas, save_backup, save_quests, skydata

HERE = os.path.dirname(os.path.abspath(__file__))
_NAME = "settings.dry.json" if "--dry-launch" in sys.argv else "settings.json"  # tests never touch the real one
SETTINGS_FILE = paths.data_file(_NAME, os.path.join(HERE, _NAME))
DEFAULTS = {
    "music": True,
    "music_volume": 30,
    "sfx": True,
    "sfx_volume": 60,  # sound
    "intro": True,
    "smoke": True,
    "backdrop": "changing",
    "brightness": 82,  # look
    "warn_gate": True,
    "close_after_launch": True,  # launching
    "check_updates": True,
    "app_updates": True,
    "backup": True,
    "keep_days": 14,  # checks and the vault
    "watch": True,
    "recap": True,  # while you play
    "profile": paths.PROFILE,  # the MO2 profile: its mods, saves and vault ("Default", else the first there is)
}
CHOICES = {"backdrop": ["changing", "fixed"], "keep_days": [7, 14, 30, 60, 90]}
RANGES = {"music_volume": (0, 100), "sfx_volume": (0, 100), "brightness": (40, 120)}


def choices():
    """The fixed choices, plus the MO2 profiles there are now."""
    return dict(CHOICES, profile=paths.profiles() or [DEFAULTS["profile"]])


def clean_settings(d):
    out = {}
    for k, v in (d or {}).items():
        if k not in DEFAULTS:
            continue
        default = DEFAULTS[k]
        if k == "profile":
            if v in paths.profiles():
                out[k] = v
        elif isinstance(default, bool):
            if isinstance(v, bool):
                out[k] = v
        elif k in CHOICES:
            if v in CHOICES[k]:
                out[k] = v
        elif k in RANGES and isinstance(v, (int, float)) and not isinstance(v, bool):
            lo, hi = RANGES[k]
            out[k] = int(max(lo, min(hi, round(v))))
    return out


def load_settings():
    saved = paths.read_json(SETTINGS_FILE, {})
    return dict(DEFAULTS, **(clean_settings(saved) if isinstance(saved, dict) else {}))


def save_settings(changes, reset=False):
    cur = dict(DEFAULTS) if reset else load_settings()
    cur.update(clean_settings(changes))
    paths.write_json(SETTINGS_FILE, cur, indent=2)
    apply_settings(cur)
    return cur


def apply_settings(cfg):
    save_backup.KEEP_DAYS = cfg["keep_days"]
    save_backup.ENABLED = cfg["backup"]
    if cfg["profile"] != paths.PROFILE:  # another profile: other mods, so forget what was read from the last one
        paths.PROFILE = cfg["profile"]
        skydata.forget()
        save_quests._QCACHE.clear()
        save_atlas._PARENT.clear()
        save_atlas._TAMRIEL.clear()
