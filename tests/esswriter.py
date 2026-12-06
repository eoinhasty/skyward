"""Writes made-up Skyrim SE saves (.ess) for the tests, so the save reader is covered without anyone's real saves.

The layout follows skyward/saves/ess.py (UESP "Skyrim Mod:Save File Format"): header, screenshot, then a body,
stored as is, zlib-compressed or LZ4-compressed, holding the plugin lists, the file location table, three global
data tables, the change forms, the form id array and two smaller tables. Only the parts the reader looks at carry
meaning; other global data blocks are whatever bytes a test passes in.
"""

import struct
import zlib


def u8(v):
    return struct.pack("<B", v)


def u16(v):
    return struct.pack("<H", v)


def u32(v):
    return struct.pack("<I", v)


def i32(v):
    return struct.pack("<i", v)


def u64(v):
    return struct.pack("<Q", v)


def f32(v):
    return struct.pack("<f", v)


def ws(text):
    b = text.encode("cp1252")
    return u16(len(b)) + b


def refid(v):
    """A 3-byte RefID: the top two bits say how to read the rest (0 form id array index, 1 Skyrim.esm, 2 made in
    game)."""
    return bytes([(v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


def vsval(v):
    """A variable-size count: the low two bits give the width (1, 2 or 4 bytes), as the reader reads it."""
    if v < 0x40:
        return u8(v << 2)
    if v < 0x4000:
        return u16(v << 2 | 1)
    return u32(v << 2 | 2)


# --------------------------------------------------------------------------------------- LZ4
def _lz4_length(n):
    out = bytearray()
    while n >= 255:
        out.append(255)
        n -= 255
    out.append(n)
    return bytes(out)


def lz4_compress(src):
    """A simple greedy LZ4 block compressor: real matches (overlapping ones too), so the reader's copy paths
    run, and the format's end rules kept (the last 5 bytes are literals, no match starts in the last 12)."""
    src = bytes(src)
    n = len(src)
    out = bytearray()
    table = {}
    anchor = i = 0

    def sequence(literals, offset=None, length=0):
        lit, ml = len(literals), length - 4
        token = (min(lit, 15) << 4) | (min(ml, 15) if offset else 0)
        out.append(token)
        if lit >= 15:
            out.extend(_lz4_length(lit - 15))
        out.extend(literals)
        if offset:
            out.extend(u16(offset))
            if ml >= 15:
                out.extend(_lz4_length(ml - 15))

    while i < n - 12:
        key = src[i : i + 4]
        cand = table.get(key)
        table[key] = i
        if cand is not None and i - cand <= 0xFFFF:
            m = 4
            while i + m < n - 5 and src[cand + m] == src[i + m]:
                m += 1
            sequence(src[anchor:i], i - cand, m)
            i += m
            anchor = i
        else:
            i += 1
    sequence(src[anchor:])
    return bytes(out)


# --------------------------------------------------------------------------------------- Papyrus
def papyrus(scripts=(), instances=(), arrays=(), refs=0, active=0):
    """The Papyrus block (global data 1001), as the reader decodes it.

    scripts:   (name, parent, [member names]); parent "" for none.
    instances: (id, script, refid, [values]) or with a fifth item, the flag byte (4 adds an extra u32).
    values:    None, bool, int, float, str, ("ref", handle), ("array", handle) or ("array", handle, element type).
    arrays:    (id, type) array info entries (type 1 carries an extra u32), skipped by the reader.
    refs, active: how many reference and active script entries to write (zeros, skipped by the reader).
    """
    strings = []

    def sid(text):
        if text not in strings:
            strings.append(text)
        return strings.index(text)

    head = bytearray()
    head += u32(len(scripts))
    for name, parent, members in scripts:
        head += u32(sid(name)) + u32(sid(parent) if parent else 0xFFFFFFFF) + u32(len(members))
        for m in members:
            head += u32(sid(m)) + u32(sid("Int"))
    head += u32(len(instances))
    for inst in instances:
        iid, script, ref = inst[:3]
        head += u64(iid) + u32(sid(script)) + u16(0) + u16(0) + refid(ref) + u8(0)
    head += u32(refs) + b"\0" * 12 * refs
    head += u32(len(arrays))
    for aid, t in arrays:
        head += u64(aid) + u8(t) + (u32(0) if t == 1 else b"") + u32(0)
    head += u32(0)  # runtime
    head += u32(active) + b"\0" * 5 * active

    def var(v):
        if v is None:
            return u8(0) + u32(0)
        if isinstance(v, bool):
            return u8(5) + u32(int(v))
        if isinstance(v, int):
            return u8(3) + i32(v)
        if isinstance(v, float):
            return u8(4) + f32(v)
        if isinstance(v, str):
            return u8(2) + u32(sid(v))
        if v[0] == "ref":
            return u8(1) + u32(sid("Form")) + u64(v[1])
        if len(v) == 3:
            return u8(11) + u32(sid(v[2])) + u64(v[1])
        return u8(12) + u64(v[1])

    data = bytearray()
    for inst in instances:
        iid, values = inst[0], inst[3]
        flag = inst[4] if len(inst) > 4 else 0
        data += u64(iid) + u8(flag) + u32(0) + u32(0) + (u32(0) if flag & 4 else b"")
        data += u32(len(values)) + b"".join(var(v) for v in values)
    table = u32(len(strings)) + b"".join(ws(s) for s in strings)
    return u16(4) + table + bytes(head) + bytes(data)


# --------------------------------------------------------------------------------------- the save
def misc_stats(stats):
    """Global data 0: (name, category, value) for each General Stats line."""
    return u32(len(stats)) + b"".join(ws(n) + u8(c) + i32(v) for n, c, v in stats)


def global_vars(pairs):
    """Global data 3: (refid, value) for each saved global variable."""
    return vsval(len(pairs)) + b"".join(refid(r) + f32(v) for r, v in pairs)


def change_form(ref, form_type, data, flags=0, version=74, compress=False):
    """One change form with its data: the size fields grow to 2 or 4 bytes when the data needs them."""
    stored = zlib.compress(data) if compress else data
    longest = max(len(stored), len(data))
    kind = 0 if longest < 0x100 else 1 if longest < 0x10000 else 2
    size = (u8, u16, u32)[kind]
    sizes = size(len(stored)) + size(len(data) if compress else 0)
    return refid(ref) + u32(flags) + u8(form_type | kind << 6) + u8(version) + sizes + stored


def save(
    name="Ada",
    level=1,
    location="Nowhere",
    game_time="0.01.00",
    race="NordRace",
    sex=0,
    xp=0.0,
    xp_needed=1.0,
    filetime=0,
    number=1,
    version=12,
    compression=2,
    shot=(2, 1),
    form_version=78,
    plugins=("Skyrim.esm",),
    light=(),
    formids=(),
    stats=(),
    globals_=(),
    papyrus_block=None,
    change_forms=(),
    extra=None,
    raw_blocks=None,
    worldspaces=(),
    pixels=None,
):
    """The bytes of a made-up save.

    shot:          (width, height) of the screenshot; its pixels are a fixed pattern unless pixels gives them.
    change_forms:  dicts of change_form()'s arguments.
    extra:         {global data type: bytes} for the blocks the reader only lists (default: empty blocks).
    raw_blocks:    {global data type: bytes}, every block as is, in place of stats, globals_ and papyrus_block
                   (for rebuilding a save from what the reader read).
    """
    header = u32(version) + u32(number) + ws(name) + u32(level) + ws(location) + ws(game_time) + ws(race)
    header += u16(sex) + f32(xp) + f32(xp_needed) + u64(filetime) + u32(shot[0]) + u32(shot[1])
    if version >= 12:
        header += u16(compression)
    prefix = b"TESV_SAVEGAME" + u32(len(header)) + header
    pixel = 4 if version >= 11 else 3
    prefix += pixels if pixels is not None else bytes((i * 37) & 0xFF for i in range(shot[0] * shot[1] * pixel))
    base = len(prefix)  # the file location table counts from the start of the file, as if stored uncompressed

    blocks = {t: b"" for t in (*range(9), *range(100, 115), *range(1000, 1006))}
    blocks[0] = misc_stats(stats)
    blocks[3] = global_vars(globals_)
    blocks[1001] = papyrus_block if papyrus_block is not None else papyrus()
    if raw_blocks is not None:
        blocks = dict(raw_blocks)
    blocks.update(extra or {})

    def table(types):
        return b"".join(u32(t) + u32(len(blocks[t])) + blocks[t] for t in types)

    gd1 = table(sorted(t for t in blocks if t < 100))
    gd2 = table(sorted(t for t in blocks if 100 <= t < 1000))
    gd3_types = sorted(t for t in blocks if t >= 1000)
    gd3 = table(gd3_types)
    gd1_types = sum(1 for t in blocks if t < 100)
    gd2_types = sum(1 for t in blocks if 100 <= t < 1000)
    forms = b"".join(change_form(**cf) for cf in change_forms)

    info = u8(len(plugins)) + b"".join(ws(p) for p in plugins)
    if form_version >= 78:
        info += u16(len(light)) + b"".join(ws(p) for p in light)
    start = 1 + 4 + len(info)  # where the location table begins in the body
    at = start + 25 * 4
    o_gd1 = at
    o_gd2 = o_gd1 + len(gd1)
    o_forms = o_gd2 + len(gd2)
    o_gd3 = o_forms + len(forms)
    o_ids = o_gd3 + len(gd3)
    ids = u32(len(formids)) + b"".join(u32(f) for f in formids)
    worlds = u32(len(worldspaces)) + b"".join(u32(f) for f in worldspaces)
    o_unknown3 = o_ids + len(ids) + len(worlds)
    offsets = (o_ids, o_unknown3, o_gd1, o_gd2, o_forms, o_gd3)
    counts = (gd1_types, gd2_types, len(gd3_types) - 1, len(change_forms))  # table 3's count is one short
    location = b"".join(u32(v + base) for v in offsets) + b"".join(u32(v) for v in counts)
    body = u8(form_version) + u32(len(info)) + info + location + b"\0" * 15 * 4
    body += gd1 + gd2 + forms + gd3 + ids + worlds + u32(0)

    if compression == 1:
        packed = zlib.compress(body)
    elif compression == 2:
        packed = lz4_compress(body)
    if compression and version >= 12:
        return prefix + u32(len(body)) + u32(len(packed)) + packed
    return prefix + body
