"""A main-menu launch points Start On Save at nobody, then puts the INI back exactly as it was."""

import pytest

from skyward import paths
from skyward.launch import start_on_save as sos

INI = (
    "﻿[Settings]\r\n\r\n;Auto load saves belonging to this character only.\r\nsCharacterName = \r\n\r\n"
    ";Automatically start a new game if there are no saves.\r\nbStartNewGame = true\r\n"
)


@pytest.fixture
def mo2(tmp_path, monkeypatch):
    """A temporary MO2 with one profile whose mods are [Other, Start On Save] (highest priority first)."""
    root = tmp_path / "MO2"
    (root / "profiles" / "Default").mkdir(parents=True)
    (root / "profiles" / "Default" / "modlist.txt").write_text("+Other\n+Start On Save\n-Disabled\n")
    plugins = root / "mods" / "Start On Save" / "SKSE" / "Plugins"
    plugins.mkdir(parents=True)
    (plugins / "po3_StartOnSave.ini").write_bytes(INI.encode("utf-8"))
    (root / "overwrite").mkdir()
    monkeypatch.setattr(paths, "MO2", str(root))
    monkeypatch.setattr(paths, "MODS", str(root / "mods"))
    monkeypatch.setattr(paths, "PROFILES", str(root / "profiles"))
    monkeypatch.setattr(paths, "PROFILE", "Default")
    monkeypatch.setattr(paths, "REPORTS", str(tmp_path / "reports"))
    (tmp_path / "reports").mkdir()
    return root, plugins / "po3_StartOnSave.ini"


def test_the_ini_comes_from_an_enabled_mod(mo2):
    _root, ini = mo2
    assert sos.ini_path() == str(ini)


def test_the_overwrite_folder_wins(mo2):
    root, _ini = mo2
    over = root / "overwrite" / "SKSE" / "Plugins"
    over.mkdir(parents=True)
    (over / "po3_StartOnSave.ini").write_text("[Settings]\n")
    assert sos.ini_path() == str(over / "po3_StartOnSave.ini")


def test_without_start_on_save_there_is_nothing_to_change(mo2):
    _root, ini = mo2
    ini.unlink()
    assert sos.ini_path() is None
    assert sos.stop_at_menu() is None


def test_a_main_menu_launch_points_it_at_nobody(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    text = ini.read_bytes().decode("utf-8")
    assert "sCharacterName = %s\r\n" % sos.NOBODY in text
    assert "bStartNewGame = false\r\n" in text
    assert text.startswith("﻿[Settings]\r\n\r\n;Auto load")  # BOM, comments and line ends kept


def test_putting_it_back_restores_every_byte(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    assert sos.restore() == str(ini)
    assert ini.read_bytes() == INI.encode("utf-8")
    assert sos.restore() is None  # nothing left waiting


def test_values_the_plugin_rewrote_meanwhile_are_put_back_too(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    ini.write_text("[Settings]\nsCharacterName = %s\nbStartNewGame = false\n" % sos.NOBODY)  # the plugin's own save
    sos.restore()
    assert ini.read_text() == "[Settings]\nsCharacterName = \nbStartNewGame = true\n"


def test_a_second_main_menu_launch_keeps_the_real_values(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    sos.stop_at_menu()  # the first was never put back (the launcher closed)
    sos.restore()
    assert ini.read_bytes() == INI.encode("utf-8")
