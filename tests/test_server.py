"""The launcher server's pure logic: settings validation, the update row and restoring from the vault."""

import os
import sys

import pytest
import server
from conftest import write_save


# ------------------------------------------------------------------ settings
def test_clean_settings_drops_unknown_keys_and_wrong_types():
    assert server.clean_settings({"nope": 1, "intro": "yes", "check_updates": False}) == {"check_updates": False}


def test_clean_settings_only_accepts_listed_choices():
    assert server.clean_settings({"keep_days": 30}) == {"keep_days": 30}
    assert server.clean_settings({"keep_days": 31}) == {}


def test_clean_settings_clamps_ranges_and_rejects_bools():
    key = next(iter(server.RANGES))
    lo, hi = server.RANGES[key]
    assert server.clean_settings({key: hi + 1000}) == {key: hi}
    assert server.clean_settings({key: lo - 1000}) == {key: lo}
    assert server.clean_settings({key: True}) == {}


def test_settings_file_in_tests_is_never_the_real_one():
    assert os.path.basename(server.SETTINGS_FILE) == "settings.dry.json"


# ------------------------------------------------------------------ update row
@pytest.fixture
def preflight(monkeypatch):
    pf = {"running": False, "results": [("WARN", "masters", "x", [])], "counts": {"FAIL": 0, "WARN": 1, "INFO": 0}}
    monkeypatch.setitem(server.state, "preflight", pf)
    return pf


def test_update_row_is_added_once_then_replaced(preflight):
    server.put_update_row(("INFO", "updates", "asking", []))
    server.put_update_row(("WARN", "updates", "2 mods have updates", ["a", "b"]))

    rows = [r for r in preflight["results"] if r[1] == "updates"]
    assert rows == [("WARN", "updates", "2 mods have updates", ["a", "b"])]
    assert preflight["counts"] == {"FAIL": 0, "WARN": 2, "INFO": 0}


def test_update_row_notes_when_it_was_checked(preflight):
    server.put_update_row(("INFO", "updates", "all current", []), at=1_700_000_000)

    assert "checked" in preflight["results"][-1][2]


# ------------------------------------------------------------------ restore
@pytest.fixture
def vault(save_dirs, monkeypatch):
    saves, vault = save_dirs
    monkeypatch.setattr(server, "game_running", lambda: False)
    monkeypatch.setattr(server, "start_loading", lambda: True)
    monkeypatch.setattr(server, "log", lambda *a: None)
    folder = vault / server.PROFILE
    folder.mkdir(parents=True)
    return saves, folder


@pytest.fixture
def real_run(monkeypatch):
    """Restore for real (into the temporary save folder): without --dry-launch."""
    monkeypatch.setattr(sys, "argv", [a for a in sys.argv if a != "--dry-launch"])


@pytest.mark.parametrize("name", ["", "../Save1.ess", "sub/Save1.ess", "Save1.skse", "Missing.ess"])
def test_restore_rejects_anything_but_a_save_in_the_vault(vault, name):
    _, folder = vault
    write_save(folder, "Save1.ess")

    assert server.restore_save(name) == {"ok": False, "error": "That save is not in the vault."}


def test_restore_refuses_while_the_game_runs(vault, monkeypatch):
    monkeypatch.setattr(server, "game_running", lambda: True)

    assert server.restore_save("Save1.ess")["ok"] is False


def test_restore_in_a_test_run_changes_nothing(vault):
    saves, folder = vault
    write_save(folder, "Save1.ess")

    assert server.restore_save("Save1.ess") == {"ok": True, "dry": True}
    assert os.listdir(saves) == []


def test_restore_copies_the_save_back_as_the_newest(vault, real_run):
    saves, folder = vault
    write_save(folder, "Old.ess", age=86400)
    write_save(saves, "Current.ess", age=600)

    assert server.restore_save("Old.ess") == {"ok": True}

    newest = max(os.listdir(saves), key=lambda n: os.path.getmtime(saves / n))
    assert newest == "Old.ess"
    assert (saves / "Old.skse").exists()
    assert (saves / "Current.ess").exists()


@pytest.mark.xfail(strict=True, reason="backup() runs first and overwrites the vault copy with the save-folder one")
def test_restore_never_replaces_a_different_save_with_the_same_name(vault, real_run):
    saves, folder = vault
    write_save(folder, "Save1.ess", size=64)
    write_save(saves, "Save1.ess", size=128, age=600)

    result = server.restore_save("Save1.ess")

    assert result["ok"] is False
    assert os.path.getsize(saves / "Save1.ess") == 128
    assert os.path.getsize(folder / "Save1.ess") == 64
