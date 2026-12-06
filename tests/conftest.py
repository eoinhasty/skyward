"""Shared fixtures. Every test runs against temporary folders: nothing here may touch the real
save folder, the vault on D: or the launcher's settings."""

import os
import sys

import esswriter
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
    """A made-up save that differs only in its plugin lists (esswriter.save for anything more)."""
    return esswriter.save(plugins=plugins, light=light, compression=compression, form_version=form_version, shot=shot)


def pytest_addoption(parser):
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        help="rewrite the stored made-up saves and their expected output in tests/data instead of comparing",
    )
