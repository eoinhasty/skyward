import json
import os

import pytest

from skyward import paths


def test_no_paths_file_means_the_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CONFIG_FILE", str(tmp_path / "paths.json"))

    assert paths._config() == {}


def test_the_paths_file_is_read(tmp_path, monkeypatch):
    f = tmp_path / "paths.json"
    f.write_text(json.dumps({"mo2": "X:/MO2"}), encoding="utf-8")
    monkeypatch.setattr(paths, "CONFIG_FILE", str(f))

    assert paths._config() == {"mo2": "X:/MO2"}


@pytest.mark.parametrize("text", ["{not json", "[1, 2]"])
def test_a_broken_paths_file_stops_instead_of_using_defaults(tmp_path, monkeypatch, text):
    f = tmp_path / "paths.json"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(paths, "CONFIG_FILE", str(f))

    with pytest.raises(SystemExit, match="paths.json"):
        paths._config()


def test_a_file_left_beside_the_code_moves_to_the_data_folder(tmp_path, monkeypatch):
    data, old = tmp_path / "Skyward", tmp_path / "settings.json"
    old.write_text("{}")
    monkeypatch.setattr(paths, "DATA", str(data))

    path = paths.data_file("settings.json", str(old))

    assert path == str(data / "settings.json")
    assert (data / "settings.json").read_text() == "{}"
    assert not old.exists()


def test_a_file_already_in_the_data_folder_wins(tmp_path, monkeypatch):
    data, old = tmp_path / "Skyward", tmp_path / "settings.json"
    data.mkdir()
    (data / "settings.json").write_text("new")
    old.write_text("old")
    monkeypatch.setattr(paths, "DATA", str(data))

    paths.data_file("settings.json", str(old))

    assert (data / "settings.json").read_text() == "new"
    assert old.read_text() == "old"


def test_the_data_folder_is_apart_from_the_code():
    assert not paths.DATA.startswith(paths.ROOT)
    assert not paths.CONFIG_FILE.startswith(paths.ROOT)


# ------------------------------------------------------------------ built art and the window's profile
def test_built_art_lives_apart_from_the_code():
    assert not paths.LOCAL.startswith(paths.ROOT) and paths.ASSETS.startswith(paths.LOCAL)


@pytest.mark.parametrize("rel", ["game/fonts/books.ttf", "bg/bg0.jpg", "emblem.png", "fog.png"])
def test_built_files_are_found_in_the_local_folder(rel):
    assert paths.asset(rel) == os.path.join(paths.ASSETS, *rel.split("/"))


@pytest.mark.parametrize("rel", ["fonts/Cinzel.ttf", "", "../paths.json", "c:/x/game", "..\\game"])
def test_the_rest_is_not_built(rel):
    assert paths.asset(rel) is None


def test_nothing_climbs_out_of_the_built_folder():
    game = os.path.join(paths.ASSETS, "game")
    assert paths.asset("game/../../paths.json") == os.path.join(game, "paths.json")
    assert paths.asset("game/c:/secret") == os.path.join(game, "secret")
    assert paths.asset("game/a\\..\\..\\b") == game


def test_built_art_beside_the_code_moves_once(tmp_path, monkeypatch):
    old = tmp_path / "skyward" / "launcher" / "assets"
    (old / "game" / "fonts").mkdir(parents=True)
    (old / "game" / "fonts" / "books.ttf").write_text("old")
    (old / "fonts").mkdir()  # Cinzel, part of the code: stays
    (old / "emblem.png").write_text("old")
    new = tmp_path / "Local" / "assets"
    new.mkdir(parents=True)
    (new / "emblem.png").write_text("new")
    monkeypatch.setattr(paths, "ROOT", str(tmp_path))
    monkeypatch.setattr(paths, "ASSETS", str(new))

    paths.move_old_assets()

    assert (new / "game" / "fonts" / "books.ttf").read_text() == "old" and not (old / "game").exists()
    assert (new / "emblem.png").read_text() == "new" and (old / "emblem.png").exists()
    assert (old / "fonts").is_dir() and not (new / "fonts").exists()


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """Set up without Mod Organizer: a made-up game folder and the game's own folder under AppData."""
    game = tmp_path / "Skyrim"
    (game / "Data").mkdir(parents=True)
    (game / "SkyrimSE.exe").write_bytes(b"")
    monkeypatch.setattr(paths, "MO2", "")
    monkeypatch.setattr(paths, "PLAIN", True)
    monkeypatch.setattr(paths, "GAME", str(game))
    monkeypatch.setattr(paths, "GAME_DATA", str(game / "Data"))
    monkeypatch.setattr(paths, "GAME_LOCAL", str(tmp_path / "AppData" / "Skyrim Special Edition"))
    monkeypatch.setattr(paths, "DOCS", str(tmp_path / "Documents" / "My Games" / "Skyrim Special Edition"))
    return tmp_path


def test_without_mod_organizer_the_game_keeps_the_plugin_list(plain):
    assert paths.profile_dir() == str(plain / "AppData" / "Skyrim Special Edition")
    assert paths.profiles() == [] and paths.enabled_mods() == []
    assert paths.data_dirs() == [str(plain / "Skyrim" / "Data")]
    assert paths.saves_dir() == str(plain / "Documents" / "My Games" / "Skyrim Special Edition" / "Saves")


def test_without_mod_organizer_the_game_starts_through_skse_if_it_is_there(plain):
    assert paths.game_command() == [str(plain / "Skyrim" / "SkyrimSE.exe")]
    (plain / "Skyrim" / "skse64_loader.exe").write_bytes(b"")
    assert paths.game_command() == [str(plain / "Skyrim" / "skse64_loader.exe")]


def test_a_game_without_mods_has_no_plugin_list(plain):
    """The game writes plugins.txt only once there's a mod to list; until then only its own files load."""
    assert paths.active_plugins() == [] and paths.creations() == []
    local = plain / "AppData" / "Skyrim Special Edition"
    local.mkdir(parents=True)
    (local / "plugins.txt").write_text("# a comment\n*Unofficial Patch.esp\nOff.esp\n", encoding="utf-8")
    (plain / "Skyrim" / "Skyrim.ccc").write_text("ccBGSSSE001-Fish.esm\n\n", encoding="utf-8")
    assert paths.active_plugins() == ["Unofficial Patch.esp"]
    assert paths.creations() == ["ccBGSSSE001-Fish.esm"]


def test_the_masters_check_copes_without_a_plugin_list(plain, monkeypatch):
    from skyward.launch import masters_check

    monkeypatch.setattr(masters_check, "GAME_DATA", str(plain / "Skyrim" / "Data"))
    assert masters_check.problems(None) == ([], 0)
