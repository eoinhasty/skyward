"""A main-menu launch makes F24 Start On Save's skip key, then puts the INI back exactly as it was."""

import pytest

from skyward import paths
from skyward.launch import start_on_save as sos

INI = (
    "﻿[Settings]\r\n\r\n;Auto load saves belonging to this character only.\r\nsCharacterName = \r\n\r\n"
    ";Skip autoload by pressing this key (default: SHIFT) before the main menu loads.\r\niSkipAutoLoadHotkey = 16\r\n"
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
    monkeypatch.setattr(paths, "PLAIN", False)
    monkeypatch.setattr(paths, "MODS", str(root / "mods"))
    monkeypatch.setattr(paths, "OVERWRITE", str(root / "overwrite"))
    monkeypatch.setattr(paths, "GAME_DATA", str(tmp_path / "Game" / "Data"))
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


def test_a_main_menu_launch_makes_f24_the_skip_key(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    text = ini.read_bytes().decode("utf-8")
    assert "iSkipAutoLoadHotkey = 135\r\n" in text  # VK_F24
    assert "sCharacterName = \r\n" in text  # the rest as it was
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
    ini.write_text("[Settings]\nsCharacterName = \niSkipAutoLoadHotkey = 135\n")  # the plugin's own save
    sos.restore()
    assert ini.read_text() == "[Settings]\nsCharacterName = \niSkipAutoLoadHotkey = 16\n"


def test_a_second_main_menu_launch_keeps_the_real_values(mo2):
    _root, ini = mo2
    sos.stop_at_menu()
    sos.stop_at_menu()  # the first was never put back (the launcher closed)
    sos.restore()
    assert ini.read_bytes() == INI.encode("utf-8")


def test_f24_is_always_let_go_and_the_ini_put_back(mo2, monkeypatch):
    from skyward.launcher import game

    _root, ini = mo2
    keys = []
    monkeypatch.setattr(sos, "hold_skip_key", keys.append)
    monkeypatch.setattr(game, "log", lambda *a: None)
    monkeypatch.setattr(game.time, "sleep", lambda s: None)
    sos.stop_at_menu()
    ini.unlink()  # gone meanwhile: the wait ends at once
    game.restore_once_read(str(ini), 0)
    assert keys == [False]
    assert sos.restore() is None  # nothing left waiting


def test_without_mod_organizer_the_ini_is_in_the_game_folder(tmp_path, monkeypatch):
    ini = tmp_path / "Data" / "SKSE" / "Plugins" / "po3_StartOnSave.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[Settings]\n")
    monkeypatch.setattr(paths, "MO2", "")
    monkeypatch.setattr(paths, "PLAIN", True)
    monkeypatch.setattr(paths, "GAME_DATA", str(tmp_path / "Data"))
    assert sos.ini_path() == str(ini)
