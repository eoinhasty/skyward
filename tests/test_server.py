"""The launcher server's logic: settings validation, the update row, restoring from the vault and the vault list."""

import datetime
import io
import json
import logging
import os
import socket
import sys
import threading
import urllib.error
import urllib.request

import pytest
from conftest import ess_bytes, write_save

from skyward import paths
from skyward.launcher import api, appstate, desktop, game, loading, restore, server_data, settings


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


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    """Two MO2 profiles in a temporary folder; the profile in play is put back afterwards."""
    for name in ("Default", "Survival"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "modlist.txt").write_text("")
        (tmp_path / name / "settings.ini").write_text("[General]\nLocalSaves=true\n")
    (tmp_path / "Not a profile").mkdir()
    monkeypatch.setattr(paths, "PLAIN", False)
    monkeypatch.setattr(paths, "PROFILES", str(tmp_path))
    monkeypatch.setattr(paths, "PROFILE", "Default")
    return tmp_path


def test_profiles_are_the_folders_with_a_modlist(profiles):
    assert paths.profiles() == ["Default", "Survival"]
    assert settings.choices()["profile"] == ["Default", "Survival"]


def test_clean_settings_only_accepts_a_profile_that_exists(profiles):
    assert settings.clean_settings({"profile": "Survival"}) == {"profile": "Survival"}
    assert settings.clean_settings({"profile": "Gone"}) == {}
    assert settings.clean_settings({"profile": "Not a profile"}) == {}


def test_choosing_a_profile_moves_saves_and_vault_and_forgets_the_old_mods(profiles, monkeypatch):
    from skyward.saves import save_backup, skydata

    monkeypatch.setattr(save_backup, "ROOT", str(profiles / "vault"))
    monkeypatch.setattr(skydata, "_DIRS", ["old mods"])
    settings.apply_settings(dict(settings.DEFAULTS, profile="Survival"))

    assert paths.saves_dir() == os.path.join(str(profiles), "Survival", "saves")
    assert save_backup.dest_dir() == os.path.join(str(profiles), "vault", "Survival")
    assert skydata._DIRS is None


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
    folder = vault / paths.PROFILE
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
    assert not (vault / paths.PROFILE / "Save1.ess").exists()


def test_a_real_run_backs_up_new_saves(save_dirs, real_run):
    saves, vault = save_dirs
    write_save(saves, "Save1.ess")

    copied, _ = appstate.backup_saves()

    assert copied
    assert (vault / paths.PROFILE / "Save1.ess").exists()


def test_the_test_hooks_reach_only_a_test_run(monkeypatch):
    assert not api.test_hooks_blocked("/js/testing.js")
    monkeypatch.setattr(sys, "argv", [a for a in sys.argv if a != "--dry-launch"])
    assert api.test_hooks_blocked("/js/testing.js")
    assert api.test_hooks_blocked("/js/testing.js?v=2")
    assert not api.test_hooks_blocked("/js/boot.js")


def test_a_release_without_the_test_hooks_still_answers_for_them(monkeypatch, tmp_path):
    """A release leaves js/testing.js out; the page still asks for it, even in a --dry-launch or --demo run."""
    monkeypatch.setattr(api, "HERE", str(tmp_path))
    assert api.test_hooks_blocked("/js/testing.js")


# ------------------------------------------------------------------ errors
@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "launcher.log"
    monkeypatch.setattr(server_data, "LOG", str(path))
    return path


def test_a_failing_route_is_logged_and_answered(log_file, monkeypatch):
    def boom(force=False):
        raise RuntimeError("disk full")

    monkeypatch.setattr(appstate, "backup_saves", boom)
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/backup" % port, data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        body = json.loads(e.value.read())
    finally:
        srv.shutdown()
        srv.server_close()
    assert e.value.code == 500
    assert body["ok"] is False and "disk full" in body["error"]
    assert "POST /api/backup failed" in log_file.read_text()


