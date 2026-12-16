"""Font SMF3 (engine Santa Monica Studio): thêm chữ tiếng Việt vào font distance-field có sẵn trong r_lang_*.wad.

Mục "SMF_n" (dữ liệu bắt đầu bằng "SMF3"):
    0x04 tên font (64 byte)        0x44 f32      0x48 u16 rộng atlas, 0x4a u16 cao atlas
    0x50 u16 số glyph              0x58 u16 số mục kerning
    0x5a bản ghi glyph, 24 byte mỗi glyph, xếp tăng dần theo mã ký tự:
        u16 x, u16 y        vị trí khung nét trên atlas (đơn vị 1/8 px)
        u16 top, s16 bottom  khung nét cao trên / sâu dưới chân chữ (1/8 px), cao khung = top + bottom
        s16 lsb, u16 w, u16 adv, u16 0
        u32 mã ký tự, u16 số kerning, u16 vị trí kerning (kerning của cặp mà glyph này đứng trước)
    rồi bảng kerning: u16 mã ký tự đứng sau, s16 lượng dịch.
Texture: mục tag 29 tên "<tên font viết thường>_<ngôn ngữ>" = điểm ảnh 8-bit tuyến tính (distance field: càng
    sáng càng nằm trong nét) + 12 byte cuối; mục tag 1 cùng tên chứa header GNF (kích thước dữ liệu, rộng/cao, hash).

Cách thêm chữ: không vẽ font mới mà ghép từ chính các glyph có sẵn trong distance-field (hợp hai hình = lấy max):
    dấu sắc/huyền/ngã = phần chênh giữa cặp có sẵn (é - e, ò - o, ã - a); dấu mũ = dấu móc ngược (č - c) lật dọc;
    dấu nặng = "."; móc ơ/ư = "’" xoay 180°; gạch đ = "-" rút ngắn. Dấu trăng / hỏi nếu font không có cặp nguồn thì
    vẽ hình vector rồi tính distance field cùng thông số (E, K), nét dày bằng dấu sắc của font.
    Glyph "ô thiếu chữ" (nhiều mã dùng chung một hình hộp) bị coi như không có.
    Glyph mới đặt vào phần atlas nới thêm phía dưới (gấp đôi chiều cao); glyph cũ giữ nguyên vị trí.
Không rẽ nhánh theo tên game/font: chọn nguồn dấu theo những glyph font đang có.
"""
from __future__ import annotations

import hashlib
import math
import struct
import unicodedata
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw, ImageStat

TEX_TAG = 29
DESC_TAG = 1
HEAD = 0x5a
REC = 24
E = 127          # biên nét khi game vẽ (đo trên font gốc: khung glyph nằm trong đường 82 ~2.7 px; tăng ~16.7/px)
K = 16.7
PAD = 12         # vùng đệm (px) quanh khung nét khi cắt glyph khỏi atlas
GAP = 4          # khoảng trống giữa các ô khi xếp glyph mới
TRIM = 10        # bỏ viền có trường < TRIM (cách biên nét > ~4 px, không hiện)

GRAVE, ACUTE, CIRC, TILDE, BREVE, HOOK, HORN, DOT = ("̀", "́", "̂", "̃", "̆",
                                                     "̉", "̛", "̣")
TONES = ("", GRAVE, ACUTE, HOOK, TILDE, DOT)


def vietnamese_chars() -> list[str]:
    out = []
    for base in ("a", "a" + BREVE, "a" + CIRC, "e", "e" + CIRC, "i", "o", "o" + CIRC, "o" + HORN,
                 "u", "u" + HORN, "y"):
        for tone in TONES:
            for b in (base, base.upper()):
                c = unicodedata.normalize("NFC", b + tone)
                if len(c) == 1 and c not in out:
                    out.append(c)
    return out + ["đ", "Đ"]


VI_CHARS = vietnamese_chars()


# ------------------------------------------------------------------ SMF3
@dataclass
class Glyph:
    code: int
    x: int
    y: int
    top: int
    bottom: int
    lsb: int
    w: int
    adv: int

    def box(self) -> tuple[float, float, float, float]:
        return self.x / 8, self.y / 8, (self.x + self.w) / 8, (self.y + self.top + self.bottom) / 8


