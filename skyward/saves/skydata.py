r"""Read-only lookups into the game's plugins and string tables (for save_report.py).
Finds plugins the way the chosen MO2 profile would (modlist priority, then the game Data folder),
reads selected record types, and resolves localized names from loose or BSA-packed .strings files."""

import logging
import os
import struct
import zlib

from ..paths import GAME_DATA, MO2, profile_dir
from . import ess

logger = logging.getLogger(__name__)


def data_dirs():
    """Highest priority first: enabled MO2 mods (modlist.txt is top = highest), then game Data."""
    out = []
    ml = os.path.join(profile_dir(), "modlist.txt")
    for line in open(ml, encoding="utf-8").read().splitlines():
        if line.startswith("+"):
            d = os.path.join(MO2, "mods", line[1:])
            if os.path.isdir(d):
                out.append(d)
    out.append(os.path.join(MO2, "overwrite"))
    out.append(GAME_DATA)
    return out


_DIRS = None
_LISTING = {}


def forget():
    """Drop what was read for the last profile (its folders, archives and strings); the next lookup reads again."""
    global _DIRS, _BSAS
    _DIRS = _BSAS = None
    _LISTING.clear()
    _STR.clear()


def find(rel):
    """Return the winning path for a data-relative file (case-insensitive), or None."""
    global _DIRS
    if _DIRS is None:
        _DIRS = data_dirs()
    sub, name = os.path.split(rel.replace("/", "\\"))
    for d in _DIRS:
        key = os.path.join(d, sub)
        if key not in _LISTING:
            try:
                _LISTING[key] = {n.lower(): n for n in os.listdir(key)}
            except OSError:
                _LISTING[key] = {}
        n = _LISTING[key].get(name.lower())
        if n:
            return os.path.join(key, n)
    return None


# ---------------------------------------------------------------- BSA (v104/v105) ------------
def lz4_frame(b):
    if struct.unpack_from("<I", b, 0)[0] != 0x184D2204:
        raise ValueError("not an LZ4 frame")
    flg = b[4]
    i = 6 + (8 if flg & 0x08 else 0) + (4 if flg & 0x01 else 0) + 1
    out = bytearray()
    while True:
        bs = struct.unpack_from("<I", b, i)[0]
        i += 4
        if bs == 0:
            break
        raw = bs & 0x80000000
        bs &= 0x7FFFFFFF
        chunk = b[i : i + bs]
        i += bs
        if raw:
            out += chunk
        else:
            out = bytearray(ess.lz4_block(chunk, None, prefix=out))
        if flg & 0x10:
            i += 4
    return bytes(out)


class BSA:
    def __init__(self, path):
        self.path = path
        f = open(path, "rb")
        h = f.read(36)
        magic, ver, off, aflags, nfold, nfile, lfold, lfile, fflags = struct.unpack("<4sIIIIIIIH", h[:34])
        if magic != b"BSA\0":
            raise ValueError("not a BSA")
        self.ver, self.aflags = ver, aflags
        rec = 24 if ver == 105 else 16
        folders = []
        for _ in range(nfold):
            r = f.read(rec)
            cnt = struct.unpack_from("<I", r, 8)[0]
            folders.append(cnt)
        self.files = {}
        names = []
        for cnt in folders:
            fname = ""
            if aflags & 1:
                n = f.read(1)[0]
                fname = f.read(n).rstrip(b"\0").decode("cp1252")
            for _ in range(cnt):
                _h, size, offset = struct.unpack("<QII", f.read(16))
                names.append((fname, size, offset))
        blob = f.read(lfile).split(b"\0") if aflags & 2 else [b""] * len(names)
        # the names end in a NUL byte, so the split has one more (empty) piece than the files
        for (folder, size, offset), fn in zip(names, blob, strict=False):
            self.files[(folder + "\\" + fn.decode("cp1252")).lower()] = (size, offset)
        f.close()

    def read(self, rel):
        size, offset = self.files[rel.lower()]
        comp = bool(self.aflags & 4) ^ bool(size & 0x40000000)
        size &= 0x3FFFFFFF
        with open(self.path, "rb") as f:
            f.seek(offset)
            data = f.read(size)
        if self.aflags & 0x100:  # embedded full name
            n = data[0]
            data = data[1 + n :]
        if comp:
            orig = struct.unpack_from("<I", data, 0)[0]
            data = lz4_frame(data[4:]) if self.ver == 105 else zlib.decompress(data[4:])
            assert len(data) == orig
        return data


_BSAS = None


def bsas():
    """All BSAs that the game would load (game Data + enabled MO2 mods), highest priority first."""
    global _BSAS
    if _BSAS is None:
        global _DIRS
        if _DIRS is None:
            _DIRS = data_dirs()
        _BSAS = []
        for d in _DIRS:
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for n in names:
                if n.lower().endswith(".bsa"):
                    try:
                        _BSAS.append(BSA(os.path.join(d, n)))
                    except Exception:  # unreadable: its files are left out
                        logger.warning("skipped %s: could not read it", n, exc_info=True)
    return _BSAS


