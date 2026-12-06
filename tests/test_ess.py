"""The save reader. The real-save test only runs on a PC with the game set up (pytest -m local)."""

import os

import pytest
from conftest import ess_bytes

from skyward import paths
from skyward.saves import ess


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("0.00.00", 0), ("12.34.56", 12 * 3600 + 34 * 60 + 56), ("120.05.01", 120 * 3600 + 301)],
)
def test_playtime_seconds_reads_the_header_clock(text, seconds):
    assert ess.playtime_seconds(text) == seconds


@pytest.mark.parametrize("text", ["", "12.34", "a.b.c", "1.2.3.4"])
def test_playtime_seconds_rejects_anything_else(text):
    assert ess.playtime_seconds(text) is None


def test_a_file_that_is_not_a_save_is_refused(tmp_path):
    path = tmp_path / "x.ess"
    path.write_bytes(b"not a save at all")

    with pytest.raises(ValueError, match="not a Skyrim save"):
        ess.Save(str(path))


@pytest.mark.parametrize("compression", [0, 1, 2])
def test_read_plugins_lists_full_and_light_plugins(tmp_path, compression):
    path = tmp_path / "s.ess"
    path.write_bytes(ess_bytes(["Skyrim.esm", "Mod A.esp"], ["Light.esl"], compression=compression))

    assert ess.read_plugins(str(path)) == (["Skyrim.esm", "Mod A.esp"], ["Light.esl"])


def test_lz4_block_can_stop_early():
    data = bytes(range(40))
    block = bytes([0xF0, len(data) - 15]) + data  # one literal-only sequence

    assert ess.lz4_block(block, len(data)) == data
    assert ess.lz4_block(block, len(data), limit=5) == data[:5]


def test_old_saves_have_no_light_plugin_list(tmp_path):
    path = tmp_path / "s.ess"
    path.write_bytes(ess_bytes(["Skyrim.esm"], form_version=74))

    assert ess.read_plugins(str(path)) == (["Skyrim.esm"], [])


def test_read_plugins_refuses_a_file_that_is_not_a_save(tmp_path):
    path = tmp_path / "x.ess"
    path.write_bytes(b"not a save at all")

    with pytest.raises(ValueError, match="not a Skyrim save"):
        ess.read_plugins(str(path))


@pytest.mark.local
def test_the_newest_real_save_parses():
    if not os.path.isdir(paths.saves_dir()):
        pytest.skip("no save folder on this PC")
    s = ess.Save(ess.latest())

    assert s.header["name"]
    assert s.header["level"] >= 1
    assert s.plugins, "a save always lists its plugins"