@dataclass
class Smf:
    head: bytearray
    glyphs: dict[int, Glyph]
    kern: dict[int, list[tuple[int, int]]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.head[4:0x44].split(b"\0")[0].decode("latin1")

    @property
    def size(self) -> tuple[int, int]:
        return struct.unpack_from("<HH", self.head, 0x48)


def parse_smf(d: bytes) -> Smf:
    if d[:4] != b"SMF3" or len(d) < HEAD:
        raise ValueError("không phải SMF3")
    n, = struct.unpack_from("<H", d, 0x50)
    nk, = struct.unpack_from("<H", d, 0x58)
    end = HEAD + REC * n
    if end + 4 * nk != len(d):
        raise ValueError("SMF3 có bố cục khác")
    table = [struct.unpack_from("<Hh", d, end + 4 * i) for i in range(nk)]
    glyphs, runs = {}, []
    for i in range(n):
        x, y, top, bottom, lsb, w, adv, _, code, kc, ks = struct.unpack_from("<HHHhhHHHIHH", d, HEAD + REC * i)
        glyphs[code] = Glyph(code, x, y, top, bottom, lsb, w, adv)
        if kc:
            runs.append((ks, code, table[ks:ks + kc]))
    kern = {code: pairs for _, code, pairs in sorted(runs)}     # giữ thứ tự bảng gốc -> ghi lại y hệt
    return Smf(bytearray(d[:HEAD]), glyphs, kern)


def dump_smf(s: Smf) -> bytes:
    recs, table, start = bytearray(), [], {}
    for c, pairs in s.kern.items():
        if pairs and c in s.glyphs:
            start[c] = len(table)
            table += pairs
    for c in sorted(s.glyphs):
        g = s.glyphs[c]
        k = len(s.kern.get(c, [])) if c in start else 0
        recs += struct.pack("<HHHhhHHHIHH", g.x, g.y, g.top, g.bottom, g.lsb, g.w, g.adv, 0, c,
                            k, start.get(c, 0))
    head = bytearray(s.head)
    struct.pack_into("<H", head, 0x50, len(s.glyphs))
    struct.pack_into("<H", head, 0x58, len(table))
    return bytes(head) + bytes(recs) + b"".join(struct.pack("<Hh", a, b) for a, b in table)


# ------------------------------------------------------------------ texture GNF
def gnf_size(desc: bytes) -> tuple[int, int, int] | None:
    """-> (vị trí "GNF ", rộng, cao) nếu header là texture 2D đọc được."""
    g = desc.find(b"GNF ")
    if g < 4 or len(desc) < g + 0x1c:
        return None
    dw, = struct.unpack_from("<I", desc, g + 0x18)
    return g, (dw & 0x3fff) + 1, ((dw >> 14) & 0x3fff) + 1


def set_gnf_size(desc: bytes, height: int, data: bytes) -> bytes:
    g, w, _ = gnf_size(desc)
    out = bytearray(desc)
    size = len(data) - 12 if len(data) % 0x10000 == 12 else len(data)
    dw, = struct.unpack_from("<I", out, g + 0x18)
    dw = (dw & ~(0x3fff << 14)) | ((height - 1) << 14)
    struct.pack_into("<I", out, g + 0x18, dw)
    struct.pack_into("<I", out, g + 0x0c, size)
    struct.pack_into("<H", out, g - 2, size >> 16)
    u = out.find(b"USER", g)
    if u > 0 and u + 16 <= len(out):            # hash nội dung 8 byte: đổi theo dữ liệu mới (như công cụ gốc)
        out[u + 8:u + 16] = hashlib.blake2b(data, digest_size=8).digest()
    return bytes(out)


# ------------------------------------------------------------------ ảnh glyph
@dataclass
class Piece:
    """Ảnh distance-field + vị trí góc trái trên trong hệ toạ độ đang dùng (px)."""
    img: Image.Image
    x: int
    y: int

    def ink(self) -> tuple[int, int, int, int] | None:
        bb = self.img.point(lambda v: 255 if v > E else 0).getbbox()
        return None if bb is None else (bb[0] + self.x, bb[1] + self.y, bb[2] + self.x, bb[3] + self.y)


def _same(a: Image.Image, b: Image.Image) -> bool:
    """Hai ảnh glyph gần như trùng (cho phép lệch 1 px): <= 0.2% điểm ảnh chênh > 30."""
    w, h = min(a.width, b.width) - 2, min(a.height, b.height) - 2
    if w <= 0 or h <= 0:
        return False
    core = a.crop((1, 1, 1 + w, 1 + h))
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            diff = ImageChops.difference(core, b.crop((dx, dy, dx + w, dy + h)))
            if sum(diff.histogram()[30:]) <= 0.002 * w * h:
                return True
    return False


def _dist(px: float, py: float, b) -> float:
    dx = max(b[0] - px, 0, px - b[2])
    dy = max(b[1] - py, 0, py - b[3])
    return dx * dx + dy * dy


class FontAtlas:
    def __init__(self, smf: Smf, pixels: bytes):
        self.smf = smf
        self.w, self.h = smf.size
        self.img = Image.frombytes("L", (self.w, self.h), bytes(pixels[:self.w * self.h]))
        # trường của nét lệch theo lsb (đo trên atlas gốc): dùng khung đã dịch để chia vùng giữa các glyph
        self.zones = {c: self._zone(g) for c, g in smf.glyphs.items() if g.w and g.top + g.bottom > 0}
        self.cache: dict[int, Piece] = {}
        self.tofu = self._tofu()

    def _tofu(self) -> set[int]:
        """Mã trỏ tới hình "thiếu chữ": >= 3 glyph ngoài ASCII cùng kích thước và cùng ảnh."""
        groups: dict[tuple, list[int]] = {}
        for c, g in self.smf.glyphs.items():
            if c > 0x7e and g.w:
                groups.setdefault((g.w, g.top, g.bottom, g.adv), []).append(c)
        out = set()
        for codes in groups.values():
            if len(codes) < 3:
                continue
            crops = [self._box_img(c, 1) for c in codes[:3]]
            if all(_same(crops[0], c) for c in crops[1:]):
                out.update(codes)
        return out

    def _box_img(self, c: int, m: int) -> Image.Image:
        x0, y0, x1, y1 = self.smf.glyphs[c].box()
        x0, y0 = round(x0) - m, round(y0) - m
        return self.img.crop((x0, y0, x0 + round(x1 - self.smf.glyphs[c].box()[0]) + 2 * m,
                              y0 + round(y1 - self.smf.glyphs[c].box()[1]) + 2 * m))

    @staticmethod
    def _zone(g: Glyph):
        x0, y0, x1, y1 = g.box()
        s = g.lsb / 8
        return x0 + min(s, 0), y0, x1 + max(s, 0), y1

    def crop(self, ch: str) -> Piece | None:
        """Ảnh glyph (đã bỏ phần trường của glyph bên cạnh), toạ độ = toạ độ atlas."""
        c = ord(ch)
        if c in self.cache:
            return self.cache[c]
        z = self.zones.get(c)
        if z is None:
            return None
        x0 = max(0, math.floor(z[0]) - PAD)
        y0 = max(0, math.floor(z[1]) - PAD)
        x1 = min(self.w, math.ceil(z[2]) + PAD)
        y1 = min(self.h, math.ceil(z[3]) + PAD)
        img = self.img.crop((x0, y0, x1, y1))
        near = [b for k, b in self.zones.items() if k != c and b[0] < x1 + PAD and b[2] > x0 - PAD
                and b[1] < y1 + PAD and b[3] > y0 - PAD]
        if near:
            px = img.load()
            for j in range(y1 - y0):
                for i in range(x1 - x0):
                    if px[i, j]:
                        p, q = x0 + i + 0.5, y0 + j + 0.5
                        own = _dist(p, q, z)
                        if any(_dist(p, q, b) < own for b in near):
                            px[i, j] = 0
        piece = Piece(img, x0, y0)
        self.cache[c] = piece
        return piece


def _shift(p: Piece, dx: int, dy: int) -> Piece:
    return Piece(p.img, p.x + dx, p.y + dy)


def _union(pieces: list[Piece]) -> Piece:
    x0 = min(p.x for p in pieces)
    y0 = min(p.y for p in pieces)
    x1 = max(p.x + p.img.width for p in pieces)
    y1 = max(p.y + p.img.height for p in pieces)
    out = Image.new("L", (x1 - x0, y1 - y0))
    for p in pieces:
        layer = Image.new("L", out.size)
        layer.paste(p.img, (p.x - x0, p.y - y0))
        out = ImageChops.lighter(out, layer)
    return Piece(out, x0, y0)


def _trim(p: Piece) -> Piece:
    """Bỏ viền toàn 0 (trường đã về 0) để xếp atlas gọn."""
    bb = p.img.point(lambda v: 255 if v > TRIM else 0).getbbox()
    return p if bb is None else Piece(p.img.crop(bb), p.x + bb[0], p.y + bb[1])


def _align(src: Piece, base: Piece, guess: tuple[int, int], rows: tuple[int, int] | None = None) -> tuple[int, int]:
    """Dịch base cho khớp phần thân trong src (dò quanh vị trí đoán ±3 px)."""
    best, arg = None, guess
    bi = base.ink()
    if bi is None:
        return guess
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            ox, oy = guess[0] + dx, guess[1] + dy
            box = (bi[0] + ox - src.x, bi[1] + oy - src.y, bi[2] + ox - src.x, bi[3] + oy - src.y)
            if rows:
                box = (box[0], max(box[1], rows[0] - src.y), box[2], box[3])
            if box[0] < 0 or box[1] < 0 or box[2] > src.img.width or box[3] > src.img.height or box[3] <= box[1]:
                continue
            a = src.img.crop(box)
            b = base.img.crop((box[0] + src.x - ox - base.x, box[1] + src.y - oy - base.y,
                               box[2] + src.x - ox - base.x, box[3] + src.y - oy - base.y))
            score = ImageStat.Stat(ImageChops.difference(a, b)).sum[0]
            if best is None or score < best:
                best, arg = score, (ox, oy)
    return arg


@dataclass
class Mark:
    img: Image.Image
    cx: float          # tâm ngang của nét dấu (toạ độ trong img)
    top: int
    bottom: int        # đáy nét dấu (toạ độ trong img)
    width: int
    dx: float = 0.0    # lệch tâm so với tâm thân chữ
    gap: float = 0.0   # khoảng từ đỉnh thân chữ tới đáy dấu

    @classmethod
    def from_piece(cls, p: Piece, **kw) -> "Mark | None":
        bb = p.img.getbbox()
        if bb is None:
            return None
        img = p.img.crop(bb)
        ink = Piece(img, 0, 0).ink()
        if ink is None:
            return None
        return cls(img, (ink[0] + ink[2]) / 2, ink[1], ink[3], ink[2] - ink[0], **kw)

    def flipped(self) -> "Mark":
        img = self.img.transpose(Image.FLIP_TOP_BOTTOM)
        m = Mark.from_piece(Piece(img, 0, 0))
        m.dx, m.gap = self.dx, self.gap
        return m

    def rotated(self) -> "Mark":
        return Mark.from_piece(Piece(self.img.transpose(Image.ROTATE_180), 0, 0))

    def place(self, cx: float, bottom: float) -> Piece:
        return Piece(self.img, round(cx - self.cx), round(bottom - self.bottom))


# ------------------------------------------------------------------ vẽ dấu vector -> distance field
SS = 8   # siêu lấy mẫu khi vẽ


def sdf_from_mask(mask: Image.Image) -> Image.Image:
    """mask nhị phân (độ phân giải x SS) -> distance field cùng mã hoá với font (biên = E, K mỗi px)."""
    W, H = mask.width // SS, mask.height // SS
    px = mask.load()
    reach = 255 / K + 1
    cell = max(1, int(reach))
    buckets: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for y in range(mask.height):
        for x in range(mask.width):
            v = px[x, y] > 127
            if (x + 1 < mask.width and (px[x + 1, y] > 127) != v) or (y + 1 < mask.height and (px[x, y + 1] > 127) != v):
                p = ((x + 1) / SS, (y + 1) / SS)
                buckets.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(p)
    out = Image.new("L", (W, H))
    o = out.load()
    for j in range(H):
        for i in range(W):
            cx, cy = i + 0.5, j + 0.5
            inside = px[i * SS + SS // 2, j * SS + SS // 2] > 127
            best = reach * reach
            bx, by = int(cx // cell), int(cy // cell)
            for gx in range(bx - 1, bx + 2):
                for gy in range(by - 1, by + 2):
                    for qx, qy in buckets.get((gx, gy), ()):
                        d = (qx - cx) ** 2 + (qy - cy) ** 2
                        if d < best:
                            best = d
            d = math.sqrt(best)
            o[i, j] = max(0, min(255, round(E + K * (d if inside else -d))))
    return out


def _canvas(w: float, h: float, pad: float):
    W, H = math.ceil(w + 2 * pad), math.ceil(h + 2 * pad)
    img = Image.new("L", (W * SS, H * SS))
    return img, ImageDraw.Draw(img)


def _line(draw, pts, hw):
    r = hw * SS
    sp = [(x * SS, y * SS) for x, y in pts]
    draw.line(sp, fill=255, width=max(1, round(2 * r)), joint="curve")
    for x, y in (sp[0], sp[-1]):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=255)


def _breve(width: float, hw: float) -> Image.Image:
    pad = 255 / K / 2 + hw
    h = width * 0.5
    img, d = _canvas(width, h, pad)
    rx, ry = width / 2 - hw, h - hw
    cx, cy = pad + width / 2, pad + hw
    pts = [(cx + rx * math.cos(math.radians(a)), cy + ry * math.sin(math.radians(a))) for a in range(0, 181, 6)]
    _line(d, pts, hw)
    return sdf_from_mask(img)


def _hook(height: float, hw: float) -> Image.Image:
    pad = 255 / K / 2 + hw
    r = (height - 2 * hw) * 0.32
    w = 2 * (r + hw)
    img, d = _canvas(w, height, pad)
    cx, cy = pad + w / 2, pad + hw + r
    pts = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(195, 451, 8)]
    pts.append((cx, pad + height - hw))
    _line(d, pts, hw)
    return sdf_from_mask(img)


def _bar(length: float, hw: float) -> Image.Image:
    pad = 255 / K / 2 + hw
    img, d = _canvas(length, 2 * hw, pad)
    _line(d, [(pad + hw, pad + hw), (pad + length - hw, pad + hw)], hw)
    return sdf_from_mask(img)


class Composer:
    def __init__(self, atlas: FontAtlas):
        self.a = atlas
        self.g = atlas.smf.glyphs
        self.marks: dict[tuple[str, bool], Mark | None] = {}

    def has(self, ch: str) -> bool:
        return ord(ch) in self.g and ord(ch) not in self.a.tofu

    def glyph_pos(self, ch: str) -> tuple[float, float]:
        """Toạ độ atlas của gốc glyph (bút + chân chữ) theo khung nét."""
        g = self.g[ord(ch)]
        return g.x / 8 - g.lsb / 8, (g.y + g.top) / 8

    # ---- lấy dấu từ cặp có sẵn (chữ có dấu - chữ gốc)
    def _pair_mark(self, accented: str, base: str) -> Mark | None:
        if not (self.has(accented) and self.has(base)):
            return None
        s, b = self.a.crop(accented), self.a.crop(base)
        if s is None or b is None or b.ink() is None:
            return None
        sx, sy = self.glyph_pos(accented)
        bx, by = self.glyph_pos(base)
        guess = (round(sx - bx), round(sy - by))
        off = _align(s, b, guess)
        b2 = _shift(b, *off)
        bi = b2.ink()
        canvas = Image.new("L", s.img.size)
        canvas.paste(b2.img, (b2.x - s.x, b2.y - s.y))
        diff = ImageChops.subtract(s.img, canvas)
        mask = diff.point(lambda v: 255 if v > 8 else 0)
        mark = Image.composite(s.img, Image.new("L", s.img.size), mask)
        cut = bi[1] + 2 - s.y                       # chỉ giữ phần phía trên thân chữ
        if 0 < cut < mark.height:
            mark.paste(0, (0, cut, mark.width, mark.height))
        m = Mark.from_piece(Piece(mark, 0, 0))
        if m is None:
            return None
        bb = mark.getbbox()
        ink_cx = m.cx + bb[0] + s.x
        ink_bottom = m.bottom + bb[1] + s.y
        m.dx = ink_cx - (bi[0] + bi[2]) / 2
        m.gap = bi[1] - ink_bottom
        return m if m.gap > -3 else None

    def mark(self, kind: str, upper: bool) -> Mark | None:
        key = (kind, upper)
        if key in self.marks:
            return self.marks[key]
        U = (lambda s: s.upper()) if upper else (lambda s: s)
        pairs = {
            ACUTE: ["é", "á", "ó", "ú", "í"], GRAVE: ["ò", "à", "è", "ù"], TILDE: ["ã", "ñ", "õ"],
            BREVE: ["ă", "ğ", "ŭ"], CIRC: ["â", "ê", "ô"], HOOK: ["ả", "ẻ", "ỏ"],
        }
        m = None
        for acc in pairs.get(kind, []):
            base = unicodedata.normalize("NFD", acc)[0]
            m = self._pair_mark(U(acc), U(base))
            if m:
                break
        if m is None and kind == CIRC:               # dấu móc ngược (caron) lật dọc
            for acc in ("č", "ě", "š", "ž"):
                c = self._pair_mark(U(acc), U(unicodedata.normalize("NFD", acc)[0]))
                if c:
                    m = c.flipped()
                    break
        if m is None and kind in (HOOK, BREVE):      # vẽ vector, đặt như dấu sắc
            ref = self.mark(ACUTE, upper)
            if ref:
                # dấu sắc thường là hình nêm: nét vẽ lấy ~ một nửa chỗ dày nhất
                hw = max(1.5, min(3.0, 0.75 * (ref.img.getextrema()[1] - E) / K))
                h = ref.bottom - ref.top
                m = Mark.from_piece(Piece(_hook(h * 1.25, hw) if kind == HOOK else _breve(h * 1.3, hw), 0, 0))
                if m:
                    m.dx, m.gap = (ref.dx * 0.3 if kind == HOOK else 0.0), ref.gap
        if m is None and kind == DOT and self.has("."):
            m = Mark.from_piece(self.a.crop("."))
            if m:
                m.gap = 2
        if m is None and kind == HORN and self.has("’"):
            m = Mark.from_piece(self.a.crop("’"))
            m = m.rotated() if m else None
        self.marks[key] = m
        return m

    # ---- ghép một chữ
    def compose(self, ch: str) -> tuple[Piece, str, list[Piece]] | None:
        nfd = unicodedata.normalize("NFD", ch)
        if ch in ("đ", "Đ"):
            return self._stroke(ch)
        letter, marks = nfd[0], nfd[1:]
        upper = letter.isupper()
        above = [m for m in marks if m in (GRAVE, ACUTE, CIRC, TILDE, BREVE, HOOK)]
        base_ch = letter
        if letter == "i" and above and self.has("ı"):
            base_ch = "ı"
        if not self.has(base_ch):
            return None
        base = self.a.crop(base_ch)
        bi = base.ink() if base else None
        if bi is None:
            return None
        cx = (bi[0] + bi[2]) / 2
        extra = []
        if HORN in marks:
            m = self.mark(HORN, upper)
            if m is None:
                return None
            # móc gắn ngoài mép phải (chỉ chồng ~1/3 lên nét): đặt giữa mép thì với U móc lẫn vào thân, game vẽ nhỏ không thấy
            p = Piece(m.img, round(bi[2] - 0.5 * m.width + 0.2 * m.width - (m.cx - m.width / 2)),
                      round(bi[1] + 0.6 * (m.bottom - m.top) - m.bottom))
            extra.append(p)
        if DOT in marks:
            m = self.mark(DOT, upper)
            if m is None:
                return None
            extra.append(Piece(m.img, round(cx - m.cx), round(bi[3] + m.gap - m.top)))
        prev, prev_kind = None, ""
        for k in above:
            m = self.mark(k, upper)
            if m is None:
                return None
            if prev is None:
                lim = 0.2 * (bi[2] - bi[0])               # chữ hẹp (i): dấu nằm gọn trên thân
                p = m.place(cx + max(-lim, min(lim, m.dx)), bi[1] - m.gap)
            else:
                pi = prev.ink()
                ph = pi[3] - pi[1]
                if prev_kind == CIRC and k in (ACUTE, HOOK):
                    p = Piece(m.img, round(pi[2] - 0.3 * m.width - (m.cx - m.width / 2)),
                              round(pi[1] + 0.45 * ph - m.bottom))
                elif prev_kind == CIRC and k == GRAVE:
                    p = Piece(m.img, round(pi[0] - 0.5 * m.width - (m.cx - m.width / 2)),
                              round(pi[1] + 0.45 * ph - m.bottom))
                else:
                    p = m.place((pi[0] + pi[2]) / 2, pi[1] - 1)
            extra.append(p)
            prev, prev_kind = p, k
        return base, base_ch, extra

    def mirrored(self, ch: str):
        """ì: lật ngang í của chính font quanh thân chữ (dấu của i thường dính vào thân, ghép rời trông vụng)."""
        src = {"ì": "í"}.get(ch)
        if src is None or not self.has(src):
            return None
        p = self.a.crop(src)
        ink = p.ink() if p else None
        if ink is None:
            return None
        low = p.img.crop((0, (ink[1] + ink[3]) // 2 - p.y, p.img.width, ink[3] - p.y))
        bb = low.point(lambda v: 255 if v > E else 0).getbbox()
        if bb is None:
            return None
        c = (bb[0] + bb[2] - 1) / 2                   # tâm thân chữ trong ảnh
        f = p.img.transpose(Image.FLIP_LEFT_RIGHT)
        m = Piece(f, p.x + round(2 * c - (p.img.width - 1)), p.y)
        return m, src, [m]

    def _stroke(self, ch: str):
        """đ / Đ: dùng Ð nếu font có (cùng hình), không thì gạch ngang trên thân d/D."""
        upper = ch.isupper()
        if upper and self.has("Ð"):
            return None                               # dùng lại glyph Ð (xử lý ở patch_font)
        letter = "D" if upper else "d"
        if not (self.has(letter) and self.has("-")):
            return None
        base, dash = self.a.crop(letter), self.a.crop("-")
        bi, di = base.ink(), dash.ink()
        if bi is None or di is None:
            return None
        g = self.g[ord(letter)]
        top = g.y / 8
        baseline = (g.y + g.top) / 8
        if upper:
            band = (top, baseline)
        else:
            xh = self.g[ord("x")].top / 8 if self.has("x") else (baseline - top) * 0.6
            band = (top, baseline - xh)
        px = base.img.load()
        rows = range(max(0, int(band[0] - base.y)), min(base.img.height, int(band[1] - base.y)))
        cols = [sum(1 for j in rows if px[i, j] > E) for i in range(base.img.width)]
        best = max(cols)
        run = [i for i, n in enumerate(cols) if n >= 0.8 * best]
        stem = (run[0] + run[-1] + 1) / 2 + base.x if run else (bi[0] + bi[2]) / 2
        thick = max(2.0, min((di[3] - di[1]) * 0.6, (band[1] - band[0]) * (0.25 if upper else 0.4)))
        length = max(6.0, (bi[2] - bi[0]) * (0.55 if not upper else 0.4))
        m = Mark.from_piece(Piece(_bar(length, thick / 2), 0, 0))
        if m is None:
            return None
        mid = (band[0] + band[1]) / 2
        cx = stem - (0.1 * length if not upper else 0)
        p = Piece(m.img, round(cx - m.cx), round(mid - (m.top + m.bottom) / 2))
        return base, letter, [p]


# ------------------------------------------------------------------ xếp glyph mới vào atlas
def _skyline(img: Image.Image) -> list[int]:
    """Với mỗi cột: hàng đầu tiên phía dưới mọi điểm ảnh đã dùng của atlas gốc."""
    w, h = img.size
    px = img.tobytes()
    sky = [0] * w
    for y in range(h - 1, -1, -1):
        row = px[y * w:(y + 1) * w]
        if row.count(0) == w:
            continue
        for x in range(w):
            if not sky[x] and row[x]:
                sky[x] = y + 1
        if all(sky):
            break
    return sky


def _pack(sizes: list[tuple[int, int]], sky: list[int]) -> tuple[list[tuple[int, int]], int]:
    """Xếp kiểu skyline (thấp nhất trước) bên dưới phần atlas đã dùng. -> (vị trí, chiều cao cần)."""
    from collections import deque
    sky = list(sky)
    W = len(sky)
    pos = [None] * len(sizes)
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0])):
        w, h = sizes[i][0] + GAP, sizes[i][1] + GAP
        best = None
        dq: deque[int] = deque()
        for x in range(W):                            # max trượt của sky trên cửa sổ rộng w
            while dq and sky[dq[-1]] <= sky[x]:
                dq.pop()
            dq.append(x)
            if dq[0] <= x - w:
                dq.popleft()
            if x >= w - 1:
                top = sky[dq[0]]
                if best is None or top < best[0]:
                    best = (top, x - w + 1)
        top, x0 = best
        pos[i] = (x0 + GAP, top + GAP)
        for x in range(x0, x0 + w):
            sky[x] = top + h
    return pos, max(sky) + GAP