def test_the_resting_page_learns_when_the_game_has_closed(monkeypatch):
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def running():
        with urllib.request.urlopen("http://127.0.0.1:%d/api/running" % port, timeout=5) as r:
            return json.load(r)

    try:
        monkeypatch.setitem(game.watch, "on", True)
        assert running()["watching"] is True
        monkeypatch.setitem(game.watch, "on", False)
        monkeypatch.setitem(appstate.state, "game_running", False)
        monkeypatch.setattr(api.save_backup, "ENABLED", True)
        assert running() == {"watching": False, "game_running": False, "backup": True}
        with urllib.request.urlopen("http://127.0.0.1:%d/resting.html" % port, timeout=5) as r:
            assert b"/api/running" in r.read()
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_written_log_is_offered_only_once_it_exists(tmp_path, monkeypatch):
    from skyward.launcher import desktop

    diary = tmp_path / "Playthrough Log.md"
    monkeypatch.setattr(desktop, "diary_file", lambda: str(diary))
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def has_diary():
        with urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port, timeout=5) as r:
            return json.load(r)["has_diary"]

    try:
        assert has_diary() is False
        diary.write_text("# log")
        assert has_diary() is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_warnings_from_the_save_tools_reach_the_log(log_file):
    handler = server_data.LogHandler()
    logger = logging.getLogger("skyward.saves.skydata")
    logger.addHandler(handler)
    try:
        logger.warning("skipped %s", "x.bsa")
    finally:
        logger.removeHandler(handler)
    assert "skipped x.bsa" in log_file.read_text()


# ------------------------------------------------------------------ launch
def test_a_test_run_never_changes_start_on_save(monkeypatch):
    from skyward.launch import start_on_save

    def no(*a):
        raise AssertionError("touched the INI")

    monkeypatch.setattr(start_on_save, "stop_at_menu", no)
    monkeypatch.setattr(start_on_save, "restore", no)
    monkeypatch.setattr(game, "start_watch", lambda: None)
    monkeypatch.setattr(game, "log", lambda *a: None)
    monkeypatch.setattr(game.paths, "is_running", lambda name: False)
    monkeypatch.setitem(appstate.state, "preflight", {"counts": {"FAIL": 0, "WARN": 0, "INFO": 0}})
    monkeypatch.setitem(appstate.state, "checks_at", None)

    assert game.launch(False, menu=True)["dry"] is True


