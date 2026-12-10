"""The Atlas map without xLODGen: the game's own terrain tiles and marker art."""

import io

import numpy as np
from PIL import Image

from skyward.launcher import build_assets, swf_shapes


def test_marker_names_from_both_schemes_meet():
    key = build_assets.marker_key
    assert key("Nordic Ruin") == key("NordicRuinMarker") == key("NordicRuinMarkerUndiscovered")
    assert key("WhiterunCapital") == key("WhiterunCapitolMarker")
    assert key("MarkathCastle") == key("MarkarthCastleMarker")
    assert key("Docs") == key("DocksMarker")
    assert key("Grove_Clearing") == key("GroveMarker")
    assert key("Dragon Lairs") == key("DragonlairMarkerUndiscovered")
    assert key("Orc Stonghold") == key("OrcStrongholdMarker")
    assert key("DLC02_CastleKarstaag") == key("DLC02CastleKarstaagMarker")
    assert key("Grove_Clearing") != key("ClearingMarker")


def test_every_marker_type_has_a_key_of_its_own():
    keys = {build_assets.marker_key(s) for t, s in build_assets.MARKER_SYMBOLS.items() if t not in (0, 11)}
    assert len(keys) == len(build_assets.MARKER_SYMBOLS) - 2


def test_relief_tilts_away_from_the_rise():
    rows, cols = np.mgrid[0:8, 0:8].astype(np.float32)
    east = build_assets.relief(cols * 64.0)  # rising to the east
    assert (east[..., 0] < 0).all() and (east[..., 1] > 0).all() and abs(east[..., 2]).max() < 1e-6
    north = build_assets.relief((7 - rows) * 64.0)  # rising to the north (row 0 is the north edge)
    assert (north[..., 2] < 0).all() and abs(north[..., 0]).max() < 1e-6
    assert np.allclose(np.linalg.norm(east, axis=-1), 1)


def tile(colour):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), colour).save(buf, "PNG")
    return buf.getvalue()


class FakeBsa:
    def __init__(self, files):
        self.files = files

    def read(self, key):
        return self.files[key]


def test_terrain_tiles_prefer_loose_files_then_archives(monkeypatch, tmp_path):
    rel = "textures/terrain/tamriel/tamriel.32.0.0.dds"
    packed = FakeBsa({rel.replace("/", "\\"): tile((0, 0, 255))})
    monkeypatch.setattr(build_assets.skydata, "bsas", lambda: [packed])
    monkeypatch.setattr(build_assets.skydata, "find", lambda r: None)
    assert build_assets.terrain_tile(rel).convert("RGB").getpixel((0, 0)) == (0, 0, 255)

    loose = tmp_path / "loose.png"
    loose.write_bytes(tile((255, 0, 0)))
    monkeypatch.setattr(build_assets.skydata, "find", lambda r: str(loose))
    assert build_assets.terrain_tile(rel).convert("RGB").getpixel((0, 0)) == (255, 0, 0)

    monkeypatch.setattr(build_assets.skydata, "bsas", lambda: [])
    monkeypatch.setattr(build_assets.skydata, "find", lambda r: None)
    assert build_assets.terrain_tile(rel) is None


def square(half):
    pts = [(-half, -half), (half, -half), (half, half), (-half, half), (-half, -half)]
    return [[(a, None, b) for a, b in zip(pts[:-1], pts[1:], strict=True)]]


class FakeSwf:
    def __init__(self, shapes, sprites):
        self.shapes, self.sprites = shapes, sprites


def test_invisible_click_areas_are_left_out_of_the_bounds():
    icon = {"fills": [(("solid", (188, 190, 192, 255)), square(100))], "lines": []}
    click = {"fills": [(("solid", (0, 255, 0, 0)), square(350))], "lines": []}
    swf = FakeSwf({1: icon, 2: click}, {3: [(1, None, None), (2, None, None)]})
    assert swf_shapes.bounds(swf, 3) == [-100, -100, 100, 100]
