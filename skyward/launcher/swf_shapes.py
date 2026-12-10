"""Vector art out of a Flash .swf as SVG: DefineShape 1-4 (solid and gradient fills, strokes) and DefineSprite
(first frame, nested, with placement matrices and colour transforms), looked up by exported symbol name.

Used by build_assets.py for the map marker icons (SkyUI's interface/skyui/mapmarkerart.swf, the icons you see
on your in-game map). Fills are rebuilt the Flash way: every edge borders fill0 on its left and fill1 on its
right, so each fill's edges (fill0 edges reversed) are chained into closed loops.
"""

import struct
import zlib


class Bits:
    def __init__(self, b, o=0):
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

    def fb(self, n):
        return self.sb(n) / 65536.0

    def align(self):
        self.pos = (self.pos + 7) // 8 * 8

    @property
    def byte(self):
        self.align()
        return self.pos >> 3

    def u8(self):
        self.align()
        v = self.b[self.pos >> 3]
        self.pos += 8
        return v

    def u16(self):
        self.align()
        v = struct.unpack_from("<H", self.b, self.pos >> 3)[0]
        self.pos += 16
        return v

    def rgb(self, alpha):
        r, g, b = self.u8(), self.u8(), self.u8()
        return (r, g, b, self.u8() if alpha else 255)

    def rect(self):
        self.align()
        n = self.ub(5)
        v = [self.sb(n) for _ in range(4)]
        self.align()
        return v

    def matrix(self):
        self.align()
        a = d = 1.0
        b = c = 0.0
        if self.ub(1):
            n = self.ub(5)
            a, d = self.fb(n), self.fb(n)
        if self.ub(1):
            n = self.ub(5)
            b, c = self.fb(n), self.fb(n)
        n = self.ub(5)
        tx, ty = self.sb(n), self.sb(n)
        self.align()
        return (a, b, c, d, tx, ty)  # x' = a x + c y + tx ; y' = b x + d y + ty

    def cxform(self, alpha=True):
        self.align()
        has_add, has_mult, n = self.ub(1), self.ub(1), self.ub(4)
        k = 4 if alpha else 3
        mult = [self.sb(n) / 256.0 for _ in range(k)] if has_mult else [1.0] * k
        add = [self.sb(n) for _ in range(k)] if has_add else [0] * k
        self.align()
        if not alpha:
            mult.append(1.0)
            add.append(0)
        return mult, add


def tags(data, o=None):
    """(code, body) for every tag of a whole file (data = file bytes) or of a sprite body (o = offset)."""
    if o is None:
        data = zlib.decompress(data[8:]) if data[:3] == b"CWS" else data[8:]
        o = (5 + 4 * (data[0] >> 3) + 7) // 8 + 4
    while o < len(data):
        code_len = struct.unpack_from("<H", data, o)[0]
        o += 2
        code, ln = code_len >> 6, code_len & 0x3F
        if ln == 0x3F:
            ln = struct.unpack_from("<I", data, o)[0]
            o += 4
        yield code, data[o : o + ln]
        if code == 0:
            return
        o += ln


# ------------------------------------------------------------------------------------------- shapes
def fill_styles(r, shape):
    n = r.u8()
    if n == 0xFF and shape >= 2:
        n = r.u16()
    out = []
    for _ in range(n):
        t = r.u8()
        if t == 0x00:
            out.append(("solid", r.rgb(shape >= 3)))
        elif t in (0x10, 0x12, 0x13):
            m = r.matrix()
            head = r.u8()
            stops = [(r.u8(), r.rgb(shape >= 3)) for _ in range(head & 0x0F)]
            if t == 0x13:
                r.u16()
            out.append(("linear" if t == 0x10 else "radial", stops, m))
        elif 0x40 <= t <= 0x43:
            r.u16()
            r.matrix()
            out.append(("solid", (128, 128, 128, 0)))  # bitmaps: none expected in marker art
        else:
            raise ValueError("fill style type %#x" % t)
    return out


def line_styles(r, shape):
    n = r.u8()
    if n == 0xFF:
        n = r.u16()
    out = []
    for _ in range(n):
        w = r.u16()
        if shape < 4:
            out.append((w, r.rgb(shape >= 3)))
            continue
        r.align()
        _start, join, has_fill = r.ub(2), r.ub(2), r.ub(1)
        r.ub(3)
        r.ub(5)
        r.ub(1)
        r.ub(2)
        if join == 2:
            r.u16()
        if has_fill:
            f = fill_styles_one(r, shape)
            out.append((w, f[1] if f[0] == "solid" else f[1][0][1]))
        else:
            out.append((w, r.rgb(True)))
    return out


def fill_styles_one(r, shape):
    t = r.u8()
    if t == 0x00:
        return ("solid", r.rgb(True))
    m = r.matrix()
    head = r.u8()
    stops = [(r.u8(), r.rgb(True)) for _ in range(head & 0x0F)]
    if t == 0x13:
        r.u16()
    return ("linear" if t == 0x10 else "radial", stops, m)