def test_built_art_is_served_from_the_local_folder(tmp_path, monkeypatch):
    (tmp_path / "bg").mkdir()
    (tmp_path / "bg" / "bg0.jpg").write_bytes(b"built")
    monkeypatch.setattr(paths, "ASSETS", str(tmp_path))
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(p):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, p), timeout=5) as r:
            return r.read()

    try:
        assert get("/assets/bg/bg0.jpg") == b"built"
        assert get("/assets/fonts/Cinzel.ttf")[:4] == b"\x00\x01\x00\x00"  # part of the code, served from it
        assert get("/assets/emblem.png")[:4] == b"\x89PNG"  # none built: a plain one
        from PIL import Image

        icon = Image.open(io.BytesIO(get("/icon.png")))
        assert icon.size == (256, 256)  # square, so Windows doesn't stretch it
        with pytest.raises(urllib.error.HTTPError):
            get("/assets/bg/bg1.jpg")
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("needs_setup", [True, False])
def test_the_setup_has_a_page_of_its_own(monkeypatch, needs_setup):
    """Until the folders are set, "/" sends the window to /setup.html rather than showing it under "/": a page
    kept for "/" would otherwise come back after saving, since every file in a release's zip has the same date."""
    from skyward.launcher import setup

    monkeypatch.setattr(setup, "ON", needs_setup)
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    class NoFollow(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None

    try:
        try:
            r = urllib.request.build_opener(NoFollow).open("http://127.0.0.1:%d/" % port, timeout=5)
            status, where, body, cache = r.status, None, r.read(), r.headers["Cache-Control"]
        except urllib.error.HTTPError as e:
            status, where, body, cache = e.code, e.headers["Location"], b"", None
        if needs_setup:
            assert (status, where) == (302, "/setup.html")
        else:
            assert status == 200 and b"page-continue" in body and cache == "no-store"
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_log_and_thumbnails_move_out_of_the_reports_once(tmp_path, monkeypatch):
    from skyward.launcher import server_data

    reports, local = tmp_path / "reports", tmp_path / "local"
    (reports / "thumbs").mkdir(parents=True)
    (reports / "thumbs" / "a_360.jpg").write_bytes(b"jpg")
    (reports / "launcher.log").write_text("old\n", encoding="utf-8")
    (reports / "Playthrough Log.md").write_text("mine", encoding="utf-8")
    monkeypatch.setattr(server_data.sr, "OUT_DIR", str(reports))
    monkeypatch.setattr(server_data, "LOG", str(local / "launcher.log"))
    monkeypatch.setattr(server_data, "THUMBS", str(local / "thumbs"))

    server_data.move_caches()
    assert (local / "launcher.log").read_text(encoding="utf-8") == "old\n"
    assert (local / "thumbs" / "a_360.jpg").exists() and not (reports / "thumbs").exists()
    assert (reports / "Playthrough Log.md").exists()  # the player's records stay

    (reports / "launcher.log").write_text("newer\n", encoding="utf-8")
    server_data.move_caches()  # one already there wins
    assert (local / "launcher.log").read_text(encoding="utf-8") == "old\n"


def test_a_save_with_no_real_time_keeps_the_other_sessions_screenshots():
    from skyward.launcher import server_data

    blank = {"saved": "1601-01-01T00:00:00", "playtime": 60}  # what a save without a time reads as
    real = {"saved": "2026-12-01T20:00:00", "playtime": 7200}
    t = server_data.as_local(real["saved"]).replace(tzinfo=None)
    shots = [(t - datetime.timedelta(minutes=10), "during.jpg")]
    assert server_data.local_time(blank).startswith("1601-01-01")
    assert server_data.session_shots([[blank], [real]], shots) == [[], ["during.jpg"]]


def test_a_busy_server_still_takes_every_file_of_the_page():
    """The window asks for its ~30 files at once; none may be turned away before the server gets to them."""
    srv = api.Server(("127.0.0.1", 0), api.Handler)  # not serving yet: as when it is busy starting up
    port = srv.server_address[1]
    socks = []
    try:
        for _ in range(40):
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            socks.append(s)
            s.sendall(b"GET / HTTP/1.0\r\n\r\n")
    finally:
        for s in socks:
            s.close()
        srv.server_close()
    assert len(socks) == 40


class FakeEdge:
    pid = 4242

    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


@pytest.fixture
def no_real_windows(monkeypatch):
    """Record what show_window would open, without touching the desktop."""
    opened = []
    monkeypatch.setattr(desktop, "open_window", lambda url: opened.append(url) or FakeEdge())
    monkeypatch.setattr(desktop, "find_window", lambda pid: None)
    monkeypatch.setattr(desktop, "edge_proc", [None])
    return opened


def test_a_second_start_opens_a_window_only_when_there_is_none(no_real_windows, monkeypatch):
    opened = no_real_windows
    monkeypatch.setattr(sys, "argv", ["server"])
    assert desktop.show_window("http://127.0.0.1:1/") is True
    assert opened == ["http://127.0.0.1:1/"]
    assert isinstance(desktop.edge_proc[0], FakeEdge)  # now ours: the next start brings it forward


def test_a_second_start_never_opens_a_window_on_a_test_server(no_real_windows, monkeypatch):
    opened = no_real_windows
    monkeypatch.setattr(sys, "argv", ["server", "--no-window"])
    assert desktop.show_window("http://127.0.0.1:1/") is False
    assert opened == []


def test_the_show_route_answers_whether_there_is_a_window(no_real_windows, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["server", "--no-window"])
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/show" % port, data=b"{}")
        with urllib.request.urlopen(req, timeout=5) as r:
            answer = json.load(r)
    finally:
        srv.shutdown()
        srv.server_close()
    assert answer == {"ok": True, "shown": False}


def test_finding_a_window_reads_the_desktop_without_changing_it():
    assert desktop.find_window(os.getpid()) is None  # the tests have no window of their own


def test_a_second_launcher_cannot_take_the_same_port():
    """How a second start knows one is running: binding fails. Windows lets SO_REUSEADDR sockets share a port."""
    first = api.Server(("127.0.0.1", 0), api.Handler)
    port = first.server_address[1]
    try:
        with pytest.raises(OSError):
            api.Server(("127.0.0.1", port), api.Handler).server_close()
    finally:
        first.server_close()


def test_a_restart_gets_the_port_back_once_the_old_server_has_gone(monkeypatch):
    """The setup's restart: the new server binds as soon as the old one, which has just served the page, closes."""
    first = api.Server(("127.0.0.1", 0), api.Handler)
    port = first.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    urllib.request.urlopen("http://127.0.0.1:%d/api/running" % port, timeout=5).read()
    first.shutdown()
    first.server_close()
    api.Server(("127.0.0.1", port), api.Handler).server_close()


def test_a_test_run_keeps_its_own_log():
    assert os.path.basename(server_data.LOG) == "launcher.dry.log"  # conftest runs these as --dry-launch


def test_the_page_asking_for_the_state_lets_the_heavy_work_start(monkeypatch):
    """The game-file read waits for this: until then the page is still fetching its own files."""
    monkeypatch.setattr(appstate, "page_ready", threading.Event())
    srv = api.Server(("127.0.0.1", 0), api.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(api, "PORT", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/api/settings" % port, timeout=5).read()
        assert not appstate.page_ready.is_set()
        urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port, timeout=5).read()
        assert appstate.page_ready.is_set()
    finally:
        srv.shutdown()
        srv.server_close()