def data_file(rel):
    p = find(rel)
    if p:
        return open(p, "rb").read()
    for b in bsas():
        if rel.lower() in b.files:
            return b.read(rel)
    return None


# ---------------------------------------------------------------- strings --------------------
_STR = {}


def strings(plugin, kind="strings"):
    key = (plugin.lower(), kind)
    if key not in _STR:
        stem = os.path.splitext(plugin)[0]
        raw = data_file("strings\\%s_english.%s" % (stem, kind))
        table = {}
        if raw:
            cnt, _size = struct.unpack_from("<II", raw, 0)
            base = 8 + cnt * 8
            for k in range(cnt):
                sid, off = struct.unpack_from("<II", raw, 8 + k * 8)
                p = base + off
                if kind == "strings":
                    e = raw.index(b"\0", p)
                    table[sid] = raw[p:e].decode("cp1252", "replace")
                else:
                    n = struct.unpack_from("<I", raw, p)[0]
                    table[sid] = raw[p + 4 : p + 4 + n].rstrip(b"\0").decode("cp1252", "replace")
        _STR[key] = table
    return _STR[key]


# ---------------------------------------------------------------- plugins --------------------
def subrecords(data):
    i, big = 0, None
    while i + 6 <= len(data):
        t = data[i : i + 4]
        n = struct.unpack_from("<H", data, i + 4)[0]
        if t == b"XXXX":
            big = struct.unpack_from("<I", data, i + 6)[0]
            i += 10
            continue
        if big is not None:
            n, big = big, None
        yield t.decode("latin1"), data[i + 6 : i + 6 + n]
        i += 6 + n


def edid(subs, default=""):
    """A record's editor id (EDID) as text, or default if it has none."""
    raw = subs.get("EDID") if subs else None
    return raw[0].rstrip(b"\0").decode("cp1252", "replace") if raw else default


class Plugin:
    def __init__(self, name):
        self.name = name
        self.path = find(name)
        self.buf = open(self.path, "rb").read() if self.path else b""
        self.masters, self.localized = [], False
        if self.buf:
            size, flags = struct.unpack_from("<II", self.buf, 4)
            self.localized = bool(flags & 0x80)
            self.hdr_end = 24 + size
            for t, d in subrecords(self.buf[24 : 24 + size]):
                if t == "MAST":
                    self.masters.append(d.rstrip(b"\0").decode("cp1252"))
        self._cache = {}  # top-level group type -> parsed records (records())
        self._index = None  # local form id -> (record type, offset), built on first lookup
        self._parent = None  # local form id -> local id of the CELL it is placed in (refs only)

    def records(self, rectype):
        """(formid, flags, {subtype: [data,...]}) for top-level group `rectype` (e.g. 'QUST').
        Parsed once per plugin and type, then served from memory."""
        if rectype not in self._cache:
            out = []
            if self.buf:
                want = rectype.encode()
                o = self.hdr_end
                while o < len(self.buf):
                    size = struct.unpack_from("<I", self.buf, o + 4)[0]
                    if self.buf[o + 8 : o + 12] == want:
                        out.extend(self._walk(o + 24, o + size, want))
                    o += size
            self._cache[rectype] = out
        return self._cache[rectype]

    def _parse(self, o):
        """(flags, subs) of the record whose header starts at offset o."""
        b = self.buf
        size, flags = struct.unpack_from("<II", b, o + 4)
        data = b[o + 24 : o + 24 + size]
        if flags & 0x40000:
            data = zlib.decompress(data[4:])
        seq = list(subrecords(data))
        subs = {}
        for st, sd in seq:
            subs.setdefault(st, []).append(sd)
        subs["_seq"] = seq
        return flags, subs

    def _walk(self, o, end, want):
        b = self.buf
        while o < end:
            t = b[o : o + 4]
            size = struct.unpack_from("<I", b, o + 4)[0]
            if t == b"GRUP":
                yield from self._walk(o + 24, o + size, want)
                o += size
                continue
            if t == want:
                flags, subs = self._parse(o)
                yield struct.unpack_from("<I", b, o + 12)[0], flags, subs
            o += 24 + size

    def index(self):
        """{local form id: (record type, offset)} over every record, nested groups included.
        Reads headers only; built once per plugin."""
        if self._index is None:
            idx, parent, world_of, b = {}, {}, {}, self.buf
            stack = [(self.hdr_end, len(b), None, None)] if b else []
            while stack:
                o, end, cell, world = stack.pop()
                while o < end:
                    t = b[o : o + 4]
                    size = struct.unpack_from("<I", b, o + 4)[0]
                    if t == b"GRUP":
                        label, gtype = struct.unpack_from("<II", b, o + 8)
                        # 1 world children: label = WRLD id; 6 cell children, 8 persistent, 9 temporary,
                        # 10 visible distant: label = cell id
                        stack.append(
                            (
                                o + 24,
                                o + size,
                                label if gtype in (6, 8, 9, 10) else cell,
                                label if gtype == 1 else world,
                            )
                        )
                        o += size
                        continue
                    fid = struct.unpack_from("<I", b, o + 12)[0]
                    idx[fid] = (t.decode("latin1"), o)
                    if cell is not None:
                        parent[fid] = cell
                    if world is not None and t == b"CELL":
                        world_of[fid] = world
                    o += 24 + size
            self._index, self._parent, self._world = idx, parent, world_of
        return self._index

    def cell_world(self, local_fid):
        """Plugin-file id of the WRLD an exterior CELL belongs to, or None (interior / not a cell)."""
        self.index()
        return self._world.get(local_fid)

    def cells_in(self, local_cell):
        """Plugin-file ids of the references placed in a cell (inverse of parent_cell)."""
        self.index()
        if not hasattr(self, "_children"):
            self._children = {}
            for ref, cell in self._parent.items():
                self._children.setdefault(cell, []).append(ref)
        return self._children.get(local_cell, [])

    def parent_cell(self, local_fid):
        """Plugin-file id of the CELL a placed reference sits in, or None."""
        self.index()
        return self._parent.get(local_fid)

    def record(self, local_fid):
        """(type, flags, subs) for one record by its plugin-file form id, or None."""
        hit = self.index().get(local_fid)
        if hit is None:
            return None
        flags, subs = self._parse(hit[1])
        return hit[0], flags, subs

    def all_of(self, rectype):
        """(formid, flags, subs) for every record of a type wherever it sits (ACHR, REFR, CELL...)."""
        for fid, (t, o) in self.index().items():
            if t == rectype:
                flags, subs = self._parse(o)
                yield fid, flags, subs

    def text(self, raw, kind="strings"):
        """Decode a FULL/NNAM style field (string id when localized)."""
        if raw is None:
            return None
        if self.localized and len(raw) == 4:
            return strings(self.name, kind).get(struct.unpack("<I", raw)[0])
        return raw.rstrip(b"\0").decode("cp1252", "replace")


