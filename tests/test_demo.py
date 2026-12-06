"""Demo mode (demo.py): a complete state for every page; its own pictures for every game file a page asks for when
the game's are not built, and the player's own art (with invented progress on their map) when they are."""

import json
import os
import re

import pytest

from skyward.launcher import appstate, demo

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skyward", "launcher")


def _use_assets(monkeypatch, folder):
    monkeypatch.setattr(demo, "ASSETS", str(folder))
    monkeypatch.setattr(demo, "PLACES", str(folder / "game" / "map" / "places.json"))
    demo._state.cache_clear()
    demo.picture.cache_clear()


@pytest.fixture(autouse=True)
def island(tmp_path, monkeypatch):
    """No game art built (a fresh clone): the demo draws everything and maps its own island."""
    _use_assets(monkeypatch, tmp_path / "assets")
    yield
    demo._state.cache_clear()
    demo.picture.cache_clear()


@pytest.fixture
def own_art(tmp_path, monkeypatch):
    """Art built from the player's game, faked: a map with two places, one backdrop, one font."""
    from PIL import Image

    root = tmp_path / "built"
    (root / "game" / "map" / "markers").mkdir(parents=True)
    (root / "game" / "fonts").mkdir()
    (root / "bg").mkdir()
    (root / "game" / "map" / "tamriel.json").write_text(json.dumps(demo.MAP_META))
    Image.new("RGB", (8, 8)).save(root / "game" / "map" / "tamriel.jpg")
    (root / "game" / "map" / "markers" / "2.svg").write_text("<svg/>")
    (root / "game" / "fonts" / "books.ttf").write_bytes(b"font")
    Image.new("RGB", (320, 200), (200, 10, 10)).save(root / "bg" / "bg0.jpg")
    _use_assets(monkeypatch, root)
    atlas = {
        "markers": [
            {"name": "Oldtown", "type": 35, "group": "city", "x": 0, "y": 0, "hold": "North", "map": True,
             "found": True, "cleared": None, "new": False},
            {"name": "Deep Cave", "type": 4, "group": "cave", "x": 4096, "y": 0, "hold": "North", "map": True,
             "found": False, "cleared": None, "new": False},
        ],
        "grid": {"holds": ["North"], "x0": 0, "y1": 0, "rows": ["AA"]},
        "labels": {"North": [0, 0]},
    }  # fmt: skip
    demo.remember_places(atlas)
    return root


def test_state_has_every_key_the_pages_read():
    s = demo.state()
    wanted = {k for k in appstate.state if not k.startswith("_")} | {"priorities", "prewarm"}
    assert wanted <= set(s)
    assert s["busy"] is False and s["errors"] == []
    json.dumps(s)  # what /api/state sends


def test_state_is_a_fresh_copy():
    demo.state()["character"]["name"] = "changed"
    assert demo.state()["character"]["name"] != "changed"


def test_every_place_lies_in_its_region_on_the_map():
    a = demo.state()["atlas"]
    rows, holds = a["grid"]["rows"], a["grid"]["holds"]
    for m in a["markers"]:
        c = int(m["x"] / 4096 - a["grid"]["x0"])
        r = int(a["grid"]["y1"] + 1 - m["y"] / 4096)
        assert rows[r][c] == chr(65 + holds.index(m["hold"])), m["name"]


def test_state_route_and_game_files_are_answered_by_the_demo():
    code, body, kind = demo.get("/api/state")
    assert code == 200 and kind == "application/json" and json.loads(body)["character"]
    meta = json.loads(demo.get("/assets/game/map/tamriel.json")[1])
    assert meta["width"] == meta["cells_x"] * demo.CELL_PX
    assert demo.get("/assets/game/map/tamriel.jpg")[1][:2] == b"\xff\xd8"  # JPEG
    assert demo.get("/assets/emblem.png")[1][:4] == b"\x89PNG"
    assert demo.get("/assets/fog.png")[1][:4] == b"\x89PNG"
    assert demo.get("/api/thumb.png")[0] == 200


def test_every_backdrop_the_page_cycles_through_is_drawn():
    core = open(os.path.join(HERE, "js", "core.js"), encoding="utf-8").read()
    names = re.findall(r'"(bg\d+)"', re.search(r"const BGS = \[([^\]]*)\]", core).group(1))
    assert names
    for n in names:
        assert demo.get("/assets/bg/%s.jpg" % n)[0] == 200


