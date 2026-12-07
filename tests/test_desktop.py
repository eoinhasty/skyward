r"""The window's Edge profile: in %LOCALAPPDATA%\Skyward, moved from its old place unless a window has it open."""

import pytest

from skyward import paths
from skyward.launcher import desktop


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "LOCAL", str(tmp_path / "Skyward"))
    return tmp_path


def test_a_new_profile_is_made_in_the_local_folder(local):
    assert desktop.edge_profile() == str(local / "Skyward" / "edge")
    assert (local / "Skyward" / "edge").is_dir()


def test_the_old_profile_moves_with_what_it_remembers(local):
    old = local / "SkyrimLauncher" / "edge"
    old.mkdir(parents=True)
    (old / "Local State").write_text("size")

    assert desktop.edge_profile() == str(local / "Skyward" / "edge")
    assert (local / "Skyward" / "edge" / "Local State").read_text() == "size"
    assert not (local / "SkyrimLauncher").exists()


def test_an_old_profile_still_open_is_used_as_it_is(local):
    old = local / "SkyrimLauncher" / "edge"
    old.mkdir(parents=True)
    (old / "lockfile").write_text("")

    assert desktop.edge_profile() == str(old)
    assert not (local / "Skyward" / "edge").exists()


def test_the_new_profile_wins_over_an_old_one(local):
    (local / "SkyrimLauncher" / "edge").mkdir(parents=True)
    (local / "Skyward" / "edge").mkdir(parents=True)

    assert desktop.edge_profile() == str(local / "Skyward" / "edge")
    assert (local / "SkyrimLauncher" / "edge").is_dir()
