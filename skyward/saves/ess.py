r"""Read-only Skyrim SE save (.ess) reader used by save_report.py.
Layout from UESP "Skyrim Mod:Save File Format" (SE: header version 12, LZ4 block body)."""

import collections
import os
import shutil
import struct
import tempfile
import zlib

from ..paths import saves_dir


def lz4_block(src, out_size, prefix=None, limit=None):
    """Pure-Python LZ4 block decompressor (prefix = earlier output for linked frame blocks).
    limit: stop once at least this many bytes are out and return only those (no size check)."""
    dst = bytearray(prefix) if prefix else bytearray()
    out_size = None if out_size is None else out_size + len(dst)
    i, n = 0, len(src)
    while i < n:
        if limit is not None and len(dst) >= limit:
            return bytes(dst[:limit])
        tok = src[i]
        i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i : i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(dst) - off
        if off >= ml:
            dst += dst[start : start + ml]
        else:  # overlapping copy
            for k in range(ml):
                dst.append(dst[start + k])
    if limit is not None:
        return bytes(dst[:limit])
    if out_size is not None and len(dst) != out_size:
        raise ValueError("LZ4 size mismatch %d != %d" % (len(dst), out_size))
    return bytes(dst)


def read_plugins(path):
    """(full plugins, light plugins) of a save, decompressing only the start of its body. Much quicker than
    Save(path), for lists of many saves such as the vault."""
    with open(path, "rb") as f:
        raw = f.read()
    r = R(raw)
    if r.take(13) != b"TESV_SAVEGAME":
        raise ValueError("not a Skyrim save")
    hsize = r.u32()
    body_at = r.o + hsize
    version = r.u32()
    r.u32()  # save number
    r.ws(), r.u32(), r.ws(), r.ws(), r.ws()  # name, level, location, game time, race
    r.o += 2 + 4 + 4 + 8  # sex, xp, xp needed, filetime
    w, h = r.u32(), r.u32()
    compression = r.u16() if version >= 12 else 0
    r.o = body_at + w * h * (4 if version >= 11 else 3)

    def body(n):  # the first n bytes of the body
        if not compression:
            return raw[r.o : r.o + n]
        usize, csize = struct.unpack_from("<II", raw, r.o)
        comp = raw[r.o + 8 : r.o + 8 + csize]
        n = min(n, usize)
        return lz4_block(comp, usize, limit=n) if compression == 2 else zlib.decompressobj().decompress(comp, n)

    info_size = struct.unpack_from("<I", body(5), 1)[0]
    b = R(body(5 + info_size))
    form_version = b.u8()
    b.u32()
    plugins = [b.ws() for _ in range(b.u8())]
    light = [b.ws() for _ in range(b.u16())] if form_version >= 78 else []
    return plugins, light


class R:
    """Little-endian cursor."""

    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def u8(self):
        v = self.b[self.o]
        self.o += 1
        return v

    def u16(self):
        v = struct.unpack_from("<H", self.b, self.o)[0]
        self.o += 2
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def i32(self):
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def f32(self):
        v = struct.unpack_from("<f", self.b, self.o)[0]
        self.o += 4
        return v

    def ws(self):
        n = self.u16()
        s = self.b[self.o : self.o + n].decode("cp1252", "replace")
        self.o += n
        return s

    def refid(self):
        b0, b1, b2 = self.b[self.o : self.o + 3]
        self.o += 3
        return (b0 << 16) | (b1 << 8) | b2

    def vsval(self):
        b0 = self.b[self.o]
        kind = b0 & 3
        n = (1, 2, 4)[kind] if kind < 3 else 1
        raw = int.from_bytes(self.b[self.o : self.o + n], "little")
        self.o += n
        return raw >> 2

    def take(self, n):
        v = self.b[self.o : self.o + n]
        self.o += n
        return v


def latest(saves=None):
    saves = saves or saves_dir()
    files = [os.path.join(saves, f) for f in os.listdir(saves) if f.lower().endswith(".ess")]
    return max(files, key=os.path.getmtime)


def playtime_seconds(text):
    """Seconds of play from the save header's game_time text "H.MM.SS", or None if it doesn't look like that."""
    parts = text.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        h, m, s = map(int, parts)
        return h * 3600 + m * 60 + s
    return None


def misc_stats(s, with_cat=False):
    """The in-game General Stats: {name: value}, or {name: (category, value)} with with_cat."""
    r = R(s.global_data()[0])
    out = collections.OrderedDict()
    for _ in range(r.u32()):
        name = r.ws()
        cat = r.u8()
        val = r.i32()
        out[name] = (cat, val) if with_cat else val
    return out


