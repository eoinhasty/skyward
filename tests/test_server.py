"""The launcher server's logic: settings validation, the update row, restoring from the vault and the vault list."""

import os
import sys

import api
import appstate
import game
import loading
import pytest
import restore
import server_data
import settings
from conftest import ess_bytes, write_save


# ------------------------------------------------------------------ settings
def test_clean_settings_drops_unknown_keys_and_wrong_types():
    assert settings.clean_settings({"nope": 1, "intro": "yes", "check_updates": False}) == {"check_updates": False}


def test_clean_settings_only_accepts_listed_choices():
    assert settings.clean_settings({"keep_days": 30}) == {"keep_days": 30}
    assert settings.clean_settings({"keep_days": 31}) == {}


def test_clean_settings_clamps_ranges_and_rejects_bools():
    key = next(iter(settings.RANGES))
    lo, hi = settings.RANGES[key]
    assert settings.clean_settings({key: hi + 1000}) == {key: hi}
    assert settings.clean_settings({key: lo - 1000}) == {key: lo}
    assert settings.clean_settings({key: True}) == {}


def test_settings_file_in_tests_is_never_the_real_one():
    assert os.path.basename(settings.SETTINGS_FILE) == "settings.dry.json"


# ------------------------------------------------------------------ update row
@pytest.fixture
def preflight(monkeypatch):
    pf = {"running": False, "results": [("WARN", "masters", "x", [])], "counts": {"FAIL": 0, "WARN": 1, "INFO": 0}}
    monkeypatch.setitem(appstate.state, "preflight", pf)
    return pf


def test_update_row_is_added_once_then_replaced(preflight):
    loading.put_update_row(("INFO", "updates", "asking", []))
    loading.put_update_row(("WARN", "updates", "2 mods have updates", ["a", "b"]))

    rows = [r for r in preflight["results"] if r[1] == "updates"]
    assert rows == [("WARN", "updates", "2 mods have updates", ["a", "b"])]
    assert preflight["counts"] == {"FAIL": 0, "WARN": 2, "INFO": 0}


def test_update_row_notes_when_it_was_checked(preflight):
    loading.put_update_row(("INFO", "updates", "all current", []), at=1_700_000_000)

    assert "checked" in preflight["results"][-1][2]


# ------------------------------------------------------------------ restore
@pytest.fixture
def vault(save_dirs, monkeypatch):
    saves, vault = save_dirs
    monkeypatch.setattr(game, "game_running", lambda: False)
    monkeypatch.setattr(loading, "start_loading", lambda: True)
    monkeypatch.setattr(restore, "log", lambda *a: None)
    folder = vault / server_data.PROFILE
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

    assert restore.restore_save(name) == {"ok": False, "error": "That save is not in the vault."}


def test_restore_refuses_while_the_game_runs(vault, monkeypatch):
    monkeypatch.setattr(game, "game_running", lambda: True)

    assert restore.restore_save("Save1.ess")["ok"] is False


def test_restore_in_a_test_run_changes_nothing(vault):
    saves, folder = vault
    write_save(folder, "Save1.ess")

    assert restore.restore_save("Save1.ess") == {"ok": True, "dry": True}
    assert os.listdir(saves) == []


def test_restore_copies_the_save_back_as_the_newest(vault, real_run):
    saves, folder = vault
    write_save(folder, "Old.ess", age=86400)
    write_save(saves, "Current.ess", age=600)

    assert restore.restore_save("Old.ess") == {"ok": True}

    newest = max(os.listdir(saves), key=lambda n: os.path.getmtime(saves / n))
    assert newest == "Old.ess"
    assert (saves / "Old.skse").exists()
    assert (saves / "Current.ess").exists()


def test_restore_never_replaces_a_different_save_with_the_same_name(vault, real_run):
    saves, folder = vault
    write_save(folder, "Save1.ess", size=64)
    write_save(saves, "Save1.ess", size=128, age=600)

    result = restore.restore_save("Save1.ess")

    assert result["ok"] is False
    assert os.path.getsize(saves / "Save1.ess") == 128
    assert os.path.getsize(folder / "Save1.ess") == 64


# ------------------------------------------------------------------ the vault list
@pytest.fixture
def loads(monkeypatch):
    """The profile loads Skyrim.esm and Kept.esp only."""
    monkeypatch.setattr(server_data.sr, "profile_plugins", lambda: (set(), lambda p: p in ("Skyrim.esm", "Kept.esp")))
    monkeypatch.setattr(server_data, "_plugin_lists", {})


def test_vault_marks_saves_that_use_plugins_that_wont_load(vault, loads):
    _, folder = vault
    (folder / "Old.ess").write_bytes(ess_bytes(["Skyrim.esm", "Gone.esp"], ["Gone Too.esl"]))
    (folder / "Fine.ess").write_bytes(ess_bytes(["Skyrim.esm", "Kept.esp"]))

    rows = {r["file"]: r for r in server_data.build_backups()["saves"]}

    assert rows["Old.ess"]["missing"] == ["Gone.esp", "Gone Too.esl"]
    assert rows["Fine.ess"]["missing"] == []


def test_vault_leaves_unreadable_saves_unmarked(vault, loads):
    _, folder = vault
    write_save(folder, "Broken.ess")

    assert server_data.build_backups()["saves"][0]["missing"] is None


def test_vault_reads_each_backup_only_once(vault, loads, monkeypatch):
    _, folder = vault
    (folder / "Old.ess").write_bytes(ess_bytes(["Gone.esp"]))
    reads = []
    real = server_data.ess.read_plugins
    monkeypatch.setattr(server_data.ess, "read_plugins", lambda p: reads.append(p) or real(p))

    server_data.build_backups()
    server_data.build_backups()

    assert len(reads) == 1


# ------------------------------------------------------------------ test runs and the vault
def test_a_test_run_never_writes_to_the_vault(save_dirs):
    saves, vault = save_dirs
    write_save(saves, "Save1.ess")

    assert appstate.backup_saves() == ([], [])
    assert not (vault / server_data.PROFILE / "Save1.ess").exists()


def test_a_real_run_backs_up_new_saves(save_dirs, real_run):
    saves, vault = save_dirs
    write_save(saves, "Save1.ess")

    copied, _ = appstate.backup_saves()

    assert copied
    assert (vault / server_data.PROFILE / "Save1.ess").exists()


def test_the_test_hooks_reach_only_a_test_run(monkeypatch):
    assert not api.test_hooks_blocked("/js/testing.js")
    monkeypatch.setattr(sys, "argv", [a for a in sys.argv if a != "--dry-launch"])
    assert api.test_hooks_blocked("/js/testing.js")
    assert api.test_hooks_blocked("/js/testing.js?v=2")
    assert not api.test_hooks_blocked("/js/boot.js")
