r"""Extract the launcher's game assets from your own Skyrim install: interface fonts, UI sounds and the menu music.

Run:  python -m skyward.launcher.build_assets        (needs fontTools and ffmpeg; about 20 s)
Writes %LOCALAPPDATA%\Skyward\assets (game\fonts\*.ttf, game\sfx\*.ogg, the map, bg\). These come from your copy of the game and are for this
launcher on this PC only - don't share them.

Fonts live in Interface\fonts_en.swf as Flash DefineFont3 glyph outlines (quadratic curves, 20480 units per em,
y pointing down). They are rebuilt here as TrueType fonts with fontTools; contour direction is normalized from
nesting depth (outer clockwise, holes counter-clockwise) because Flash fills don't care about winding."""

import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

from ..paths import ASSETS, GAME_DATA
from ..saves import skydata

OUT = os.path.join(ASSETS, "game")
FONTS = {  # SWF font name (as in DefineFontName) -> (css family, weight, file)
    "Futura Condensed Light": ("Skyrim Futura", 300, "futura-light.ttf"),
    "Futura Condensed Medium": ("Skyrim Futura", 500, "futura-medium.ttf"),
    "Futura Condensed Bold": ("Skyrim Futura", 700, "futura-bold.ttf"),
    "SkyrimBooks_Gaelic": ("Skyrim Books", 400, "books.ttf"),
    "SkyrimBooks_Handwritten_Bold": ("Skyrim Handwritten", 400, "handwritten.ttf"),
}
SOUNDS = {  # output name -> path in Skyrim - Sounds.bsa
    "focus1": r"sound\fx\ui\focus\ui_menu_focus_02.wav",
    "focus2": r"sound\fx\ui\focus\ui_menu_focus_04.wav",
    "focus3": r"sound\fx\ui\focus\ui_menu_focus_05.wav",
    "focus4": r"sound\fx\ui\focus\ui_menu_focus_06.wav",
    "ok": r"sound\fx\ui\ui_menu_ok.wav",
    "cancel": r"sound\fx\ui\ui_menu_cancel.wav",
    "prevnext": r"sound\fx\ui\ui_menu_prevnext.wav",
    "book_open": r"sound\fx\ui\journal\open\ui_inventory_open_01.wav",
    "book_close": r"sound\fx\ui\journal\close\ui_inventory_close_01.wav",
    "quest_focus": r"sound\fx\ui\ui_quest_active.wav",
    "skills_enter": r"sound\fx\ui\skills\transition\up\ui_skills_transitionup_01.wav",
    "skills_focus1": r"sound\fx\ui\skills\focus\ui_skills_focus_01.wav",
    "skills_focus2": r"sound\fx\ui\skills\focus\ui_skills_focus_02.wav",
    "skills_focus3": r"sound\fx\ui\skills\focus\ui_skills_focus_03.wav",
    "start": r"sound\fx\ui\ui_startnewgame.wav",
    "levelup": r"sound\fx\ui\ui_levelup.wav",
    "theme": r"music\special\mus_maintheme.xwm",
}


# ------------------------------------------------------------------------------------------- swf
class Bits:
    def __init__(self, b, o):
        self.b, self.pos = b, o * 8

    def ub(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.b[self.pos >> 3] >> (7 - (self.pos & 7))) & 1)
            self.pos += 1
        return v

    def sb(self, n):
        v = self.ub(n)
        return v - (1 << n) if n and v & (1 << (n - 1)) else v


def swf_tags(data):
    body = zlib.decompress(data[8:]) if data[:3] == b"CWS" else data[8:]
    nbits = body[0] >> 3
    o = (5 + 4 * nbits + 7) // 8 + 4
    while o < len(body):
        code_len = struct.unpack_from("<H", body, o)[0]
        o += 2
        tag, ln = code_len >> 6, code_len & 0x3F
        if ln == 0x3F:
            ln = struct.unpack_from("<I", body, o)[0]
            o += 4
        yield tag, body[o : o + ln]
        if tag == 0:
            return
        o += ln


