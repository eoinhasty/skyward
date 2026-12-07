"""Triangles out of a Skyrim Special Edition model (.nif), placed as the model places them, for flat pictures.

Used by build_assets.py for the launcher's emblem: the main menu's 3D logo (meshes/interface/logo/logo.nif) seen
from the front is the game's dragon emblem. Only what that needs is read: the header, nodes and their transforms,
and BSTriShape positions and triangles (SSE, Bethesda stream 100: positions are always 32-bit floats).
"""

import struct

NODES = {"NiNode", "BSFadeNode", "BSLeafAnimNode", "BSOrderedNode", "BSMultiBoundNode", "NiSwitchNode"}
SHAPES = {"BSTriShape", "BSMeshLODTriShape", "BSSubIndexTriShape", "BSDynamicTriShape"}
IDENTITY = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0), 1.0)  # translation, rotation, scale


class Reader:
    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def get(self, fmt):
        v = struct.unpack_from("<" + fmt, self.b, self.o)
        self.o += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def text(self, size_fmt):
        n = self.get(size_fmt)
        s = self.b[self.o : self.o + n].decode("latin1")
        self.o += n
        return s


def blocks(data):
    """[(block type, block bytes)] of a 20.2.0.7 file (Skyrim SE and later)."""
    if not data.startswith(b"Gamebryo File Format"):
        raise ValueError("not a .nif")
    r = Reader(data, data.index(b"\n") + 1)
    if r.get("I") != 0x14020007:
        raise ValueError("not a Skyrim Special Edition .nif")
    r.get("B")  # endianness
    r.get("I")  # user version
    count = r.get("I")
    stream = r.get("I")
    for _ in range(3 + (stream >= 103)):  # author, process script, export script (, max file path)
        r.text("B")
    types = [r.text("I") for _ in range(r.get("H"))]
    kinds = [types[r.get("H") & 0x7FFF] for _ in range(count)]
    sizes = [r.get("I") for _ in range(count)]
    nstrings = r.get("I")
    r.get("I")  # longest string
    for _ in range(nstrings):
        r.text("I")
    n = r.get("I")  # groups
    r.o += 4 * n
    out = []
    for kind, size in zip(kinds, sizes, strict=True):
        out.append((kind, data[r.o : r.o + size]))
        r.o += size
    return out


def _av_object(r):
    """NiAVObject's fields; -> its own transform."""
    r.get("i")  # name
    n = r.get("I")  # extra data
    r.o += 4 * n
    r.get("i")  # controller
    r.get("I")  # flags
    t, m, s = r.get("3f"), r.get("9f"), r.get("f")
    r.get("i")  # collision
    return t, m, s


def _mul(m, v):
    return tuple(m[3 * i] * v[0] + m[3 * i + 1] * v[1] + m[3 * i + 2] * v[2] for i in range(3))


def _compose(outer, inner):
    (ot, om, os_), (it, im, is_) = outer, inner
    t = tuple(a + b for a, b in zip(_mul(om, tuple(os_ * x for x in it)), ot, strict=True))
    m = tuple(sum(om[3 * i + k] * im[3 * k + j] for k in range(3)) for i in range(3) for j in range(3))
    return t, m, os_ * is_


def triangles(data):
    """Every triangle of the model as three (x, y, z) points, in the model's own space (z up)."""
    bl = blocks(data)
    out = []

    def walk(i, xf, seen):
        if not 0 <= i < len(bl) or i in seen:
            return
        seen.add(i)
        kind, b = bl[i]
        r = Reader(b)
        if kind in NODES:
            here = _compose(xf, _av_object(r))
            for child in [r.get("i") for _ in range(r.get("I"))]:
                walk(child, here, seen)
        elif kind in SHAPES:
            t, m, s = _compose(xf, _av_object(r))
            r.get("4f")  # bounding sphere
            r.get("3i")  # skin, shader, alpha
            desc = r.get("Q")
            ntri, nvert, _size = r.get("H"), r.get("H"), r.get("I")
            stride = (desc & 0xF) * 4
            pts = []
            for k in range(nvert):
                p = _mul(m, struct.unpack_from("<3f", b, r.o + k * stride))
                pts.append(tuple(s * p[j] + t[j] for j in range(3)))
            r.o += nvert * stride
            for k in range(ntri):
                a, b2, c = struct.unpack_from("<3H", b, r.o + 6 * k)
                if max(a, b2, c) < nvert:
                    out.append((pts[a], pts[b2], pts[c]))

    walk(0, IDENTITY, set())
    return out


def front_view(tris, height, colour, supersample=4):
    """The model seen from the front (looking along +y, z up), filled in one colour on transparency:
    an RGBA PIL image `height` pixels tall, as wide as the shape needs, smoothed by drawing it larger first."""
    from PIL import Image, ImageDraw

    xs = [p[0] for t in tris for p in t]
    zs = [p[2] for t in tris for p in t]
    x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
    big = height * supersample
    k = big / (z1 - z0)
    mask = Image.new("L", (max(1, round((x1 - x0) * k)), big), 0)
    d = ImageDraw.Draw(mask)
    for t in tris:
        d.polygon([((p[0] - x0) * k, (z1 - p[2]) * k) for p in t], fill=255)
    mask = mask.resize((max(1, round(mask.width / supersample)), height), Image.LANCZOS)
    img = Image.new("RGBA", mask.size, colour + (0,))
    img.putalpha(mask)
    return img
