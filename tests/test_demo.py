"""Demo mode (demo.py): a complete state for every page, and its own pictures for every game file a page asks for."""

import json
import os
import re

from skyward.launcher import appstate, demo

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skyward", "launcher")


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