def glyph_contours(b, start):
    """One SHAPE -> list of contours, each [(x, y) on-curve start, then ('L', pt) | ('Q', ctrl, pt) ...]."""
    bits = Bits(b, start)
    nfill, nline = bits.ub(4), bits.ub(4)
    x = y = 0
    contours, cur = [], None
    while True:
        if bits.ub(1) == 0:  # style change / end
            flags = bits.ub(5)
            if flags == 0:
                break
            if flags & 0x01:  # move to
                n = bits.ub(5)
                x, y = bits.sb(n), bits.sb(n)
                cur = [(x, y)]
                contours.append(cur)
            if flags & 0x02:
                bits.ub(nfill)
            if flags & 0x04:
                bits.ub(nfill)
            if flags & 0x08:
                bits.ub(nline)
        else:
            if cur is None:
                cur = [(x, y)]
                contours.append(cur)
            if bits.ub(1):  # straight
                n = bits.ub(4) + 2
                if bits.ub(1):
                    x += bits.sb(n)
                    y += bits.sb(n)
                elif bits.ub(1):
                    y += bits.sb(n)
                else:
                    x += bits.sb(n)
                cur.append(("L", (x, y)))
            else:
                n = bits.ub(4) + 2
                cx, cy = x + bits.sb(n), y + bits.sb(n)
                x, y = cx + bits.sb(n), cy + bits.sb(n)
                cur.append(("Q", (cx, cy), (x, y)))
    return [c for c in contours if len(c) > 2]


def define_font3(b):
    fid, flags, _lang, nlen = struct.unpack_from("<HBBB", b, 0)
    name = b[5 : 5 + nlen].rstrip(b"\0").decode("latin1")
    o = 5 + nlen
    n = struct.unpack_from("<H", b, o)[0]
    o += 2
    wide = flags & 0x08
    table = o
    fmt, size = ("<I", 4) if wide else ("<H", 2)
    offsets = [struct.unpack_from(fmt, b, table + i * size)[0] for i in range(n)]
    code_off = struct.unpack_from(fmt, b, table + n * size)[0]
    glyphs = [glyph_contours(b, table + off) for off in offsets]
    co = table + code_off
    codes = [struct.unpack_from("<H", b, co + i * 2)[0] for i in range(n)]
    o = co + 2 * n
    layout = None
    if flags & 0x80:
        ascent, descent, leading = struct.unpack_from("<HHh", b, o)
        o += 6
        adv = [struct.unpack_from("<h", b, o + i * 2)[0] for i in range(n)]
        layout = (ascent, descent, leading, adv)
    return fid, name, glyphs, codes, layout


# ------------------------------------------------------------------------------------------- ttf
def flatten(c):
    pts = [c[0]]
    for seg in c[1:]:
        if seg[0] == "Q":
            pts.append(seg[1])
        pts.append(seg[-1])
    return pts


def area(pts):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1], strict=True)) / 2


def inside(pt, poly):
    x, y, hit = pt[0], pt[1], False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1], strict=True):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / ((y1 - y0) or 1e-9) + x0:
            hit = not hit
    return hit


def reverse(c):
    start = c[-1][-1]
    _segs, _prev = [], c[0]
    points = [c[0]] + [s[-1] for s in c[1:]]
    out = [start]
    for i in range(len(c) - 1, 0, -1):
        seg = c[i]
        to = points[i - 1]
        out.append(("Q", seg[1], to) if seg[0] == "Q" else ("L", to))
    return out