def patch_font(smf_data: bytes, tex_data: bytes, desc_data: bytes, chars: list[str] | None = None):
    """-> (smf mới, texture mới, header texture mới, [chữ đã thêm]) hoặc None nếu không cần / không làm được."""
    smf = parse_smf(smf_data)
    w, h = smf.size
    info = gnf_size(desc_data)
    if info is None or info[1:] != (w, h) or len(tex_data) < w * h:
        return None
    atlas = FontAtlas(smf, tex_data)
    if not all(ord(c) in smf.glyphs and ord(c) not in atlas.tofu for c in "abcdefghijklmnopqrstuvwxyz"):
        return None                                   # font biểu tượng / không đủ chữ Latin
    want = [c for c in (chars or VI_CHARS) if ord(c) not in smf.glyphs or ord(c) in atlas.tofu]
    if not want:
        return None
    comp = Composer(atlas)
    made = []                                         # (char, glyph gốc, piece ghép, piece gốc)
    added = []
    for ch in want:
        if ch == "Đ" and comp.has("Ð"):
            g = smf.glyphs[ord("Ð")]
            smf.glyphs[ord(ch)] = Glyph(ord(ch), g.x, g.y, g.top, g.bottom, g.lsb, g.w, g.adv)
            if ord("Ð") in smf.kern:
                smf.kern[ord(ch)] = list(smf.kern[ord("Ð")])
            added.append(ch)
            continue
        r = comp.mirrored(ch) or comp.compose(ch)
        if r is None:
            continue
        base, base_ch, extra = r
        made.append((ch, base_ch, _trim(_union([base] + extra)), base, extra))
    if len(made) + len(added) < 0.9 * len(want):
        return None                                   # thiếu nguồn dấu (font biểu tượng...): không ghép nửa vời
    sizes = [(p.img.width, p.img.height) for _, _, p, _, _ in made]
    if any(sw + 2 * GAP > w for sw, _ in sizes):
        return None
    pos, used = _pack(sizes, _skyline(atlas.img))
    new_h = h
    while new_h < used:
        new_h *= 2
    if new_h > 0x3fff + 1 or new_h * 8 > 0xffff:
        return None
    img = Image.new("L", (w, new_h))
    img.paste(atlas.img, (0, 0))
    for (ch, base_ch, piece, base, extra), (px, py) in zip(made, pos):
        img.paste(piece.img, (px, py))
        g = smf.glyphs[ord(base_ch)]
        bx0, by0, bx1, by1 = g.box()
        inks = [e.ink() for e in extra]
        inks = [i for i in inks if i]
        L = max([0.0] + [bx0 - i[0] for i in inks])
        R = max([0.0] + [i[2] - bx1 for i in inks])
        T = max([0.0] + [by0 - i[1] for i in inks])
        B = max([0.0] + [i[3] - by1 for i in inks])
        dx, dy = px - piece.x, py - piece.y          # atlas cũ -> atlas mới
        nx = (bx0 - L + dx) * 8
        ny = (by0 - T + dy) * 8
        horn = HORN in unicodedata.normalize("NFD", ch)
        adv = g.adv + (round(R * 8) + 8 if horn else 0)   # móc ư/ơ thò ra phải: chừa chỗ để chữ sau không đè
        smf.glyphs[ord(ch)] = Glyph(ord(ch), round(nx), round(ny), round(g.top + T * 8),
                                    round(g.bottom + B * 8), round(g.lsb - L * 8), round(g.w + (L + R) * 8), adv)
        if ord(base_ch) in smf.kern:
            run = [(r, a) for r, a in smf.kern[ord(base_ch)] if not (horn and a < 0)]
            if run:
                smf.kern[ord(ch)] = run
        added.append(ch)
    # cặp kerning có chữ gốc đứng sau -> thêm cho chữ ghép
    derived = {}
    for ch in added:
        b = unicodedata.normalize("NFD", ch)[0]
        if ch in ("đ", "Đ"):
            b = "d" if ch == "đ" else "D"
        derived.setdefault(ord(b), []).append(ord(ch))
    for left, pairs in smf.kern.items():
        extra_pairs = [(c, amt) for r, amt in pairs for c in derived.get(r, [])]
        if extra_pairs:
            smf.kern[left] = pairs + extra_pairs
    struct.pack_into("<H", smf.head, 0x4a, new_h)
    pixels = img.tobytes()
    tail = tex_data[w * h:]
    new_tex = pixels + tail
    return dump_smf(smf), new_tex, set_gnf_size(desc_data, new_h, new_tex), added


