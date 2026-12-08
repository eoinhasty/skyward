"""The server's side of the Skyward app (src-tauri): with --shell it asks the app for the window through lines on
stdout instead of opening Edge."""

import io
import os
import re

import pytest

from skyward import __version__
from skyward.launcher import desktop

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def shell(monkeypatch, capsys):
    """Shell mode, its lines read through capsys; never a real window."""
    monkeypatch.setattr(desktop, "SHELL", True)
    monkeypatch.setattr(desktop, "app_gone", desktop.threading.Event())
    monkeypatch.setattr(desktop, "edge_proc", [None])
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **kw: pytest.fail("Edge started in shell mode"))
    return capsys


def lines(capsys):
    return capsys.readouterr().out.splitlines()


def test_open_asks_the_app(shell):
    w = desktop.open_window("http://127.0.0.1:47399/#recap")
    assert lines(shell) == ["skyward: open http://127.0.0.1:47399/#recap"]
    assert w.poll() is None


def test_closing_hides_the_apps_window(shell):
    desktop.edge_proc[0] = desktop.open_window("http://127.0.0.1:47399/")
    desktop.close_window()
    assert lines(shell) == ["skyward: open http://127.0.0.1:47399/", "skyward: hide"]
    assert desktop.edge_proc[0] is None


def test_show_asks_the_app_and_counts_the_window_open(shell):
    assert desktop.show_window("http://127.0.0.1:47399/") is True
    assert lines(shell) == ["skyward: show"]
    assert desktop.edge_proc[0].poll() is None


def test_no_window_once_the_app_has_ended(shell):
    w = desktop.open_window("http://127.0.0.1:47399/")
    desktop.app_gone.set()
    assert w.poll() == 0
    assert desktop.windowed() is False
    assert desktop.show_window("http://127.0.0.1:47399/") is False


def test_hidden_app_still_has_a_window(shell, monkeypatch):
    """The app's --hidden test runs pass --no-window (no dialogs), but the page still loads in its window."""
    monkeypatch.setattr(desktop.sys, "argv", ["x", "--shell", "--no-window"])
    assert desktop.windowed() is True


def test_watch_app_notices_stdin_closing(shell, monkeypatch):
    monkeypatch.setattr(desktop.sys, "stdin", io.StringIO("anything\n"))
    monkeypatch.setattr(desktop, "log", lambda *a: None)
    desktop.watch_app()
    assert desktop.app_gone.is_set()


def test_without_the_app_a_test_server_has_no_window(monkeypatch):
    monkeypatch.setattr(desktop, "SHELL", False)
    monkeypatch.setattr(desktop.sys, "argv", ["x", "--no-window"])
    assert desktop.windowed() is False


def test_app_version_matches():
    with open(os.path.join(ROOT, "src-tauri", "Cargo.toml"), encoding="utf-8") as f:
        assert re.search(r'^version = "([^"]+)"', f.read(), re.M).group(1) == __version__
