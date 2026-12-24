"""Font SDF `.binfnt` của Northlight (Remedy: Control...) và cách thêm chữ tiếng Việt.

Cấu trúc (bản 7, little-endian):
    u32 version, u32 n_vert, n_vert × (x, y, u, v) float     – mỗi chữ một hình chữ nhật 4 đỉnh (x, y theo em, y hướng lên)
    u32 n_idx, n_idx × u16                                   – mỗi chữ 6 chỉ số (0,1,2,0,2,3) tính từ đỉnh đầu của chữ
    u32 n_glyph, n_glyph × (4 × u16, 9 × float)              – đỉnh đầu, số đỉnh, chỉ số đầu, số chỉ số, số đo chữ
    65536 × u16                                              – bảng mã: ký tự BMP → chỉ số chữ (0 = không có)
    u32 n_kern, n_kern × (u16, u16, float)                   – kerning
    u32, u32, ảnh DDS (R16F một kênh)                        – trường khoảng cách: texel, dương ở ngoài, quá ~8 là NaN

Chữ Việt được ghép: giữ nguyên chữ gốc của font trong atlas (a, e, o...), thêm dấu lấy từ một font TrueType có đủ chữ
Việt (font khác trong game hoặc Noto): vẽ chữ có dấu và chữ gốc của font đó, phần chênh lệch là dấu (cả móc ơ ư và gạch
đ). Dấu được co theo chiều cao chữ của font game, đặt theo mép trên (dấu trên) / mép dưới (dấu nặng) / mép trái-phải
(móc, gạch Đ) của chữ gốc, đổi sang trường khoảng cách rồi hợp với chữ gốc (min). Atlas được nới cao để chứa chữ mới.
"""
from __future__ import annotations

import functools
import io
import math
import struct
import unicodedata
from dataclasses import dataclass, field

INF = 1e20
THIN = 0.85                 # nét font mảnh hơn nét dấu dưới mức này thì làm mảnh dấu
NAN = float("nan")
VI = ("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
      "ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ")


@dataclass
class BinFnt:
    version: int
    verts: list            # [x, y, u, v]
    idx: list
    glyphs: list           # [fv, nv, fi, ni, f0..f8]
    cmap: list             # 65536
    kern: bytes            # nguyên khối (u32 n + bản ghi)
    pre_dds: bytes         # 8 byte trước DDS
    dds_head: bytearray    # 128 byte
    w: int
    h: int
    atlas: list            # float, h*w
    tail: bytes = b""


def read(b: bytes) -> BinFnt:
    ver, nv = struct.unpack_from("<II", b, 0)
    p = 8
    verts = [list(struct.unpack_from("<4f", b, p + 16 * i)) for i in range(nv)]
    p += 16 * nv
    ni = struct.unpack_from("<I", b, p)[0]
    idx = list(struct.unpack_from(f"<{ni}H", b, p + 4))
    p += 4 + 2 * ni
    ng = struct.unpack_from("<I", b, p)[0]
    p += 4
    glyphs = [list(struct.unpack_from("<4H9f", b, p + 44 * i)) for i in range(ng)]
    p += 44 * ng
    cmap = list(struct.unpack_from("<65536H", b, p))
    p += 131072
    nk = struct.unpack_from("<I", b, p)[0]
    kern = b[p:p + 4 + 8 * nk]
    p += 4 + 8 * nk
    pre = b[p:p + 8]
    p += 8
    if b[p:p + 4] != b"DDS ":
        raise ValueError("không thấy ảnh DDS trong .binfnt")
    head = bytearray(b[p:p + 128])
    h, w = struct.unpack_from("<II", head, 12)
    fourcc = struct.unpack_from("<I", head, 84)[0]
    if fourcc != 111:                                   # D3DFMT_R16F
        raise ValueError(f"atlas không phải R16F (mã {fourcc})")
    atlas = list(struct.unpack_from(f"<{w * h}e", b, p + 128))
    tail = b[p + 128 + 2 * w * h:]
    return BinFnt(ver, verts, idx, glyphs, cmap, kern, pre, head, w, h, atlas, tail)


