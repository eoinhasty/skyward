"""The checks before playing. A test run (dry) only looks: nothing goes to the vault or leaves the save folder."""

import types

import pytest

from skyward.launch import preflight


@pytest.fixture
def calls(monkeypatch):
    """Every check stubbed out; the vault and co-save checks record what they were asked to do."""
    seen = {}
    for name in [n for n in dir(preflight) if n.startswith("check_")]:
        monkeypatch.setattr(preflight, name, lambda *a, **k: None)
    monkeypatch.setattr(preflight, "check_backup", lambda copy=True: seen.update(copy=copy))
    monkeypatch.setattr(preflight, "check_cosaves", lambda fix: seen.update(fix=fix))
    return seen


SAVE = types.SimpleNamespace(path="Save1_0000ABCD_0_x.ess", header={"game_time": "1.00.00"})


def test_a_real_run_backs_up_and_fixes(calls):
    preflight.run(fix=True, save_context=(SAVE, None))
    assert calls == {"copy": True, "fix": True}


def test_a_test_run_only_looks(calls):
    preflight.run(fix=True, save_context=(SAVE, None), dry=True)
    assert calls == {"copy": False, "fix": False}


def test_the_backup_check_without_copying_never_touches_the_vault(monkeypatch):
    def no(*a):
        raise AssertionError("copied to the vault")

    monkeypatch.setattr(preflight.save_backup, "backup", no)
    monkeypatch.setattr(preflight.save_backup, "summary", lambda *a: (3, 1048576, None))
    monkeypatch.setattr(preflight.save_backup, "dest_dir", lambda *a: "vault")
    monkeypatch.setattr(preflight, "results", [])
    preflight.check_backup(copy=False)
    assert preflight.results[-1][0] == "OK"


def test_a_save_without_a_character_id_in_its_name_still_gets_checked(calls):
    renamed = types.SimpleNamespace(path="auto_test.ess", header={"game_time": "1.00.00"})
    preflight.run(save_context=(renamed, None), dry=True)
    assert calls == {"copy": False, "fix": False}


def test_before_the_first_save_only_the_setup_is_checked(calls, monkeypatch):
    ran = []
    for name in ("check_plugins", "check_save", "check_mods"):
        monkeypatch.setattr(preflight, name, lambda *a, n=name: ran.append(n))
    counts = preflight.run(fix=True, save_context=(None, None))
    assert counts == {"FAIL": 0, "WARN": 0, "INFO": 0}
    assert ran == [] and calls == {}  # nothing about a save, nothing copied or deleted


def test_a_save_folder_without_saves_has_none(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.paths, "saves_dir", lambda *a: str(tmp_path))
    (tmp_path / "steam_autocloud.vdf").write_text("")
    assert preflight.has_saves() is False
    (tmp_path / "Save1.ess").write_bytes(b"")
    assert preflight.has_saves() is True
    monkeypatch.setattr(preflight.paths, "saves_dir", lambda *a: str(tmp_path / "missing"))
    assert preflight.has_saves() is False