def build_ttf(name, glyphs, codes, layout, path, family, weight):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    S = 1 / 20.0  # 20480 -> 1024 units per em
    ascent, descent, _lead, adv = layout
    order = [".notdef"] + ["g%d" % i for i in range(len(glyphs))]
    cmap, glyf, metrics = {}, {}, {}
    pen = TTGlyphPen(None)
    glyf[".notdef"] = pen.glyph()
    metrics[".notdef"] = (512, 0)
    for i, (contours, code) in enumerate(zip(glyphs, codes, strict=True)):
        gname = "g%d" % i
        if code:
            cmap[code] = gname
        # y down -> y up
        cs = [
            [(c[0][0] * S, -c[0][1] * S)] + [(s[0],) + tuple((q[0] * S, -q[1] * S) for q in s[1:]) for s in c[1:]]
            for c in contours
        ]
        flat = [flatten(c) for c in cs]
        fixed = []
        for k, c in enumerate(cs):
            depth = sum(1 for j, other in enumerate(flat) if j != k and inside(flat[k][0], other))
            clockwise = area(flat[k]) < 0
            want_cw = depth % 2 == 0
            fixed.append(c if clockwise == want_cw else reverse(c))
        pen = TTGlyphPen(None)
        for c in fixed:
            pen.moveTo(tuple(round(v) for v in c[0]))
            for s in c[1:]:
                if s[0] == "L":
                    pen.lineTo(tuple(round(v) for v in s[1]))
                else:
                    pen.qCurveTo(tuple(round(v) for v in s[1]), tuple(round(v) for v in s[2]))
            pen.closePath()
        glyf[gname] = pen.glyph()
        metrics[gname] = (max(0, round(adv[i] * S)), 0)
    fb = FontBuilder(1024, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyf)
    for g in order:
        gl = glyf[g]
        gl.recalcBounds(fb.font["glyf"])
        metrics[g] = (metrics[g][0], getattr(gl, "xMin", 0))
    fb.setupHorizontalMetrics(metrics)
    asc, desc = round(ascent * S), round(descent * S)
    fb.setupHorizontalHeader(ascent=asc, descent=-desc)
    fb.setupNameTable({"familyName": family + " " + name, "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=-desc, usWinAscent=asc, usWinDescent=desc, usWeightClass=weight)
    fb.setupPost()
    fb.save(path)


# ------------------------------------------------------------------------------------------- main
def main():
    os.makedirs(os.path.join(OUT, "fonts"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "sfx"), exist_ok=True)
    itf = skydata.BSA(os.path.join(GAME_DATA, "Skyrim - Interface.bsa"))
    tags = list(swf_tags(itf.read("interface\\fonts_en.swf")))
    fonts, names = {}, {}
    for tag, b in tags:
        if tag == 75:
            f = define_font3(b)
            fonts[f[0]] = f
        elif tag == 88:
            fid = struct.unpack_from("<H", b, 0)[0]
            names[b[2:].split(b"\0")[0].decode("latin1")] = fid
    for full, (family, weight, fname) in FONTS.items():
        fid = names.get(full)
        if fid is None or fid not in fonts:
            print("font not found:", full)
            continue
        _id, name, glyphs, codes, layout = fonts[fid]
        build_ttf(full, glyphs, codes, layout, os.path.join(OUT, "fonts", fname), family, weight)
        print("font  %-30s %3d glyphs -> %s" % (full, len(glyphs), fname))
    sounds()
    backgrounds()
    world_map()
    map_markers()
    emblem()


LOGO = ("meshes\\interface\\logo\\logo.nif", "meshes\\interface\\logo\\logo01ae.nif")  # the main menu's 3D logo
EMBLEM_INK = (233, 229, 218)  # the page's parchment white


def game_file(rel):
    """A file's bytes from the archives or loose files the game would load, or None."""
    for bsa in skydata.bsas():
        if rel in bsa.files:
            return bsa.read(rel)
    loose = skydata.find(rel.replace("\\", "/"))
    if loose:
        with open(loose, "rb") as f:
            return f.read()
    return None


def emblem(height=512):
    """The dragon emblem: the main menu's 3D logo seen from the front, in one flat colour -> assets/emblem.png."""
    from . import nif_shapes

    for rel in LOGO:
        data = game_file(rel)
        if data is None:
            continue
        try:
            tris = nif_shapes.triangles(data)
        except (ValueError, struct.error) as e:
            print("emblem  %s: %s" % (rel, e))
            continue
        if tris:
            os.makedirs(ASSETS, exist_ok=True)
            nif_shapes.front_view(tris, height, EMBLEM_INK).save(os.path.join(ASSETS, "emblem.png"))
            print("emblem  %d triangles -> emblem.png" % len(tris))
            return
    print("emblem  no logo model found (a plain emblem is drawn instead)")


# How loud each UI sound's loudest moment is made (momentary loudness, LUFS), by role: hover ticks soft, clicks
# medium, the big moments (Continue, the skills opening) loudest. A sound's peak decides nothing here: some
# are one sharp click with a faint tail, and levelling by peak left those too quiet to hear.
LOUDNESS = {"focus": -28.0, "skills_focus": -28.0, "quest_focus": -28.0, "skills_enter": -17.0, "start": -17.0}
LOUDNESS_DEFAULT = -21.0
PEAK_CEILING = -1.0  # dBTP: no sound is raised so far that it clips
SHORT_PEAK = -9.0  # dBFS for a sound too short to measure loudness on (under 0.4 s): the page-turn tick


def loudness(ffmpeg, src):
    """(loudest momentary loudness in LUFS or None if too short to measure, true peak in dBTP) of a sound."""
    out = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            src,
            "-af",
            "ebur128=peak=true:metadata=1,ametadata=print:key=lavfi.r128.M",
        ]
        + ["-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    moments = [float(m) for m in re.findall(r"lavfi\.r128\.M=(-?[\d.]+)", out)]
    loudest = max(moments, default=-120.0)
    peaks = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", out)
    return (loudest if loudest > -70 else None), (float(peaks[-1]) if peaks else 0.0)


def sound_gain(name, loudest, peak):
    """dB to add to a UI sound: up or down to its role's loudness, never past the peak ceiling."""
    role = re.sub(r"\d+$", "", name)
    if loudest is None:
        return SHORT_PEAK - peak
    return min(LOUDNESS.get(role, LOUDNESS_DEFAULT) - loudest, PEAK_CEILING - peak)


def sounds():
    """UI sounds levelled by loudness per role (sound_gain) and the theme loudness-normalized, so the volumes
    the page asks for mean the same thing for every file."""
    snd = skydata.BSA(os.path.join(GAME_DATA, "Skyrim - Sounds.bsa"))
    ffmpeg = shutil.which("ffmpeg")
    tmp = tempfile.mkdtemp()
    for out, rel in SOUNDS.items():
        src = os.path.join(tmp, out + os.path.splitext(rel)[1])
        with open(src, "wb") as f:
            f.write(snd.read(rel))
        dst = os.path.join(OUT, "sfx", out + ".ogg")
        if out == "theme":
            filt = "loudnorm=I=-23:TP=-3:LRA=14"
        else:
            filt = "volume=%.1fdB" % sound_gain(out, *loudness(ffmpeg, src))
        args = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-i",
            src,
            "-af",
            filt,
            "-c:a",
            "libvorbis",
            "-q:a",
            "5" if out == "theme" else "4",
            dst,
        ]
        r = subprocess.run(args, capture_output=True, text=True)
        print("sound %-14s %-22s %s" % (out, filt, "ok" if r.returncode == 0 else "FAILED " + r.stderr.strip()[:200]))
    shutil.rmtree(tmp, ignore_errors=True)


BACKGROUNDS = (0, 3, 4, 13, 16, 39, 270, 271)  # your own ScreenShotN.png landscapes from the game folder
BG_MEAN = 58  # target mean luminance (0-255) before the page's own dimming


def backgrounds():
    """Crop the HUD off your landscape screenshots and grade them alike: darker, cooler, less saturated,
    highlights pulled down hardest (bright skies were what made the menu look busy)."""
    from PIL import Image, ImageEnhance, ImageStat

    game = os.path.dirname(GAME_DATA)
    dst_dir = os.path.join(ASSETS, "bg")
    os.makedirs(dst_dir, exist_ok=True)
    for n in BACKGROUNDS:
        src = os.path.join(game, "ScreenShot%d.png" % n)
        if not os.path.exists(src):
            print("background ScreenShot%d.png missing" % n)
            continue
        im = Image.open(src).convert("RGB")
        w, h = im.size
        im = im.crop((0, int(h * 0.075), w, int(h * 0.90)))  # compass on top, stat bars below
        im.thumbnail((1920, 1920))
        im = ImageEnhance.Color(im).enhance(0.62)
        mean = ImageStat.Stat(im.convert("L")).mean[0]
        gamma = max(1.0, min(2.2, 1.0 + (mean - BG_MEAN) / 70.0))  # brighter shots get a stronger curve
        lut = [round(255 * (i / 255) ** gamma) for i in range(256)]
        im = im.point(lut * 3)
        scale = BG_MEAN / max(1.0, ImageStat.Stat(im.convert("L")).mean[0])
        im = ImageEnhance.Brightness(im).enhance(min(1.0, scale))
        r, g, b = im.split()  # cool it: a little out of red, a little into blue
        im = Image.merge("RGB", (r.point(lambda v: v * 0.93), g, b.point(lambda v: min(255, v * 1.06 + 3))))
        im.save(os.path.join(dst_dir, "bg%d.jpg" % n), quality=86, optimize=True)
        print(
            "background bg%-4d mean %3.0f -> %3.0f (gamma %.2f)"
            % (n, mean, ImageStat.Stat(im.convert("L")).mean[0], gamma)
        )


MAP_TILE_CELLS = 32  # LOD level 32: each terrain tile covers 32 x 32 cells
MAP_CELLS = (-64, 63)  # the 4 x 4 tiles that cover Skyrim (cells -64 .. 63 on both axes)
MAP_PX_PER_CELL = 32  # the tiles' own resolution (1024 px per 32 cells): no resampling
MAP_MARGIN = 2  # cells trimmed inside the worldspace's bounds (the blocky edge beyond the mountains)
WATER_RGB = (17, 25, 34)
MAP_TILE_MEAN = 59  # mean brightness of xLODGen's LOD32 tiles, which the map's grading was tuned on


def tamriel_record():
    p = skydata.Plugin("Skyrim.esm")
    for fid, _f, subs in p.records("WRLD"):
        if skydata.edid(subs) == "Tamriel":
            return p, fid, subs
    return p, None, {}


def land_and_water(p, world, x0, y1, nx, ny, default_land, default_water):
    """Terrain height and water level per vertex (32 per cell), north row first, from Skyrim.esm's LAND/CELL."""
    import numpy as np

    n = MAP_PX_PER_CELL
    height = np.full((ny * n, nx * n), default_land, dtype=np.float32)
    water = np.full((ny * n, nx * n), default_water, dtype=np.float32)
    grid = {}
    for fid, (t, o) in p.index().items():
        if t != "CELL" or p.cell_world(fid) != world:
            continue
        _fl, subs = p._parse(o)
        if "XCLC" not in subs:
            continue
        cx, cy = struct.unpack_from("<ii", subs["XCLC"][0])
        if not (x0 <= cx < x0 + nx and y1 - ny < cy <= y1):
            continue
        level = default_water
        if "XCLW" in subs:
            raw = subs["XCLW"][0][:4]
            level = struct.unpack_from("<f", raw)[0]
            if raw == b"\xff\xff\x7f\x7f":  # FLT_MAX: the worldspace's default sea level (most cells)
                level = default_water
            elif not (-1e6 < level < 1e6):  # 0x4F7FFFC9 and other huge values: no water in this cell
                level = -1e9
        grid[fid] = (cx, cy)
        px, py = (cx - x0) * n, (y1 - cy) * n
        water[py : py + n, px : px + n] = level
    for fid, (t, o) in p.index().items():
        if t != "LAND":
            continue
        cell = p.parent_cell(fid)
        if cell not in grid:
            continue
        _fl, subs = p._parse(o)
        v = subs.get("VHGT", [None])[0]
        if not v or len(v) < 4 + 33 * 33:
            continue
        offset = struct.unpack_from("<f", v)[0]
        g = np.frombuffer(v[4 : 4 + 33 * 33], dtype=np.int8).reshape(33, 33).astype(np.float32)
        # each row starts from the previous row's first vertex; along a row the gradients add up
        h = np.cumsum(g[:, :1], axis=0) + np.concatenate(
            [np.zeros((33, 1), np.float32), np.cumsum(g[:, 1:], axis=1)], axis=1
        )
        h = (h + offset) * 8.0  # row 0 = south edge
        cx, cy = grid[cell]
        px, py = (cx - x0) * n, (y1 - cy) * n
        height[py : py + n, px : px + n] = h[1:, :n][::-1]  # north row first
    return height, water


def terrain_tile(rel):
    """A terrain LOD texture as a PIL image, or None: a loose file first (xLODGen output, which wins in game
    too), else from the archives (a mod's packed LOD, or the game's own in Skyrim - Textures7.bsa)."""
    from PIL import Image

    loose = skydata.find(rel)
    if loose:
        return Image.open(loose)
    key = rel.replace("/", "\\")
    for bsa in skydata.bsas():
        if key in bsa.files:
            return Image.open(io.BytesIO(bsa.read(key)))
    return None


def relief(height):
    """Terrain normals (R = east, G = up, B = north, as in the LOD normal maps) from a north-first height grid
    with 32 vertices per cell: sharp hill shading where the game's own LOD tiles are too small to give it."""
    import numpy as np

    step = 4096.0 / MAP_PX_PER_CELL
    east = np.gradient(height, axis=1) / step
    north = -np.gradient(height, axis=0) / step  # rows run north to south
    nrm = np.stack([-east, np.ones_like(height), -north], axis=-1)
    return nrm / np.linalg.norm(nrm, axis=-1, keepdims=True)


def world_map():
    """Top-down map of Skyrim from the terrain LOD (LOD32 is what the in-game map is made of): xLODGen's when
    present, else the game's own smaller tiles, then shaded from Skyrim.esm's heights. Lit from the north-west,
    with the sea and lakes drawn in from Skyrim.esm's heights and water levels, cropped to the worldspace's
    bounds. -> assets/game/map/tamriel.jpg + .json"""
    import json

    import numpy as np
    from PIL import Image, ImageStat

    lo, hi = MAP_CELLS
    n = MAP_PX_PER_CELL
    p, world, wrld = tamriel_record()
    if world is None:
        print("map   Tamriel worldspace not found")
        return
    # bounds of the worldspace (object bounds, in units) -> cells, trimmed a little
    bx0, by0 = struct.unpack_from("<ff", wrld["NAM0"][0])
    bx1, by1 = struct.unpack_from("<ff", wrld["NAM9"][0])
    x0 = max(lo, int(bx0 // 4096) + MAP_MARGIN)
    x1 = min(hi, int(bx1 // 4096) - MAP_MARGIN)
    y0 = max(lo, int(by0 // 4096) + MAP_MARGIN)
    y1 = min(hi, int(by1 // 4096) - MAP_MARGIN)
    nx, ny = x1 - x0 + 1, y1 - y0 + 1
    default_land, default_water = struct.unpack_from("<ff", wrld["DNAM"][0])

    span = hi - lo + 1
    colour = Image.new("RGB", (span * n, span * n))
    normal = Image.new("RGB", (span * n, span * n), (127, 255, 127))
    found, smallest = 0, None
    size = (MAP_TILE_CELLS * n,) * 2
    for tx in range(lo, hi + 1, MAP_TILE_CELLS):
        for ty in range(lo, hi + 1, MAP_TILE_CELLS):
            tile = terrain_tile("textures/terrain/tamriel/tamriel.32.%d.%d.dds" % (tx, ty))
            if tile is None:
                continue
            smallest = min(smallest or tile.size[0], tile.size[0])
            at = ((tx - lo) * n, (hi + 1 - (ty + MAP_TILE_CELLS)) * n)  # top = north
            colour.paste(tile.convert("RGB").resize(size, Image.BICUBIC), at)
            ntile = terrain_tile("textures/terrain/tamriel/tamriel.32.%d.%d_n.dds" % (tx, ty))
            if ntile is not None:
                normal.paste(ntile.convert("RGB").resize(size), at)
            found += 1
    if not found:
        print("map   no terrain LOD tiles found")
        return
    box = ((x0 - lo) * n, (hi - y1) * n, (x1 + 1 - lo) * n, (hi + 1 - y0) * n)
    colour, normal = colour.crop(box), normal.crop(box)
    mean = ImageStat.Stat(colour.convert("L")).mean[0]

    height, water = land_and_water(p, world, x0, y1, nx, ny, default_land, default_water)
    small = smallest < size[0]  # the game's own tiles (256 px): too coarse to shade from their normal maps
    if small:
        nrm = relief(height)
    else:
        nrm = np.asarray(normal, dtype=np.float32) / 127.5 - 1.0  # R = east, G = up, B = north
    light = np.array([-0.6, 0.55, 0.6], dtype=np.float32)
    light /= np.linalg.norm(light)
    shade = np.clip(nrm @ light, 0, 1)
    del nrm
    c = np.asarray(colour, dtype=np.float32)
    if small:  # the game's own tiles are much paler than xLODGen's: bring them to the same brightness
        c *= MAP_TILE_MEAN / max(1.0, mean)
    c *= 0.3 + 1.0 * shade[..., None]
    c = 255 * (1 - np.exp(-c / 115.0)) / (1 - np.exp(-255 / 115.0))  # strong shoulder: snow stays below the UI
    grey = c.mean(-1, keepdims=True)
    c = grey + (c - grey) * 0.55
    c *= np.array([0.78, 0.82, 0.9], dtype=np.float32)
    lum = c.mean(-1, keepdims=True)  # tame the snowfields only: the brighter, the more it comes down
    c *= 1 - 0.38 * np.clip((lum - 95) / 100, 0, 1)

    depth = water - height
    wet = depth > 0
    a = np.where(wet, np.clip(0.62 + depth / 2500.0, 0.62, 0.94), 0.0).astype(np.float32)
    # a soft shoreline: blur the alpha a touch so the coast isn't stair-stepped
    a_img = Image.fromarray((a * 255).astype(np.uint8)).filter(
        __import__("PIL.ImageFilter", fromlist=["x"]).GaussianBlur(1.2)
    )
    a = np.asarray(a_img, dtype=np.float32)[..., None] / 255.0
    c = c * (1 - a) + np.array(WATER_RGB, dtype=np.float32) * a
    im = Image.fromarray(np.clip(c, 0, 255).astype(np.uint8))

    out = os.path.join(OUT, "map")
    os.makedirs(out, exist_ok=True)
    im.save(os.path.join(out, "tamriel.jpg"), quality=82, optimize=True)
    with open(os.path.join(out, "tamriel.json"), "w") as f:
        json.dump(
            {
                "cell_left": x0,
                "cell_top": y1 + 1,
                "cells_x": nx,
                "cells_y": ny,
                "width": im.size[0],
                "height": im.size[1],
                "units_per_cell": 4096,
            },
            f,
        )
    print(
        "map   %d %s tiles, cells x %d..%d y %d..%d -> tamriel.jpg %dx%d (mean %.0f -> %.0f, water %.0f%%)"
        % (
            found,
            "game LOD" if small else "LOD",
            x0,
            x1,
            y0,
            y1,
            im.size[0],
            im.size[1],
            mean,
            ImageStat.Stat(im.convert("L")).mean[0],
            100 * wet.mean(),
        )
    )


# map marker type (TNAM) -> exported symbol in the marker art. 0 = no type set.
MARKER_SYMBOLS = {
    0: "Landmark",
    1: "City00",
    2: "Town",
    3: "Settlement",
    4: "Cave",
    5: "Camp",
    6: "Fort",
    7: "Nordic Ruin",
    8: "Dwemer",
    9: "Shipwreck",
    10: "Grove_Clearing",
    11: "Landmark",
    12: "Dragon Lairs",
    13: "Farm",
    14: "Wood Mill",
    15: "Mine",
    16: "Imperial Camp",
    17: "Stormcloak Camp",
    18: "Doomstone",
    19: "Wheat Mill",
    20: "Smelter",
    21: "Stable",
    22: "Imperial Tower",
    23: "Clearing",
    24: "Pass",
    25: "Altar",
    26: "Rock",
    27: "Lighthouse",
    28: "Orc Stonghold",
    29: "Giant Camp",
    30: "Shack_House",
    31: "Nordic Tower",
    32: "Nordic Dwelling",
    33: "Docks",
    34: "Shrine",
    35: "RiftenCastle",
    36: "RiftenCapital",
    37: "WindhelmCastle",
    38: "WindhelmCapital",
    39: "WhiterunCastle",
    40: "WhiterunCapital",
    41: "SolitudeCastle",
    42: "SolitudeCapital",
    43: "MarkathCastle",
    44: "MarkathCapital",
    45: "WinterholdCastle",
    46: "WinterholdCapital",
    47: "MorthalCastle",
    48: "MorthalCapital",
    49: "FalkreathCastle",
    50: "FalkreathCapital",
    51: "DawnstarCastle",
    52: "DawnstarCapital",
    53: "DLC02MiraakTempleMarker",
    54: "DLC02RavenRockMarker",
    55: "DLC02StandingStonesMarker",
    56: "DLC02TelvanniTowerMarker",
    57: "DLC02ToSkyrimMarker",
    58: "DLC02ToSolstheimMarker",
    59: "DLC02_CastleKarstaag",
}
MARKER_ART = ("interface\\skyui\\mapmarkerart.swf", "interface\\map.swf")  # SkyUI's (what your map shows), else vanilla
# names that differ beyond spacing and the "Marker" suffix (SkyUI's typos, the game's shorter names)
MARKER_ALIASES = {
    "docs": "docks",
    "windhelmcastel": "windhelmcastle",
    "city": "city00",
    "grove": "groveclearing",
    "dragonlair": "dragonlairs",
    "orcstronghold": "orcstonghold",
    "shack": "shackhouse",
    "markarthcastle": "markathcastle",
    "markarthcapital": "markathcapital",
}


def marker_key(name):
    """One key for both naming schemes: SkyUI's "Nordic Ruin", "WhiterunCapital", "Docs" and the game's own
    "NordicRuinMarker", "WhiterunCapitolMarkerUndiscovered"."""
    n = re.sub(r"[\s_]+", "", name.lower().replace("undiscovered", ""))
    n = re.sub(r"marker$", "", n).replace("capitol", "capital")
    return MARKER_ALIASES.get(n, n)


def map_markers():
    """The map marker icons as SVG, converted from the marker art your game uses (SkyUI's when installed):
    assets/game/map/markers/<type>.svg (discovered) and <type>u.svg (heard of / undiscovered)."""
    from . import swf_shapes

    data = None
    for rel in MARKER_ART:
        data = game_file(rel)
        if data is not None:
            swf = swf_shapes.Swf(data)
            if "Cave" in swf.exports or "CaveMarker" in swf.exports:
                break
            data = None
    if data is None:
        print("markers  no marker art found")
        return

    found = {marker_key(n): n for n in swf.exports if "undiscovered" not in n.lower()}
    heard = {marker_key(n): n for n in swf.exports if "undiscovered" in n.lower()}
    out = os.path.join(OUT, "map", "markers")
    os.makedirs(out, exist_ok=True)
    made = 0
    for tnam, sym in MARKER_SYMBOLS.items():
        for suffix, table in (("", found), ("u", heard)):
            name = table.get(marker_key(sym))
            svg = swf_shapes.symbol_svg(swf, name) if name else None
            if svg:
                with open(os.path.join(out, "%d%s.svg" % (tnam, suffix)), "w", encoding="utf-8") as f:
                    f.write(svg)
                made += 1
    print("markers  %d icons -> map/markers" % made)


if __name__ == "__main__":
    import sys as _sys

    if "map" in _sys.argv[1:]:
        world_map()
        map_markers()
    elif "emblem" in _sys.argv[1:]:
        emblem()
    else:
        main()