def test_every_marker_on_the_map_has_a_picture():
    for m in demo.state()["atlas"]["markers"]:
        code, svg, kind = demo.get("/assets/game/map/markers/%d%s.svg" % (m["type"], "" if m["found"] else "u"))
        assert code == 200 and kind == "image/svg+xml" and svg.startswith(b"<svg")


def test_session_screenshots_are_served_and_others_refused():
    shots = [n for e in demo.state()["chronicle"] for n in e["shots"]]
    assert shots
    code, data, kind = demo.get("/api/shot?n=%s&w=360" % shots[0])
    assert code == 200 and kind == "image/jpeg" and data[:2] == b"\xff\xd8"
    assert demo.get("/api/shot?n=..%5Csecret.png&w=360")[0] == 404


def test_fonts_and_sounds_are_left_out():
    assert demo.get("/assets/game/fonts/books.ttf")[0] == 404
    assert demo.get("/assets/game/sfx/theme.ogg")[0] == 404


def test_the_page_itself_is_served_normally():
    for p in ("/", "/index.html", "/js/core.js", "/api/settings", "/assets/fonts/Cinzel.ttf"):
        assert demo.get(p) is None


def test_actions_that_touch_the_game_or_saves_do_nothing():
    for p in ("/api/launch", "/api/reload", "/api/backup", "/api/restore", "/api/open"):
        assert demo.post(p) is not None
    for p in ("/api/ping", "/api/quit", "/api/settings", "/api/hide"):
        assert demo.post(p) is None


# ------------------------------------------------------------------ with the player's own art
def test_remember_places_keeps_no_progress(own_art):
    kept = json.loads((own_art / "game" / "map" / "places.json").read_text())
    assert {"found", "cleared", "new"}.isdisjoint(kept["markers"][0])
    assert kept["grid"]["rows"] == ["AA"]


def test_remember_places_needs_a_built_map(tmp_path, monkeypatch):
    _use_assets(monkeypatch, tmp_path / "nothing")
    demo.remember_places({"markers": [], "grid": {"rows": []}})
    assert not os.path.exists(demo.PLACES)


def test_atlas_uses_the_players_map_with_invented_progress(own_art):
    a = demo.state()["atlas"]
    assert [m["name"] for m in a["markers"]] == ["Oldtown", "Deep Cave"]
    assert a["grid"]["holds"] == ["North"]
    assert demo.state()["character"]["location"] == "Oldtown"


def test_own_art_is_served_as_it_is(own_art):
    for p in ("/assets/game/map/tamriel.jpg", "/assets/game/map/markers/2.svg", "/assets/game/fonts/books.ttf",
              "/assets/bg/bg0.jpg"):  # fmt: skip
        assert demo.get(p) is None
    assert demo.get("/assets/bg/bg3.jpg")[0] == 200  # one not built: drawn
    assert demo.get("/assets/game/sfx/ok.ogg")[0] == 404


def test_screenshots_are_cut_from_the_players_backdrops(own_art):
    from io import BytesIO

    from PIL import Image

    im = Image.open(BytesIO(demo.get("/api/thumb.png")[1]))
    assert im.size == (640, 360) and im.getpixel((320, 180))[0] > 150  # the red backdrop


STORED_STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "state", "demo.json")


def test_the_demo_state_matches_its_stored_copy(monkeypatch, request):
    """/api/state in full, as the page receives it: any change to its shape or content shows up here. After a
    deliberate change, rewrite it with `pytest tests/test_demo.py --update-snapshots` and look over the diff."""
    import datetime
    import types

    class Frozen(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 3, 14, 18, 30, tzinfo=tz)

    monkeypatch.setattr(demo, "datetime", types.SimpleNamespace(**{**vars(datetime), "datetime": Frozen}))
    utc = datetime.UTC  # the same on every PC, whatever its time zone
    monkeypatch.setattr(
        demo, "_iso", lambda t, naive=False: (t if naive else t.replace(tzinfo=utc)).isoformat(timespec="minutes")
    )
    demo._state.cache_clear()
    state = json.loads(demo.get("/api/state")[1])

    if request.config.getoption("--update-snapshots"):
        os.makedirs(os.path.dirname(STORED_STATE), exist_ok=True)
        with open(STORED_STATE, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    with open(STORED_STATE, encoding="utf-8") as f:
        assert state == json.load(f)


def test_a_map_without_places_falls_back_to_the_island(own_art):
    os.remove(demo.PLACES)
    demo._state.cache_clear()
    assert demo.state()["atlas"]["grid"]["holds"] == demo.REGIONS
    assert demo.get("/assets/game/map/tamriel.jpg")[0] == 200  # the island's map, not the player's
