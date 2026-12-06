"""Shared fixtures. Every test runs against temporary folders: nothing here may touch the real
save folder, the vault on D: or the launcher's settings."""

import os
import struct
import sys
import zlib

import pytest

# settings.py picks its settings file from argv at import time; the dry one is never the real settings.json
if "--dry-launch" not in sys.argv:
    sys.argv.append("--dry-launch")


@pytest.fixture
def save_dirs(tmp_path, monkeypatch):
    """A temporary save folder and vault, wired into save_backup and paths."""
    from skyward import paths
    from skyward.saves import save_backup

    saves, vault = tmp_path / "saves", tmp_path / "vault"
    saves.mkdir()
    monkeypatch.setattr(save_backup, "ROOT", str(vault))
    monkeypatch.setattr(save_backup, "saves_dir", lambda profile=None: str(saves))
    monkeypatch.setattr(paths, "saves_dir", lambda profile=None: str(saves))
    return saves, vault


def write_save(folder, name, size=64, age=3600, cosave=True):
    """Write a fake .ess (and .skse) of `size` bytes, last modified `age` seconds ago."""
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(b"\0" * size)
    if cosave:
        with open(os.path.splitext(path)[0] + ".skse", "wb") as f:
            f.write(b"co")
    t = os.path.getmtime(path) - age
    for p in (path, os.path.splitext(path)[0] + ".skse"):
        if os.path.exists(p):
            os.utime(p, (t, t))
    return path


def ess_bytes(plugins, light=(), compression=2, form_version=78, shot=(2, 1)):
    """A minimal made-up save: the header, a tiny screenshot and a body that holds only the plugin lists.
    compression: 0 none, 1 zlib, 2 LZ4 (written as a single literal-only block, which is valid LZ4)."""

    def ws(text):
        b = text.encode("cp1252")
        return struct.pack("<H", len(b)) + b

    header = struct.pack("<II", 12, 7) + ws("Test") + struct.pack("<I", 3) + ws("Nowhere") + ws("0.01.00")
    header += ws("NordRace") + struct.pack("<HffQII", 0, 0.0, 1.0, 0, *shot) + struct.pack("<H", compression)
    info = struct.pack("<B", len(plugins)) + b"".join(ws(p) for p in plugins)
    if form_version >= 78:
        info += struct.pack("<H", len(light)) + b"".join(ws(p) for p in light)
    body = struct.pack("<BI", form_version, len(info)) + info + b"\0" * 64  # the rest of a real body follows
    if compression == 1:
        packed = zlib.compress(body)
    elif compression == 2:
        n = len(body) - 15
        packed = bytes([0xF0]) + b"\xff" * (n // 255) + bytes([n % 255]) + body
    if compression:
        body = struct.pack("<II", len(body), len(packed)) + packed
    shot_bytes = b"\x80" * (shot[0] * shot[1] * 4)
    return b"TESV_SAVEGAME" + struct.pack("<I", len(header)) + header + shot_bytes + body