def saved_globals(s):
    """(form id, value) of each global variable the save stores."""
    r = R(s.global_data().get(3, b"\0"))
    for _ in range(r.vsval()):
        fid = s.resolve(r.refid())
        yield fid, r.f32()


class Save:
    def __init__(self, path):
        # Parse a private snapshot so parallel reports do not share a copy.
        with tempfile.TemporaryDirectory(prefix="skyrim-save-report-") as folder:
            snapshot = os.path.join(folder, "save.ess")
            shutil.copyfile(path, snapshot)
            with open(snapshot, "rb") as save:
                raw = save.read()
        self.path = path
        r = R(raw)
        if r.take(13) != b"TESV_SAVEGAME":
            raise ValueError("not a Skyrim save")
        hsize = r.u32()
        hstart = r.o
        h = {}
        h["version"] = r.u32()
        h["number"] = r.u32()
        h["name"] = r.ws()
        h["level"] = r.u32()
        h["location"] = r.ws()
        h["game_time"] = r.ws()
        h["race"] = r.ws()
        h["sex"] = r.u16()
        h["xp"] = r.f32()
        h["xp_needed"] = r.f32()
        h["filetime"] = struct.unpack_from("<Q", raw, r.o)[0]
        r.o += 8
        h["shot_w"] = r.u32()
        h["shot_h"] = r.u32()
        h["compression"] = r.u16() if h["version"] >= 12 else 0
        self.header = h
        r.o = hstart + hsize
        shot = h["shot_w"] * h["shot_h"] * (4 if h["version"] >= 11 else 3)
        self.shot = raw[r.o : r.o + shot]  # the save menu's screenshot: RGBA (v11+) or RGB, shot_w x shot_h
        r.o += shot
        self.prefix_len = r.o  # bytes before the (compressed) body
        if h["compression"]:
            usize, csize = r.u32(), r.u32()
            comp = raw[r.o : r.o + csize]
            body = lz4_block(comp, usize) if h["compression"] == 2 else zlib.decompress(comp)
        else:
            body = raw[r.o :]
        self.body = body
        self._parse_body()

    def _parse_body(self):
        r = R(self.body)
        self.form_version = r.u8()
        r.u32()  # plugin info size
        self.plugins = [r.ws() for _ in range(r.u8())]
        self.light_plugins = [r.ws() for _ in range(r.u16())] if self.form_version >= 78 else []
        names = (
            "formid_array",
            "unknown3",
            "gd1",
            "gd2",
            "changeforms",
            "gd3",
            "gd1_count",
            "gd2_count",
            "gd3_count",
            "changeform_count",
        )
        self.flt = dict(zip(names, (r.u32() for _ in names), strict=True))
        self.flt_end = r.o + 15 * 4
        # offsets in the location table count from the start of the uncompressed file;
        # find the base by checking which one makes global data table 1 start with type 0.
        self.base = 0
        for cand in (0, self.prefix_len, self.prefix_len + 8):
            o = self.flt["gd1"] - cand
            gd2 = self.flt["gd2"] - cand
            if (
                0 <= o < gd2 <= len(self.body) - 4
                and struct.unpack_from("<I", self.body, o)[0] == 0
                and struct.unpack_from("<I", self.body, gd2)[0] == 100
            ):
                self.base = cand
                break
        # form id array (1-based index refs)
        r = R(self.body, self.flt["formid_array"] - self.base)
        self.formids = [r.u32() for _ in range(r.u32())]

    # --- global data --------------------------------------------------------------------------
    def global_data(self):
        out = {}
        for key, cnt in (
            ("gd1", self.flt["gd1_count"]),
            ("gd2", self.flt["gd2_count"]),
            ("gd3", self.flt["gd3_count"] + 1),
        ):  # table 3 count is one short in the file
            r = R(self.body, self.flt[key] - self.base)
            for _ in range(cnt):
                if r.o + 8 > len(self.body):
                    break
                t, n = r.u32(), r.u32()
                out[t] = self.body[r.o : r.o + n]
                r.o += n
        return out

    def resolve(self, ref):
        """RefID -> (plugin index in self.all_plugins or 0xFF/None, full form id)."""
        kind, val = ref >> 22, ref & 0x3FFFFF
        if kind == 0:
            if val == 0:
                return 0
            return self.formids[val - 1] if val - 1 < len(self.formids) else None
        if kind == 1:
            return val  # Skyrim.esm
        if kind == 2:
            return 0xFF000000 | val
        return None

    # --- change forms -------------------------------------------------------------------------
    def change_forms(self, want_types=None):
        r = R(self.body, self.flt["changeforms"] - self.base)
        for _ in range(self.flt["changeform_count"]):
            ref = r.refid()
            flags = r.u32()
            t = r.u8()
            ver = r.u8()
            size_kind = t >> 6
            t &= 0x3F
            rd = (r.u8, r.u16, r.u32)[size_kind]
            l1, l2 = rd(), rd()
            data = r.take(l1)
            if want_types is None or t in want_types:
                if l2:
                    data = zlib.decompress(data)
                yield self.resolve(ref), t, flags, ver, data

    # --- papyrus (global data 1001) ---------------------------------------------------------
    def papyrus(self):
        """Decode the Papyrus VM block. Returns dict with:
        strings, scripts {lname: (name, parent, [member names])}, instances [(id, script, refid)],
        vars {instance id: {member: value}}, size.
        SE layout (verified 2026-11-25 on 1.7.104 saves): u32 string count + u32 string indices,
        u64 instance/array ids, ref variables = u32 type + u64 handle."""
        if getattr(self, "_pap", None):
            return self._pap
        d = self.global_data().get(1001, b"")
        r = R(d)
        r.u16()
        S = [r.ws() for _ in range(r.u32())]
        scripts = {}
        for _ in range(r.u32()):
            nm, par = r.u32(), r.u32()
            mem = []
            for _ in range(r.u32()):
                mem.append(S[r.u32()])
                r.u32()
            scripts[S[nm].lower()] = (S[nm], S[par] if par < len(S) else "", mem)
        insts = []
        for _ in range(r.u32()):
            iid = struct.unpack_from("<Q", d, r.o)[0]
            r.o += 8
            nm = r.u32()
            r.u16()
            r.u16()
            ref = r.refid()
            r.u8()
            insts.append((iid, S[nm] if nm < len(S) else "?", ref))
        nref = r.u32()
        r.o += 12 * nref  # references (note: 'r.o += n * r.u32()' would read r.o before the u32 advances it)
        for _ in range(r.u32()):  # array info
            r.o += 8
            t = r.u8()
            if t == 1:
                r.u32()
            r.u32()
        r.u32()  # papyrus runtime
        nact = r.u32()
        r.o += 5 * nact  # active scripts
        names = {iid: nm for iid, nm, _ in insts}

        def members(sn):
            out = []
            while sn and sn.lower() in scripts:
                _n, par, mem = scripts[sn.lower()]
                out = mem + out
                sn = par
            return out

        def var():
            t = r.u8()
            if t == 0:
                r.u32()
                return None
            if t == 1:
                r.u32()
                h = struct.unpack_from("<Q", d, r.o)[0]
                r.o += 8
                return ("ref", h)
            if t == 2:
                i = r.u32()
                return S[i] if i < len(S) else ""
            if t == 3:
                return r.i32()
            if t == 4:
                return round(r.f32(), 4)
            if t == 5:
                return bool(r.u32())
            if t == 11:
                r.u32()
                h = struct.unpack_from("<Q", d, r.o)[0]
                r.o += 8
                return ("array", h)
            if 12 <= t <= 15:
                h = struct.unpack_from("<Q", d, r.o)[0]
                r.o += 8
                return ("array", h)
            raise ValueError("unknown papyrus variable type %d" % t)

        vars_ = {}
        try:
            for _ in range(len(insts)):
                iid = struct.unpack_from("<Q", d, r.o)[0]
                r.o += 8
                flag = r.u8()
                r.u32()
                r.u32()
                if flag & 4:
                    r.u32()
                vals = [var() for _ in range(r.u32())]
                mem = members(names.get(iid, ""))
                vars_[iid] = (
                    dict(zip(mem, vals, strict=True))
                    if len(mem) == len(vals)
                    else {"#%d" % i: v for i, v in enumerate(vals)}
                )
        except (ValueError, IndexError, struct.error):
            pass  # keep what was decoded
        self._pap = {"strings": S, "scripts": scripts, "instances": insts, "vars": vars_, "size": len(d)}
        return self._pap

    def script_vars(self, script_name):
        """[(refid, {member: value})] for every instance of a script (case-insensitive name)."""
        p = self.papyrus()
        want = script_name.lower()
        return [(ref, p["vars"].get(iid, {})) for iid, nm, ref in p["instances"] if nm.lower() == want]

    def all_plugins(self):
        """Index -> plugin name, matching how form ids in this save encode the load order."""
        return self.plugins, self.light_plugins