# ------------------------------------------------------------------ mã thay thế để game viết hoa được
def case_pairs(ranges) -> list[tuple[str, str]]:
    """Cặp (thường, hoa) tiếng Việt mà hàm viết hoa của game KHÔNG xử lý (nằm ngoài các dải ranges)."""
    ok = lambda c: ord(c) < 0x80 or any(a <= ord(c) <= b for a, b in ranges)
    out = []
    for c in VI_CHARS:
        if c.islower():
            u = c.upper()
            if len(u) == 1 and not (ok(c) and ok(u)):
                out.append((c, u))
    return out


def alias_candidates(ranges) -> list[tuple[str, str]]:
    """Cặp mã (thường, hoa) trong các dải game viết hoa được, không phải chữ Việt."""
    vi = set(VI_CHARS)
    out = []
    for a, b in ranges:
        for cp in range(a, b + 1):
            c = chr(cp)
            u = c.upper()
            if c.islower() and len(u) == 1 and u != c and u.lower() == c and any(x <= ord(u) <= y for x, y in ranges) \
                    and c not in vi and u not in vi and unicodedata.category(c) == "Ll":
                out.append((c, u))
    return out


def _same_rec(a: Glyph, b: Glyph) -> bool:
    return (a.x, a.y, a.w, a.top, a.bottom, a.lsb, a.adv) == (b.x, b.y, b.w, b.top, b.bottom, b.lsb, b.adv)