def define_shape(code, b):
    """-> (id, {"fills": [(style, [loop, ...])], "lines": [(width, rgba, [segment list])]})"""
    shape = {2: 1, 22: 2, 32: 3, 83: 4}[code]
    r = Bits(b)
    sid = r.u16()
    r.rect()
    if shape == 4:
        r.rect()
        r.u8()
    fills, lines = fill_styles(r, shape), line_styles(r, shape)
    r.align()
    nf, nl = r.ub(4), r.ub(4)
    fill_edges = {}  # global fill index -> [edge]; edge = (start, ctrl or None, end)
    line_edges = {}
    all_fills, all_lines = list(fills), list(lines)
    base_f, base_l = 0, 0
    f0 = f1 = ln = 0
    x = y = 0
    while True:
        if r.ub(1) == 0:
            flags = r.ub(5)
            if flags == 0:
                break
            if flags & 0x01:
                n = r.ub(5)
                x, y = r.sb(n), r.sb(n)
            if flags & 0x02:
                f0 = r.ub(nf)
                f0 = base_f + f0 if f0 else 0
            if flags & 0x04:
                f1 = r.ub(nf)
                f1 = base_f + f1 if f1 else 0
            if flags & 0x08:
                ln = r.ub(nl)
                ln = base_l + ln if ln else 0
            if flags & 0x10:
                base_f, base_l = len(all_fills), len(all_lines)
                all_fills += fill_styles(r, shape)
                all_lines += line_styles(r, shape)
                r.align()
                nf, nl = r.ub(4), r.ub(4)
                f0 = f1 = ln = 0
            continue
        start = (x, y)
        if r.ub(1):  # straight
            n = r.ub(4) + 2
            if r.ub(1):
                x += r.sb(n)
                y += r.sb(n)
            elif r.ub(1):
                y += r.sb(n)
            else:
                x += r.sb(n)
            edge = (start, None, (x, y))
        else:
            n = r.ub(4) + 2
            cx, cy = x + r.sb(n), y + r.sb(n)
            x, y = cx + r.sb(n), cy + r.sb(n)
            edge = (start, (cx, cy), (x, y))
        if f1:
            fill_edges.setdefault(f1, []).append(edge)
        if f0:
            fill_edges.setdefault(f0, []).append((edge[2], edge[1], edge[0]))
        if ln:
            line_edges.setdefault(ln, []).append(edge)
    out_f = [(all_fills[i - 1], loops(e)) for i, e in sorted(fill_edges.items())]
    out_l = [(all_lines[i - 1][0], all_lines[i - 1][1], e) for i, e in sorted(line_edges.items())]
    return sid, {"fills": out_f, "lines": out_l}


def loops(edges):
    """Chain directed edges into closed loops (each a list of edges)."""
    by_start = {}
    for e in edges:
        by_start.setdefault(e[0], []).append(e)
    out = []
    while by_start:
        k = next(iter(by_start))
        cur = []
        e = by_start[k].pop()
        if not by_start[k]:
            del by_start[k]
        cur.append(e)
        while e[2] != cur[0][0] and e[2] in by_start:
            nxt = by_start[e[2]].pop()
            if not by_start[e[2]]:
                del by_start[e[2]]
            cur.append(nxt)
            e = nxt
        out.append(cur)
    return out


def path_d(edge_lists, closed=True):
    d = []
    for lp in edge_lists:
        d.append("M%d %d" % lp[0][0])
        for _s, c, e in lp:
            d.append("Q%d %d %d %d" % (c + e) if c else "L%d %d" % e)
        if closed:
            d.append("Z")
    return "".join(d)


# ------------------------------------------------------------------------------------------- sprites
def place_object(code, b):
    """PlaceObject2/3 -> (depth, char id or None, matrix or None, cxform or None)"""
    r = Bits(b)
    flags = r.u8()
    flags3 = r.u8() if code == 70 else 0
    depth = r.u16()
    if code == 70 and (flags3 & 0x08 or (flags3 & 0x10 and flags & 0x02)):
        while r.u8():  # class name
            pass
    cid = r.u16() if flags & 0x02 else None
    m = r.matrix() if flags & 0x04 else None
    cx = r.cxform(True) if flags & 0x08 else None
    return depth, cid, m, cx, bool(flags & 0x01)


