"""The save reader. The real-save test only runs on a PC with the game set up (pytest -m local)."""

import os

import ess
import pytest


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


@pytest.mark.local
def test_the_newest_real_save_parses():
    if not os.path.isdir(ess.SAVES):
        pytest.skip("no save folder on this PC")
    s = ess.Save(ess.latest())

    assert s.header["name"]
    assert s.header["level"] >= 1
    assert s.plugins, "a save always lists its plugins"
