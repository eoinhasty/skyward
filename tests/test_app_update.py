"""The newer-Skyward notice: comparing versions, the cached answer, and never asking when it mustn't."""

import time

import pytest

from skyward import paths
from skyward.launcher import app_update, appstate

URL = "https://github.com/someone/skyward/releases/tag/v9.0.0"


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """The cache in a temporary folder, a repository set, no test-run flag, and a fetch that records its calls."""
    calls = []
    monkeypatch.setattr(app_update, "CACHE", str(tmp_path / "release.json"))
    monkeypatch.setattr(paths, "DATA", str(tmp_path))
    monkeypatch.setattr(app_update, "REPO", "someone/skyward")
    monkeypatch.setattr(app_update.sys, "argv", ["skyward"])
    monkeypatch.setattr(app_update, "fetch", lambda: calls.append(1) or {"version": "v9.0.0", "url": URL})
    monkeypatch.setitem(appstate.state, "app_update", None)
    return tmp_path, calls


def test_version_tuple():
    assert app_update.version_tuple("v0.10.2") == (0, 10, 2)
    assert app_update.version_tuple("0.5.0") == (0, 5, 0)
    assert app_update.version_tuple("v1.0-beta") is None
    assert app_update.version_tuple(None) is None


def test_newer_only_for_a_later_github_release():
    assert app_update.newer({"version": "v0.10.0", "url": URL}, "0.9.1") == {"version": "0.10.0", "url": URL}
    assert app_update.newer({"version": "v0.5.0", "url": URL}, "0.5.0") is None
    assert app_update.newer({"version": "v0.4.0", "url": URL}, "0.5.0") is None
    assert app_update.newer({"version": "v9.0.0", "url": "https://example.com/x"}, "0.5.0") is None
    assert app_update.newer(None) is None


def test_asks_and_caches(cache):
    tmp, calls = cache
    app_update.check_later()
    for _ in range(100):  # the background thread
        if appstate.state["app_update"]:
            break
        time.sleep(0.02)
    assert calls == [1]
    assert appstate.state["app_update"] == {"version": "9.0.0", "url": URL}
    assert paths.read_json(app_update.CACHE)["release"]["version"] == "v9.0.0"


def test_fresh_cache_is_not_asked_again(cache):
    tmp, calls = cache
    paths.write_json(app_update.CACHE, {"at": time.time(), "release": {"version": "v9.0.0", "url": URL}})
    app_update.check_later()
    assert calls == []
    assert appstate.state["app_update"]["version"] == "9.0.0"


@pytest.mark.parametrize("how", ["off", "no repo", "test run", "demo"])
def test_never_asks_when_it_mustnt(cache, monkeypatch, how):
    tmp, calls = cache
    if how == "no repo":
        monkeypatch.setattr(app_update, "REPO", "")
    if how in ("test run", "demo"):
        monkeypatch.setattr(app_update.sys, "argv", ["skyward", "--dry-launch" if how == "test run" else "--demo"])
    app_update.check_later(enabled=how != "off")
    time.sleep(0.05)
    assert calls == []
    assert appstate.state["app_update"] is None
