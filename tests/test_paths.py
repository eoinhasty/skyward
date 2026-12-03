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