def write(f: BinFnt) -> bytes:
    out = [struct.pack("<II", f.version, len(f.verts))]
    out += [struct.pack("<4f", *v) for v in f.verts]
    out.append(struct.pack(f"<I{len(f.idx)}H", len(f.idx), *f.idx))
    out.append(struct.pack("<I", len(f.glyphs)))
    out += [struct.pack("<4H9f", *g) for g in f.glyphs]
    out.append(struct.pack("<65536H", *f.cmap))
    out.append(f.kern)
    out.append(f.pre_dds)
    head = bytearray(f.dds_head)
    struct.pack_into("<II", head, 12, f.h, f.w)
    out.append(bytes(head))
    out.append(struct.pack(f"<{f.w * f.h}e", *f.atlas))
    out.append(f.tail)
    return b"".join(out)


def has_vietnamese(f: BinFnt) -> bool:
    return all(f.cmap[ord(c)] for c in "ệơưđ")


# ------------------------------------------------------------------ trường khoảng cách (Felzenszwalb-Huttenlocher)
def _edt1(f: list[float]) -> list[float]:
    n = len(f)
    d = [0.0] * n
    v = [0] * n
    z = [0.0] * (n + 1)
    k = 0
    v[0], z[0], z[1] = 0, -INF, INF
    for q in range(1, n):
        if f[q] >= INF:
            continue
        while True:
            r = v[k]
            if f[r] >= INF:
                s = -INF
            else:
                s = ((f[q] + q * q) - (f[r] + r * r)) / (2 * q - 2 * r)
            if s <= z[k] and k > 0:
                k -= 1
                continue
            if f[r] >= INF:
                v[k] = q
                z[k], z[k + 1] = -INF, INF
            else:
                k += 1
                v[k], z[k], z[k + 1] = q, s, INF
            break
    if f[v[0]] >= INF:
        return [INF] * n
    k = 0
    for q in range(n):
        while z[k + 1] < q:
            k += 1
        r = v[k]
        d[q] = (q - r) ** 2 + f[r]
    return d


def _edt(mask: list[list[bool]], target: bool) -> list[list[float]]:
    h, w = len(mask), len(mask[0])
    g = [[0.0 if mask[y][x] == target else INF for x in range(w)] for y in range(h)]
    for x in range(w):
        col = _edt1([g[y][x] for y in range(h)])
        for y in range(h):
            g[y][x] = col[y]
    return [[math.sqrt(v) if v < INF else INF for v in _edt1(row)] for row in g]


def sdf(mask: list[list[bool]]) -> list[list[float]]:
    """Khoảng cách có dấu (pixel), dương ở ngoài."""
    to_in, to_out = _edt(mask, True), _edt(mask, False)
    h, w = len(mask), len(mask[0])
    return [[(-(to_out[y][x] - 0.5) if mask[y][x] else to_in[y][x] - 0.5) for x in range(w)] for y in range(h)]


# ------------------------------------------------------------------ dấu từ font TrueType
def _mask(img) -> list[list[bool]]:
    w, h = img.size
    px = img.load()
    return [[px[x, y] >= 128 for x in range(w)] for y in range(h)]


def _bbox(m) -> tuple[int, int, int, int] | None:
    ys = [y for y, row in enumerate(m) if any(row)]
    if not ys:
        return None
    xs = [x for x in range(len(m[0])) if any(m[y][x] for y in ys)]
    return xs[0], ys[0], xs[-1] + 1, ys[-1] + 1