def existing_aliases(smf: Smf, pairs, cands) -> dict[str, str]:
    """Bảng mã thay thế đã ghi lần trước: glyph ở mã thay thế trỏ đúng ô atlas của chữ Việt."""
    out = {}
    for lo, up in pairs:
        gl, gu = smf.glyphs.get(ord(lo)), smf.glyphs.get(ord(up))
        if not gl or not gu:
            continue
        for cl, cu in cands:
            al, au = smf.glyphs.get(ord(cl)), smf.glyphs.get(ord(cu))
            if al and au and _same_rec(al, gl) and _same_rec(au, gu):
                out[lo], out[up] = cl, cu
                break
    return out


def plan_aliases(smfs: list[Smf], used: set[str], ranges) -> dict[str, str]:
    """{chữ Việt: mã thay thế}. Dùng lại bảng cũ nếu font đã có; không thì chọn cặp mã không xuất hiện trong chữ game."""
    pairs, cands = case_pairs(ranges), alias_candidates(ranges)
    for smf in smfs:
        old = existing_aliases(smf, pairs, cands)
        if len(old) == 2 * len(pairs):
            return old
    free = [(cl, cu) for cl, cu in cands if cl not in used and cu not in used]
    if len(free) < len(pairs):
        return {}
    out = {}
    for (lo, up), (cl, cu) in zip(pairs, free):
        out[lo], out[up] = cl, cu
    return out


