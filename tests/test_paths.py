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