class LoadOrder:
    """Maps runtime form ids from a save to (plugin, local id) using the save's own plugin lists."""

    def __init__(self, save, share=None):
        """share: another LoadOrder whose parsed plugins to reuse (plugins don't depend on the order)."""
        self.full, self.light = save.plugins, save.light_plugins
        self._p = share._p if share is not None else {}
        self._full_ix = {x.lower(): i for i, x in enumerate(self.full)}
        self._light_ix = {x.lower(): i for i, x in enumerate(self.light)}
        self._prefix = {}  # (plugin, master index) -> (high bits, low mask) or None

    def plugin(self, name):
        if name not in self._p:
            self._p[name] = Plugin(name)
        return self._p[name]

    def owner(self, fid):
        idx = fid >> 24
        if idx == 0xFE:
            li = (fid >> 12) & 0xFFF
            return (self.light[li] if li < len(self.light) else None), fid & 0xFFF
        if idx == 0xFF:
            return None, fid & 0xFFFFFF
        return (self.full[idx] if idx < len(self.full) else None), fid & 0xFFFFFF

    def runtime_id(self, plugin_name, local_fid):
        """Plugin-file form id (master-relative) -> runtime id in this save's load order."""
        midx = local_fid >> 24
        key = (plugin_name, midx)
        if key not in self._prefix:
            p = self.plugin(plugin_name)
            target = (p.masters[midx] if midx < len(p.masters) else plugin_name).lower()
            if target in self._full_ix:
                self._prefix[key] = (self._full_ix[target] << 24, 0xFFFFFF)
            elif target in self._light_ix:
                self._prefix[key] = (0xFE000000 | (self._light_ix[target] << 12), 0xFFF)
            else:
                self._prefix[key] = None
        hit = self._prefix[key]
        return None if hit is None else hit[0] | (local_fid & hit[1])

    def winning(self, rectype):
        """{runtime id: (plugin name, flags, subs)} for every record of a top-level type, as the game sees it:
        when several plugins carry the same record, the last one in the load order wins."""
        out = {}
        for name in (*self.full, *self.light):
            p = self.plugin(name)
            if not p.buf:
                continue
            for fid, flags, subs in p.records(rectype):
                rid = self.runtime_id(name, fid)
                if rid is not None:
                    out[rid] = (name, flags, subs)
        return out

    def record(self, fid):
        """Runtime form id -> (plugin name, type, flags, subs) from the plugin that defines it, or None."""
        owner, low = self.owner(fid)
        if not owner:
            return None
        p = self.plugin(owner)
        rec = p.record((len(p.masters) << 24) | low)
        return None if rec is None else (owner, *rec)

    def parent_cell(self, fid):
        """Runtime id of the CELL a placed reference (REFR/ACHR) sits in, per its defining plugin."""
        owner, low = self.owner(fid)
        if not owner:
            return None
        p = self.plugin(owner)
        cell = p.parent_cell((len(p.masters) << 24) | low)
        return None if cell is None else self.runtime_id(owner, cell)