class Swf:
    def __init__(self, data):
        self.shapes, self.sprites, self.exports = {}, {}, {}
        for code, b in tags(data):
            if code in (2, 22, 32, 83):
                sid, sh = define_shape(code, b)
                self.shapes[sid] = sh
            elif code == 39:
                sid = struct.unpack_from("<H", b)[0]
                self.sprites[sid] = self.first_frame(b[4:])
            elif code == 56:
                n = struct.unpack_from("<H", b)[0]
                o = 2
                for _ in range(n):
                    cid = struct.unpack_from("<H", b, o)[0]
                    o += 2
                    e = b.index(b"\0", o)
                    self.exports[b[o:e].decode("latin1").strip()] = cid
                    o = e + 1

    @staticmethod
    def first_frame(body):
        display = {}
        for code, b in tags(body, 0):
            if code in (26, 70):
                depth, cid, m, cx, move = place_object(code, b)
                old = display.get(depth, (None, None, None))
                display[depth] = (cid if cid is not None else old[0], m or old[1], cx or old[2])
            elif code == 28:  # RemoveObject2
                display.pop(struct.unpack_from("<H", b)[0], None)
            elif code == 1:  # ShowFrame
                break
        return [display[d] for d in sorted(display)]

    def svg(self, cid, defs, cx=None):
        """SVG markup (twips) for a character; gradients go into defs."""
        if cid in self.shapes:
            sh, out = self.shapes[cid], []
            for style, lps in sh["fills"]:
                out.append('<path d="%s" fill="%s"/>' % (path_d(lps), paint(style, cx, defs)))
            for w, col, edges in sh["lines"]:
                out.append(
                    '<path d="%s" fill="none" stroke="%s" stroke-width="%d"/>'
                    % (path_d([[e] for e in edges], False), color(col, cx), max(20, w))
                )
            return "".join(out)
        if cid in self.sprites:
            out = []
            for child, m, ccx in self.sprites[cid]:
                if child is None:
                    continue
                inner = self.svg(child, defs, combine(cx, ccx))
                if m and m != (1.0, 0.0, 0.0, 1.0, 0, 0):
                    inner = '<g transform="matrix(%.5g %.5g %.5g %.5g %d %d)">%s</g>' % (m + (inner,))
                out.append(inner)
            return "".join(out)
        return ""


def combine(outer, inner):
    if outer is None:
        return inner
    if inner is None:
        return outer
    (om, oa), (im, ia) = outer, inner
    return [im[i] * om[i] for i in range(4)], [ia[i] * om[i] + oa[i] for i in range(4)]


def color(rgba, cx=None):
    r, g, b, a = rgba
    if cx:
        m, ad = cx
        r, g, b, a = [max(0, min(255, v * m[i] + ad[i])) for i, v in enumerate((r, g, b, a))]
    if a >= 254:
        return "#%02x%02x%02x" % (int(r), int(g), int(b))
    return "rgba(%d,%d,%d,%.3f)" % (r, g, b, a / 255.0)


def paint(style, cx, defs):
    if style[0] == "solid":
        return color(style[1], cx)
    kind, stops, m = style
    gid = "g%d" % len(defs)
    st = "".join('<stop offset="%.3f" stop-color="%s"/>' % (ratio / 255.0, color(c, cx)) for ratio, c in stops)
    tf = 'gradientTransform="matrix(%.5g %.5g %.5g %.5g %d %d)"' % m
    if kind == "linear":
        defs.append(
            '<linearGradient id="%s" gradientUnits="userSpaceOnUse" x1="-16384" x2="16384" y1="0" y2="0" %s>%s</linearGradient>'
            % (gid, tf, st)
        )
    else:
        defs.append(
            '<radialGradient id="%s" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="16384" %s>%s</radialGradient>'
            % (gid, tf, st)
        )
    return "url(#%s)" % gid


def compose(p, c):
    """Parent matrix p applied after child matrix c."""
    a1, b1, c1, d1, x1, y1 = p
    a2, b2, c2, d2, x2, y2 = c
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * x2 + c1 * y2 + x1,
        b1 * x2 + d1 * y2 + y1,
    )


IDENT = (1.0, 0.0, 0.0, 1.0, 0, 0)


def bounds(swf, cid, m=IDENT, box=None):
    """[minx, miny, maxx, maxy] in twips of a character's art (control points included: slightly generous).
    Fully transparent fills are left out: the game's own marker art has an invisible click area around some
    icons, twice their size."""
    box = box if box is not None else [1e18, 1e18, -1e18, -1e18]
    if cid in swf.shapes:
        sh = swf.shapes[cid]
        seen = [lps for s, lps in sh["fills"] if not (s and s[0] == "solid" and s[1][3] == 0)]
        edges = [e for lps in seen for lp in lps for e in lp] + [e for *_x, es in sh["lines"] for e in es]
        for s, c, e in edges:
            for pt in (s, e) + ((c,) if c else ()):
                x = m[0] * pt[0] + m[2] * pt[1] + m[4]
                y = m[1] * pt[0] + m[3] * pt[1] + m[5]
                box[0], box[1], box[2], box[3] = min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)
    elif cid in swf.sprites:
        for child, cm, _cx in swf.sprites[cid]:
            if child is not None:
                bounds(swf, child, compose(m, cm or IDENT), box)
    return box


def symbol_svg(swf, name):
    """A standalone SVG for an exported symbol, cropped to its art, or None if the name is unknown."""
    cid = swf.exports.get(name)
    if cid is None:
        return None
    defs = []
    body = swf.svg(cid, defs)
    x0, y0, x1, y1 = bounds(swf, cid)
    if x0 > x1:
        return None
    pad = 0.04 * max(x1 - x0, y1 - y0)
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%d %d %d %d">%s%s</svg>' % (
        x0 - pad,
        y0 - pad,
        x1 - x0 + 2 * pad,
        y1 - y0 + 2 * pad,
        "<defs>%s</defs>" % "".join(defs) if defs else "",
        body,
    )