def _components(m) -> list[list[tuple[int, int]]]:
    h, w = len(m), len(m[0])
    seen = [[False] * w for _ in range(h)]
    out = []
    for y in range(h):
        for x in range(w):
            if m[y][x] and not seen[y][x]:
                comp, st = [], [(x, y)]
                seen[y][x] = True
                while st:
                    cx, cy = st.pop()
                    comp.append((cx, cy))
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < w and 0 <= ny < h and m[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            st.append((nx, ny))
                out.append(comp)
    return out


def base_of(ch: str) -> str:
    if ch in "đĐ":
        return "d" if ch == "đ" else "D"
    return unicodedata.normalize("NFD", ch)[0]


class Donor:
    """Font TrueType có đủ chữ Việt, vẽ ở cỡ lớn để lấy dấu."""

    def __init__(self, data: bytes, size: int = 256):
        from PIL import ImageFont
        self.font = ImageFont.truetype(io.BytesIO(data), size)
        self.size = size
        self.marks = functools.lru_cache(maxsize=None)(self.marks)      # nhiều font dùng chung một bộ dấu
        self.render = functools.lru_cache(maxsize=32)(self.render)

    def render(self, ch: str):
        from PIL import Image, ImageDraw
        s = self.size
        img = Image.new("L", (s * 2, s * 2), 0)
        ImageDraw.Draw(img).text((s // 2, int(s * 1.4)), ch, font=self.font, fill=255, anchor="ls")
        return _mask(img)

    @functools.cached_property
    def stem(self) -> float:
        """Độ dày nét đứng (px vẽ), đo giữa chữ l."""
        m = self.render("l")
        _x0, y0, _x1, y1 = _bbox(m)
        return float(sum(m[(y0 + y1) // 2]))

    def marks(self, ch: str, base: str):
        """-> (khung chữ gốc, các thành phần dấu [(mặt nạ, x0, y0)]) trong tọa độ ảnh vẽ."""
        from PIL import Image, ImageFilter
        b = self.render(base)
        c = self.render(ch)
        bb = _bbox(b)
        if bb is None or _bbox(c) is None:
            return None
        h, w = len(b), len(b[0])
        bi = Image.new("L", (w, h))
        bi.putdata([255 if v else 0 for row in b for v in row])
        dil = _mask(bi.filter(ImageFilter.MaxFilter(5)))
        diff = [[c[y][x] and not dil[y][x] for x in range(w)] for y in range(h)]
        comps = [p for p in _components(diff) if len(p) > self.size * self.size // 4000]
        out = []
        for comp in comps:
            xs, ys = [p[0] for p in comp], [p[1] for p in comp]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs) + 1, max(ys) + 1
            # lấy lại phần chữ có dấu trong khung (kể cả viền bị nở), bỏ phần thuộc chữ gốc
            m = [[c[y][x] and (diff[y][x] or not b[y][x]) for x in range(x0, x1)] for y in range(y0, y1)]
            out.append((m, x0, y0))
        return bb, out


def _half_stroke(sd: list[list[float]]) -> float:
    """Nửa độ dày nét (px): trung vị độ sâu dọc theo sống nét (điểm sâu nhất so với các điểm kề)."""
    ridge = []
    for y in range(1, len(sd) - 1):
        for x in range(1, len(sd[0]) - 1):
            v = sd[y][x]
            if v < 0 and v <= min(sd[y - 1][x], sd[y + 1][x], sd[y][x - 1], sd[y][x + 1]):
                ridge.append(-v)
    ridge.sort()
    return ridge[len(ridge) // 2] if ridge else 0.0


def _thin(big: list[list[bool]], base: list[list[bool]], ox: int, oy: int, ratio: float) -> list[list[float]]:
    """Trường khoảng cách của dấu sau khi làm nét mảnh còn `ratio` lần. Dấu dính vào chữ gốc (móc ơ ư, gạch đ) được nối
    thêm một đoạn vào chữ gốc trước khi làm mảnh để không bị hở. (ox, oy): gốc của `big` trong ảnh vẽ."""
    sd = sdf(big)
    delta = _half_stroke(sd) * (1 - ratio)
    k = delta + 1
    near = [(x, y, sd[y][x]) for y in range(len(big)) for x in range(len(big[0]))
            if 0 < sd[y][x] <= k and 0 <= y + oy < len(base) and 0 <= x + ox < len(base[0]) and base[y + oy][x + ox]]
    if any(d <= 1 for _x, _y, d in near):
        big = [row[:] for row in big]
        for x, y, _d in near:
            big[y][x] = True
        sd = sdf(big)
    return [[v + delta for v in row] for row in sd]


# ------------------------------------------------------------------ ghép chữ vào atlas
@dataclass
class Cell:
    x0: int
    y0: int
    x1: int
    y1: int
    data: list = field(default_factory=list)     # h × w float (NaN = xa)


def _glyph_cell(f: BinFnt, g: list) -> tuple[Cell, list]:
    vs = f.verts[g[0]:g[0] + g[1]]
    us = [v[2] for v in vs]
    ws = [v[3] for v in vs]
    x0, x1 = round(min(us) * f.w), round(max(us) * f.w)
    y0, y1 = round(min(ws) * f.h), round(max(ws) * f.h)
    data = [f.atlas[y * f.w + x0:y * f.w + x1] for y in range(y0, y1)]
    return Cell(x0, y0, x1, y1, data), vs


def _ink(cell: Cell) -> tuple[int, int, int, int] | None:
    m = [[(not math.isnan(v)) and v < 0 for v in row] for row in cell.data]
    return _bbox(m)


def _drop_top_component(cell: Cell) -> Cell:
    """Bỏ dấu chấm của chữ i (thành phần phía trên cùng) trước khi thêm dấu."""
    m = [[(not math.isnan(v)) and v < 0 for v in row] for row in cell.data]
    comps = _components(m)
    if len(comps) < 2:
        return cell
    top = min(comps, key=lambda c: min(p[1] for p in c))
    ys = {p[1] for p in top}
    xs = {p[0] for p in top}
    y0, y1, x0, x1 = min(ys) - 9, max(ys) + 2, min(xs) - 9, max(xs) + 10
    rest = [p for c in comps if c is not top for p in c]
    rest_top = min(p[1] for p in rest)
    y1 = min(y1 + 8, rest_top - 1)
    data = [row[:] for row in cell.data]
    for y in range(max(0, y0), min(len(data), y1)):
        for x in range(max(0, x0), min(len(data[0]), x1)):
            data[y][x] = NAN
    return Cell(cell.x0, cell.y0, cell.x1, cell.y1, data)


class Builder:
    def __init__(self, f: BinFnt, donor: Donor):
        self.f, self.d = f, donor
        self.cells: dict[str, tuple[Cell, list, list]] = {}
        self.spread = 8.0

    def base(self, ch: str):
        gi = self.f.cmap[ord(ch)]
        if not gi:
            return None
        g = self.f.glyphs[gi]
        cell, vs = _glyph_cell(self.f, g)
        return cell, vs, g

    def _ref_height(self, upper: bool) -> tuple[float, float] | None:
        ref = "H" if upper else "x"
        b = self.base(ref)
        if not b:
            return None
        ia = _ink(b[0])
        dm = self.d.render(ref)
        idb = _bbox(dm)
        if not ia or not idb:
            return None
        return ia[3] - ia[1], idb[3] - idb[1]

    @functools.cached_property
    def stem(self) -> float | None:
        """Độ dày nét đứng của font (px atlas), đo giữa chữ l; None nếu không đo được."""
        b = self.base("l")
        ink = _ink(b[0]) if b else None
        if not ink:
            return None
        row = [self.spread if math.isnan(v) else v for v in b[0].data[(ink[1] + ink[3]) // 2]]
        width = 0.0
        for a, c in zip(row, row[1:]):                    # phần âm (trong nét) của từng đoạn, nội suy ở mép
            width += 1.0 if a < 0 and c < 0 else min(a, c) / (min(a, c) - max(a, c)) if (a < 0) != (c < 0) else 0.0
        return width or None

    def build(self, ch: str):
        """-> (Cell mới, đỉnh quad mới [x0,y0,x1,y1] theo em, bản ghi chữ gốc, độ cao thêm phía trên theo em)."""
        bch = base_of(ch)
        b = self.base(bch)
        if not b:
            return None
        cell, vs, g = b
        dotless = bch in "iI" and bch == "i" and ch not in "ịỊ"
        if dotless:
            cell = _drop_top_component(cell)
        rh = self._ref_height(ch.isupper())
        if not rh:
            return None
        s = rh[0] / rh[1]                                  # px atlas / px vẽ
        dbase = "ı" if dotless else bch
        r = self.d.marks(ch, dbase)
        if not r:
            return None
        dbb, comps = r
        ia = _ink(cell)
        if not ia:
            return None
        # tọa độ trong ô gốc (px) của khung mực chữ gốc
        ax0, ay0, ax1, ay1 = ia
        dx0, dy0, dx1, dy1 = dbb
        dcx, acx = (dx0 + dx1) / 2, (ax0 + ax1) / 2
        dcy = (dy0 + dy1) / 2
        pad = int(self.spread) + 1
        ratio = self.stem / (self.d.stem * s) if self.stem else 1.0      # font mảnh: dấu cũng phải mảnh theo
        placed = []                                        # (mặt nạ, ox, oy, mx0, my0): px ô gốc = ox + x*s
        for m, mx0, my0 in comps:
            h, w = len(m), len(m[0])
            cx, cy = mx0 + w / 2, my0 + h / 2
            fx = (cx - dx0) / max(1, dx1 - dx0)
            if fx < 0.3 and ch in "Đđ":
                ox = ax0 + (mx0 - dx0) * s
            elif fx > 0.7:
                ox = ax1 + (mx0 - dx1) * s
            else:
                ox = acx + (mx0 - dcx) * s
            if cy > dcy and my0 > dy0 + (dy1 - dy0) * 0.6:   # dưới chân (dấu nặng)
                oy = ay1 + (my0 - dy1) * s
            else:
                oy = ay0 + (my0 - dy0) * s
            placed.append((m, ox, oy, mx0, my0))
        if ratio < THIN and ch in "đĐ" and len(placed) > 1:  # hai đầu gạch cách nhau bởi nét dày của font mẫu: nối liền
            left, right = min(placed, key=lambda q: q[1]), max(placed, key=lambda q: q[1])
            n = round((right[1] - left[1]) / s) + len(right[0][0])
            placed = [([[True] * n for _ in left[0]], *left[1:])]
        # ô mới = ô gốc ∪ vùng dấu (+ lề trường khoảng cách)
        H0, W0 = len(cell.data), len(cell.data[0])
        nx0, ny0, nx1, ny1 = 0.0, 0.0, float(W0), float(H0)
        for m, ox, oy, mx0, my0 in placed:
            nx0 = min(nx0, ox - pad)
            ny0 = min(ny0, oy - pad)
            nx1 = max(nx1, ox + len(m[0]) * s + pad)
            ny1 = max(ny1, oy + len(m) * s + pad)
        L, T = math.floor(nx0), math.floor(ny0)
        R, B = math.ceil(nx1), math.ceil(ny1)
        W, H = R - L, B - T
        data = [[NAN] * W for _ in range(H)]
        for y in range(H0):
            row = cell.data[y]
            data[y - T][-L:-L + W0] = row
        for m, ox, oy, mx0, my0 in placed:
            pd = int(math.ceil(pad / s))
            mh, mw = len(m), len(m[0])
            big = [[False] * (mw + 2 * pd) for _ in range(mh + 2 * pd)]
            for y in range(mh):
                big[y + pd][pd:pd + mw] = m[y]
            sd = _thin(big, self.d.render(dbase), mx0 - pd, my0 - pd, ratio) if ratio < THIN else sdf(big)
            bh, bw = len(big), len(big[0])
            # vùng px ô mới
            gx0, gy0 = ox - pd * s, oy - pd * s
            for py in range(max(0, math.floor(gy0) - T), min(H, math.ceil(gy0 + bh * s) - T)):
                for px in range(max(0, math.floor(gx0) - L), min(W, math.ceil(gx0 + bw * s) - L)):
                    sx = (px + L + 0.5 - gx0) / s - 0.5
                    sy = (py + T + 0.5 - gy0) / s - 0.5
                    ix, iy = round(sx), round(sy)
                    if 0 <= ix < bw and 0 <= iy < bh:
                        v = sd[iy][ix] * s
                        if v > self.spread:
                            continue
                        old = data[py][px]
                        if math.isnan(old) or v < old:
                            data[py][px] = v
        new = Cell(0, 0, W, H, data)
        # quad: ô gốc (px) ↔ em
        qx0, qx1 = min(v[0] for v in vs), max(v[0] for v in vs)
        qy0, qy1 = min(v[1] for v in vs), max(v[1] for v in vs)
        sx_em = (qx1 - qx0) / W0
        sy_em = (qy1 - qy0) / H0
        quad = [qx0 + L * sx_em, qy1 - B * sy_em + (H0 - H0) * sy_em, qx0 + R * sx_em, qy1 - T * sy_em]
        quad[1] = qy1 - (B) * sy_em                       # đáy ô mới (y lên)
        quad[3] = qy1 - T * sy_em                         # đỉnh ô mới
        extra_top = max(0.0, -T) * sy_em
        return new, quad, g, extra_top


@functools.lru_cache(maxsize=2)
def _donor(data: bytes) -> Donor:
    return Donor(data)


def add_vietnamese(f: BinFnt, donor_ttf: bytes, chars: str = VI, log=lambda m: None, spread: float = 8.0) -> list[str]:
    """Thêm chữ Việt còn thiếu vào font (sửa tại chỗ). Trả về các chữ đã thêm."""
    donor = _donor(donor_ttf)
    bld = Builder(f, donor)
    bld.spread = spread
    made = []
    for ch in chars:
        if f.cmap[ord(ch)]:
            continue
        try:
            r = bld.build(ch)
        except Exception:                                  # chữ lạ: bỏ qua, giữ nguyên font
            r = None
        if r:
            made.append((ch, r))
    if not made:
        return []
    # xếp ô mới thành hàng phía dưới atlas cũ
    W = f.w
    x = y = rowh = 0
    pos = []
    for ch, (cell, quad, g, extra) in made:
        cw, chh = len(cell.data[0]), len(cell.data)
        if x + cw > W:
            x, y, rowh = 0, y + rowh + 1, 0
        pos.append((x, y))
        x += cw + 1
        rowh = max(rowh, chh)
    add_h = y + rowh + 1
    add_h += (-add_h) % 4
    old_h = f.h
    new_h = old_h + add_h
    fill = NAN                                            # như phần đệm quanh ô chữ gốc
    f.atlas += [fill] * (W * add_h)
    for v in f.verts:                                      # tọa độ ảnh cũ co theo chiều cao mới
        v[3] = v[3] * old_h / new_h
    f.h = new_h
    for (ch, (cell, quad, g, extra)), (px, py) in zip(made, pos):
        cw, chh = len(cell.data[0]), len(cell.data)
        top = old_h + py
        for yy in range(chh):
            row = cell.data[yy]
            base = (top + yy) * W + px
            f.atlas[base:base + cw] = row
        u0, u1 = px / W, (px + cw) / W
        v0, v1 = top / new_h, (top + chh) / new_h        # v0 = đỉnh ô (y ảnh nhỏ)
        x0, y0, x1, y1 = quad
        fv, fi = len(f.verts), len(f.idx)
        f.verts += [[x0, y0, u0, v1], [x1, y0, u1, v1], [x1, y1, u1, v0], [x0, y1, u0, v0]]
        f.idx += [0, 1, 2, 0, 2, 3]
        rec = list(g)
        rec[0], rec[1], rec[2], rec[3] = fv, 4, fi, 6
        rec[10] = g[10] + extra
        rec[12] = g[12] + extra
        f.glyphs.append(rec)
        f.cmap[ord(ch)] = len(f.glyphs) - 1
    return [ch for ch, _ in made]