def add_aliases(smf: Smf, aliases: dict[str, str]) -> int:
    n = 0
    for v, c in aliases.items():
        g = smf.glyphs.get(ord(v))
        if g is None:
            continue
        old = smf.glyphs.get(ord(c))
        if old is None or not _same_rec(old, g):
            smf.glyphs[ord(c)] = Glyph(ord(c), g.x, g.y, g.top, g.bottom, g.lsb, g.w, g.adv)
            smf.kern.pop(ord(c), None)
            if ord(v) in smf.kern:
                smf.kern[ord(c)] = list(smf.kern[ord(v)])
            n += 1
    return n


def font_replacements(wad: bytes, entries, aliases: dict[str, str] | None = None) -> tuple[dict, list[str]]:
    """Tìm mọi font SMF3 trong wad + texture tương ứng, thêm chữ tiếng Việt (và glyph cho mã thay thế nếu có).
    -> ({(tên mục, tag): dữ liệu mới}, [dòng báo cáo])."""
    from .sms_wad import HDR
    data = {(e.name, e.tag): wad[e.off + HDR:e.off + HDR + e.size] for e in entries}
    texs = [e.name for e in entries if e.tag == TEX_TAG and (e.name, DESC_TAG) in data]
    out, log = {}, []
    for e in entries:
        d = data[(e.name, e.tag)]
        if not d.startswith(b"SMF3"):
            continue
        try:
            smf = parse_smf(d)
        except (ValueError, struct.error):
            continue
        key = smf.name.lower() + "_"
        tex = [t for t in texs if t.lower().startswith(key)]
        if len(tex) != 1:
            continue
        r = patch_font(d, data[(tex[0], TEX_TAG)], data[(tex[0], DESC_TAG)])
        if r is not None:
            s, t, desc, added = r
            out[(tex[0], TEX_TAG)] = t
            out[(tex[0], DESC_TAG)] = desc
            log.append(f"font {smf.name}: thêm {len(added)} chữ tiếng Việt")
            smf = parse_smf(s)
        elif not all(ord(c) in smf.glyphs for c in "ấữ"):
            continue                                  # font không nhận chữ Việt (biểu tượng...)
        n = add_aliases(smf, aliases or {})
        if r is not None or n:
            out[(e.name, e.tag)] = dump_smf(smf)
        if n:
            log.append(f"font {smf.name}: {n} mã thay thế để game viết hoa được chữ Việt")
    return out, log
