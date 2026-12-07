import json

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
