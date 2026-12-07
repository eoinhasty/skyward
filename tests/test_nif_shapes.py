"""The .nif reader behind the emblem: a tiny made-up model (a node holding one triangle) read back and drawn."""

import struct

import pytest

from skyward.launcher import nif_shapes


def _text(s, size="I"):
    return struct.pack("<" + size, len(s)) + s.encode()


def _av(translation=(0, 0, 0), scale=1.0):
    identity = (1, 0, 0, 0, 1, 0, 0, 0, 1)
    return struct.pack("<iIiI3f9ffi", -1, 0, -1, 0, *translation, *identity, scale, -1)


def model(points, translation=(0, 0, 0), scale=1.0):
    """A Skyrim SE .nif: a BSFadeNode (moved and scaled) with one BSTriShape child holding one triangle."""
    node = _av(translation, scale) + struct.pack("<IiI", 1, 1, 0)
    verts = b"".join(struct.pack("<4f", *p, 0.0) for p in points)  # position + bitangent x: 16 bytes
    tri = struct.pack("<3H", 0, 1, 2)
    shape = (
        _av()
        + struct.pack("<4f3iQHHI", 0, 0, 0, 1, -1, -1, -1, 4, 1, 3, len(verts) + len(tri))
        + verts
        + tri
        + struct.pack("<I", 0)
    )
    head = b"Gamebryo File Format, Version 20.2.0.7\n" + struct.pack("<IBIII", 0x14020007, 1, 12, 2, 100)
    head += b"".join(_text(s, "B") for s in ("", "", ""))
    head += struct.pack("<H", 2) + _text("BSFadeNode") + _text("BSTriShape")
    head += struct.pack("<HH", 0, 1) + struct.pack("<II", len(node), len(shape))
    head += struct.pack("<III", 0, 0, 0)  # no strings, no groups
    return head + node + shape


def test_a_triangle_is_read_where_its_node_puts_it():
    tris = nif_shapes.triangles(model([(1, 0, 0), (0, 1, 0), (0, 0, 1)], translation=(10, 0, 0), scale=2))
    assert tris == [((12, 0, 0), (10, 2, 0), (10, 0, 2))]


def test_other_files_are_refused():
    with pytest.raises(ValueError):
        nif_shapes.triangles(b"not a model")


def test_the_front_view_is_filled_where_the_shape_is():
    tris = nif_shapes.triangles(model([(0, 0, 0), (1, 0, 0), (0, 0, 1)]))
    img = nif_shapes.front_view(tris, 64, (200, 100, 50))
    assert img.size == (64, 64) and img.mode == "RGBA"
    assert img.getpixel((4, 60)) == (200, 100, 50, 255)  # bottom left: inside the triangle
    assert img.getpixel((60, 4))[3] == 0  # top right: outside
