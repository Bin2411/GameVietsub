"""Thêm chữ tiếng Việt vào font nhúng (DefineFont2/3) của file Flash .swf (game Adobe AIR).

Chữ trong ô văn bản (DefineEditText) chỉ vẽ được ký tự có trong font nhúng. Font nào có đủ A-Z/a-z mà thiếu chữ có
dấu thì app dựng thêm chữ Việt dạng nét vector:
- chữ gốc lấy từ chính font (a, e, o, ı...), dấu lấy từ chữ có dấu sẵn có của font (à á â ã ă: phần nét nằm trên
  đầu chữ), dấu font không có (hỏi, nặng) và chữ ơ ư đ khi font thiếu lấy từ Noto (vietsub/data/fonts), co theo
  chiều cao chữ x / chữ hoa của font;
- dấu đặt giữa chữ, cách đầu chữ đúng khoảng cách như à của font; hai dấu (ấ, ặ...) xếp chồng; dấu nặng dưới chân;
  các nét không chồng lên nhau (Flash tô theo chẵn-lẻ, nét chồng sẽ thành lỗ).
Bảng mã của font phải tăng dần nên chữ mới chen vào giữa: chỉ số ký tự trong chữ tĩnh (DefineText) và bảng vùng
canh chữ (DefineFontAlignZones) được sửa theo.
"""
from __future__ import annotations

import struct
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path

DEFINE_FONT2, DEFINE_FONT3, DEFINE_TEXT, DEFINE_TEXT2, ALIGN_ZONES = 48, 75, 11, 33, 73


# ------------------------------------------------------------------ đọc/ghi file .swf
@dataclass
class Tag:
    code: int
    body: bytes
    long: bool = False


@dataclass
class Swf:
    sig: bytes
    version: int
    head: bytes                 # khung hình + tốc độ + số khung (sau 8 byte đầu)
    tags: list = field(default_factory=list)


def swf_read(b: bytes) -> Swf:
    sig, ver = b[:3], b[3]
    if sig == b"CWS":
        data = zlib.decompress(b[8:])
    elif sig == b"FWS":
        data = b[8:]
    else:
        raise ValueError("chỉ hỗ trợ .swf nén zlib (CWS) hoặc không nén (FWS)")
    nbits = data[0] >> 3
    i = (5 + 4 * nbits + 7) // 8 + 4
    s = Swf(sig, ver, data[:i])
    while i < len(data):
        h = struct.unpack_from("<H", data, i)[0]
        i += 2
        code, ln, long = h >> 6, h & 0x3F, False
        if ln == 0x3F:
            ln, long = struct.unpack_from("<I", data, i)[0], True
            i += 4
        s.tags.append(Tag(code, data[i:i + ln], long))
        i += ln
        if code == 0:
            break
    return s


def swf_write(s: Swf) -> bytes:
    parts = [s.head]
    for t in s.tags:
        if t.long or len(t.body) >= 0x3F:
            parts.append(struct.pack("<HI", (t.code << 6) | 0x3F, len(t.body)))
        else:
            parts.append(struct.pack("<H", (t.code << 6) | len(t.body)))
        parts.append(t.body)
    data = b"".join(parts)
    head = s.sig + bytes([s.version]) + struct.pack("<I", len(data) + 8)
    return head + (zlib.compress(data, 9) if s.sig == b"CWS" else data)


# ------------------------------------------------------------------ bit
class BitReader:
    def __init__(self, b: bytes, pos: int = 0):
        self.b, self.bit = b, pos * 8

    def ub(self, n: int) -> int:
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.b[self.bit >> 3] >> (7 - (self.bit & 7))) & 1)
            self.bit += 1
        return v

    def sb(self, n: int) -> int:
        v = self.ub(n)
        return v - (1 << n) if n and v >> (n - 1) else v

    def align(self) -> int:
        self.bit = (self.bit + 7) // 8 * 8
        return self.bit >> 3


class BitWriter:
    def __init__(self):
        self.bits: list[int] = []

    def ub(self, n: int, v: int):
        self.bits += [(v >> (n - 1 - k)) & 1 for k in range(n)]

    def sb(self, n: int, v: int):
        self.ub(n, v & ((1 << n) - 1))

    def bytes(self) -> bytes:
        bits = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits), 8))


def _sbits(*vals: int) -> int:
    return max([1] + [(v.bit_length() if v >= 0 else (~v).bit_length()) + 1 for v in vals])


# ------------------------------------------------------------------ nét chữ: danh sách đường kín, tọa độ tuyệt đối
# Contour = (x0, y0, [("L", x, y) | ("Q", cx, cy, x, y)]); y hướng xuống, đường cơ sở y = 0.
def shape_read(b: bytes) -> tuple[list, tuple[int, int]]:
    r = BitReader(b)
    nf, nl = r.ub(4), r.ub(4)
    contours, cur, x, y, fills = [], None, 0, 0, (0, 0)
    first = True
    while True:
        if r.ub(1) == 0:
            flags = r.ub(5)
            if flags == 0:
                break
            new, line, f1, f0, move = (flags >> 4) & 1, (flags >> 3) & 1, (flags >> 2) & 1, (flags >> 1) & 1, flags & 1
            if move:
                n = r.ub(5)
                x, y = r.sb(n), r.sb(n)
            v0 = r.ub(nf) if f0 else None
            v1 = r.ub(nf) if f1 else None
            if line:
                r.ub(nl)
            if new:
                raise ValueError("nét chữ có kiểu tô mới: không phải font")
            if first:
                fills = (v0 or 0, v1 or 0)
                first = False
            if move:
                cur = (x, y, [])
                contours.append(cur)
        else:
            if cur is None:
                cur = (x, y, [])
                contours.append(cur)
            if r.ub(1):                                   # đoạn thẳng
                n = r.ub(4) + 2
                if r.ub(1):
                    dx, dy = r.sb(n), r.sb(n)
                elif r.ub(1):
                    dx, dy = 0, r.sb(n)
                else:
                    dx, dy = r.sb(n), 0
                x, y = x + dx, y + dy
                cur[2].append(("L", x, y))
            else:
                n = r.ub(4) + 2
                cdx, cdy, adx, ady = r.sb(n), r.sb(n), r.sb(n), r.sb(n)
                cx, cy = x + cdx, y + cdy
                x, y = cx + adx, cy + ady
                cur[2].append(("Q", cx, cy, x, y))
    return [c for c in contours if c[2]], fills


def shape_write(contours: list, fills: tuple[int, int]) -> bytes:
    w = BitWriter()
    w.ub(4, 1); w.ub(4, 0)
    x = y = 0
    for k, (x0, y0, segs) in enumerate(contours):
        f0, f1 = (fills if k == 0 else (0, 0))
        w.ub(1, 0)
        w.ub(1, 0); w.ub(1, 0); w.ub(1, 1 if f1 else 0); w.ub(1, 1 if f0 else 0); w.ub(1, 1)
        n = _sbits(x0, y0)
        w.ub(5, n); w.sb(n, x0); w.sb(n, y0)
        if f0:
            w.ub(1, f0)
        if f1:
            w.ub(1, f1)
        x, y = x0, y0
        for s in segs:
            if s[0] == "L":
                dx, dy = s[1] - x, s[2] - y
                if dx == 0 and dy == 0:
                    continue
                n = max(2, _sbits(dx, dy))
                w.ub(1, 1); w.ub(1, 1); w.ub(4, n - 2)
                if dx and dy:
                    w.ub(1, 1); w.sb(n, dx); w.sb(n, dy)
                elif dx:
                    w.ub(1, 0); w.ub(1, 0); w.sb(n, dx)
                else:
                    w.ub(1, 0); w.ub(1, 1); w.sb(n, dy)
                x, y = s[1], s[2]
            else:
                cdx, cdy, adx, ady = s[1] - x, s[2] - y, s[3] - s[1], s[4] - s[2]
                n = max(2, _sbits(cdx, cdy, adx, ady))
                w.ub(1, 1); w.ub(1, 0); w.ub(4, n - 2)
                w.sb(n, cdx); w.sb(n, cdy); w.sb(n, adx); w.sb(n, ady)
                x, y = s[3], s[4]
    w.ub(1, 0); w.ub(5, 0)
    return w.bytes()


def _pts(c):
    yield c[0], c[1]
    for s in c[2]:
        yield s[-2], s[-1]
        if s[0] == "Q":
            yield s[1], s[2]


def bbox(contours) -> tuple[int, int, int, int] | None:
    pts = [p for c in contours for p in _pts(c)]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def transform(contours, s: float = 1.0, dx: float = 0, dy: float = 0, sx: float | None = None):
    sx = s if sx is None else sx
    f = lambda x, y: (round(x * sx + dx), round(y * s + dy))
    out = []
    for x0, y0, segs in contours:
        nx, ny = f(x0, y0)
        ns = []
        for sg in segs:
            if sg[0] == "L":
                ns.append(("L", *f(sg[1], sg[2])))
            else:
                ns.append(("Q", *f(sg[1], sg[2]), *f(sg[3], sg[4])))
        out.append((nx, ny, ns))
    return out


def _area(c) -> float:
    a, (px, py) = 0.0, (c[0], c[1])
    for s in c[2]:
        x, y = s[-2], s[-1]
        a += px * y - x * py
        px, py = x, y
    return a / 2


def reverse(c):
    pts = [(c[0], c[1])]
    for s in c[2]:
        pts.append((s[-2], s[-1]))
    segs = []
    for k in range(len(c[2]) - 1, -1, -1):
        s = c[2][k]
        x, y = pts[k]
        segs.append(("L", x, y) if s[0] == "L" else ("Q", s[1], s[2], x, y))
    return (pts[-1][0], pts[-1][1], segs)


# ------------------------------------------------------------------ DefineFont2/3
@dataclass
class Font:
    tag: Tag
    fid: int
    flags: int
    lang: int
    name: bytes
    glyphs: list                 # [(contours, fills)]
    codes: list[int]
    ascent: int = 0
    descent: int = 0
    leading: int = 0
    advances: list = field(default_factory=list)
    bounds: list = field(default_factory=list)          # (xmin, xmax, ymin, ymax)
    kerning: list = field(default_factory=list)          # (c1, c2, adj)
    raw_shapes: list = field(default_factory=list)       # nét gốc giữ nguyên byte (chữ cũ)

    @property
    def layout(self) -> bool:
        return bool(self.flags & 0x80)


def _rect_read(b: bytes, pos: int):
    r = BitReader(b, pos)
    n = r.ub(5)
    v = (r.sb(n), r.sb(n), r.sb(n), r.sb(n))
    return v, r.align()


def _rect_write(v) -> bytes:
    w = BitWriter()
    n = _sbits(*v)
    w.ub(5, n)
    for x in v:
        w.sb(n, x)
    return w.bytes()


def font_read(tag: Tag) -> Font:
    b = tag.body
    fid, flags, lang, nl = struct.unpack_from("<HBBB", b, 0)
    name = b[5:5 + nl]
    o = 5 + nl
    ng = struct.unpack_from("<H", b, o)[0]
    o += 2
    wide_off, wide_codes = flags & 0x08, flags & 0x04
    sz = 4 if wide_off else 2
    offs = [struct.unpack_from("<I" if wide_off else "<H", b, o + k * sz)[0] for k in range(ng + 1)] if ng else [0]
    raw = [b[o + offs[k]:o + offs[k + 1]] for k in range(ng)]
    ct = o + offs[ng] if ng else o
    if wide_codes:
        codes = list(struct.unpack_from(f"<{ng}H", b, ct))
        p = ct + 2 * ng
    else:
        codes = list(b[ct:ct + ng])
        p = ct + ng
    f = Font(tag, fid, flags, lang, name, [shape_read(r) for r in raw], codes, raw_shapes=raw)
    if f.layout:
        f.ascent, f.descent, f.leading = struct.unpack_from("<HHh", b, p)
        p += 6
        f.advances = list(struct.unpack_from(f"<{ng}h", b, p))
        p += 2 * ng
        for _ in range(ng):
            (x0, x1, y0, y1), p = _rect_read(b, p)
            f.bounds.append((x0, x1, y0, y1))
        nk = struct.unpack_from("<H", b, p)[0]
        p += 2
        for _ in range(nk):
            if wide_codes:
                f.kerning.append(struct.unpack_from("<HHh", b, p)); p += 6
            else:
                f.kerning.append(struct.unpack_from("<BBh", b, p)); p += 4
    return f


def font_write(f: Font) -> bytes:
    shapes = [r if r is not None else shape_write(*g) for r, g in zip(f.raw_shapes, f.glyphs)]
    ng = len(shapes)
    total = sum(len(s) for s in shapes)
    wide_off = (2 * (ng + 1) + total) > 0xFFFF or bool(f.flags & 0x08)
    flags = (f.flags | 0x08) if wide_off else (f.flags & ~0x08)
    flags |= 0x04                                         # mã 16 bit (chữ Việt > 255)
    sz = 4 if wide_off else 2
    offs, pos = [], sz * (ng + 1)
    for s in shapes:
        offs.append(pos)
        pos += len(s)
    offs.append(pos)
    out = bytearray(struct.pack("<HBBB", f.fid, flags, f.lang, len(f.name)) + f.name + struct.pack("<H", ng))
    out += b"".join(struct.pack("<I" if wide_off else "<H", v) for v in offs)
    out += b"".join(shapes)
    out += struct.pack(f"<{ng}H", *f.codes)
    if f.layout:
        out += struct.pack("<HHh", f.ascent, f.descent, f.leading)
        out += struct.pack(f"<{ng}h", *f.advances)
        out += b"".join(_rect_write(bd) for bd in f.bounds)
        out += struct.pack("<H", len(f.kerning))
        out += b"".join(struct.pack("<HHh", *k) for k in f.kerning)
    return bytes(out)


# ------------------------------------------------------------------ dựng chữ Việt
VI_CHARS = ("ÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝàáâãèéêìíòóôõùúýĂăĐđĨĩŨũƠơƯưẠạẢảẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặẸẹẺẻẼẽẾếỀềỂểỄễỆệỈỉỊịỌọỎỏ"
            "ỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợỤụỦủỨứỪừỬửỮữỰựỲỳỴỵỶỷỸỹ")
ABOVE = {"\u0300": "à", "\u0301": "á", "\u0302": "â", "\u0303": "ã", "\u0306": "ă", "\u0309": None}
NOTO_MARK = {"\u0300": "grave", "\u0301": "acute", "\u0302": "circumflex", "\u0303": "tilde", "\u0306": "breve",
             "\u0309": "hookabovecomb", "\u0323": "dotbelowcomb"}
NOTO_LETTER = {"ơ": "ohorn", "Ơ": "Ohorn", "ư": "uhorn", "Ư": "Uhorn", "đ": "dcroat", "Đ": "Dcroat"}


def _decompose(ch: str) -> tuple[str, list[str]]:
    """-> (chữ gốc, các dấu). ơ ư đ là chữ gốc riêng (không tách)."""
    if ch in NOTO_LETTER:
        return ch, []
    d = unicodedata.normalize("NFD", ch)
    base, marks = d[0], list(d[1:])
    if "\u031b" in marks:                                  # dấu móc (ơ ư) gộp vào chữ gốc
        marks.remove("\u031b")
        base = unicodedata.normalize("NFC", base + "\u031b")
    return base, marks


class Noto:
    """Lấy nét chữ/dấu từ Noto (TrueType, y hướng lên) đổi sang hệ tọa độ của font Flash."""

    def __init__(self, serif: bool = True):
        from fontTools.pens.recordingPen import DecomposingRecordingPen
        from fontTools.ttLib import TTFont
        from ..vi_fonts import fallback_font
        self.f = TTFont(str(fallback_font(serif)))
        self.gs = self.f.getGlyphSet()
        self.cmap = self.f.getBestCmap()
        self.Pen = DecomposingRecordingPen
        self.xh = self._height("x")
        self.cap = self._height("H")

    def _height(self, ch: str) -> float:
        bb = bbox(self.contours(self.cmap[ord(ch)]))
        return -bb[1]

    def contours(self, name: str) -> list:
        pen = self.Pen(self.gs)
        self.gs[name].draw(pen)
        out, cur = [], None
        for op, args in pen.value:
            if op == "moveTo":
                (x, y), = args
                cur = (round(x), round(-y), [])
            elif op == "lineTo":
                (x, y), = args
                cur[2].append(("L", round(x), round(-y)))
            elif op == "qCurveTo":
                if args[-1] is None:                           # đường toàn điểm ngoài: hiếm, bỏ qua
                    continue
                pts = [(round(x), round(-y)) for x, y in args]
                (px, py) = (cur[2][-1][-2], cur[2][-1][-1]) if cur[2] else (cur[0], cur[1])
                for k in range(len(pts) - 1):
                    c, nxt = pts[k], pts[k + 1]
                    if k < len(pts) - 2:
                        nxt = ((c[0] + nxt[0]) // 2, (c[1] + nxt[1]) // 2)
                    cur[2].append(("Q", c[0], c[1], nxt[0], nxt[1]))
            elif op == "curveTo":                              # CFF: xấp xỉ bằng một đường cong bậc hai
                (c1, c2, e) = args
                cx, cy = (c1[0] + c2[0]) / 2, (c1[1] + c2[1]) / 2
                cur[2].append(("Q", round(cx), round(-cy), round(e[0]), round(-e[1])))
            elif op in ("closePath", "endPath"):
                if cur and cur[2]:
                    if (cur[2][-1][-2], cur[2][-1][-1]) != (cur[0], cur[1]):
                        cur[2].append(("L", cur[0], cur[1]))
                    out.append(cur)
                cur = None
        return out

    def advance(self, name: str) -> int:
        return self.f["hmtx"][name][0]


class Builder:
    MARK_WEIGHT = 2.0       # độ dày nét dấu / nét chữ (chỉ khi overlap: font TrueType). Game vẽ menu ~12 px rồi lọc
                            # bỏ điểm mờ: dấu phải đậm ~2 px mới còn (Buckshot Roulette, font fake receipt)
    DOT_WEIGHT = 1.3        # bán kính chấm dấu nặng / nét chữ
    MAX_GROW = 1.6          # làm dày tối đa (theo độ dày sẵn có của nét dấu)
    def __init__(self, font: Font, noto: Noto, overlap: bool = False):
        """overlap: định dạng tô theo chiều (TrueType, khác Flash tô chẵn-lẻ) cho phép nét chồng nhau: khi đó ơ ư
        đ Đ ghép từ chữ gốc của font + móc/gạch, thay vì lấy nguyên chữ của Noto."""
        self.f, self.noto, self.overlap = font, noto, overlap
        self.idx = {c: k for k, c in enumerate(font.codes)}
        self.xh = self._top("x") or self._top("o")
        self.cap = self._top("H") or self._top("I")
        self.orient = self._orient()
        self._marks: dict[str, list] = {}
        self.dot = self._dot() if overlap else None

    def has(self, ch: str) -> bool:
        return ord(ch) in self.idx

    def _dot(self):
        """Font chấm điểm: -> một chấm của font, None nếu không phải. Hai kiểu: gạch nối gồm nhiều chấm rời
        (Dot Matrix), hoặc chữ là chuỗi hạt tròn dính liền (fake receipt: chữ l/I có rất nhiều đoạn cong) –
        khi đó tự dựng một hạt tròn cỡ bằng nét chữ."""
        if not self.has("-"):
            return None
        hy = self.glyph("-")
        if len(hy) < 2:
            stem_ch = next((c for c in "lI" if self.has(c)), None)
            segs = sum(len(c[2]) for c in self.glyph(stem_ch)) if stem_ch else 0
            hb = bbox(hy)
            if segs < 40 or not hb:
                return None
            st = self._ring()
            r = st * 0.62
            k = 0.5523 * r                                 # cung tròn bằng 4 đoạn bậc hai (xấp xỉ)
            cx, cy = r, -r
            pts = [(cx + r, cy), (cx, cy - r), (cx - r, cy), (cx, cy + r)]
            segs_q = []
            for i in range(4):
                (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % 4]
                segs_q.append(("Q", round(x0 + x1 - cx), round(y0 + y1 - cy), round(x1), round(y1)))
            self.pitch = st * 1.04
            return self._fix([(round(pts[0][0]), round(pts[0][1]), segs_q)])[0]
        d = min(hy, key=lambda c: abs(_area(c)))
        b = bbox([d])
        w, h = b[2] - b[0], b[3] - b[1]
        return d if w > 0 and 0.6 < h / w < 1.6 else None

    # dấu của font chấm điểm: mẫu chấm (hàng trên → dưới), thấp gọn như font điểm ảnh tiếng Việt
    DOT_MARKS = {"\u0301": ["01", "10"], "\u0300": ["10", "01"], "\u0309": ["11", "01", "10"],
                 "\u0303": ["0101", "1010"], "\u0302": ["010", "101"], "\u0306": ["101", "010"],
                 "\u0323": ["1"]}
    # font hạt dính liền vẽ rất nhỏ (~1 hạt = 1 điểm ảnh): hạt đứng lẻ dễ rơi → các hạt phải dính nhau
    DOT_MARKS_BOLD = {"\u0301": ["011", "110"], "\u0300": ["110", "011"], "\u0309": ["111", "011", "110"],
                      "\u0303": ["0111", "1110"], "\u0302": ["0110", "1111"], "\u0306": ["1001", "1111"],
                      "\u0323": ["11", "11"]}

    def _dot_marks(self, cs, marks, cx, core_top=None):
        """Dấu dựng bằng chính chấm của font, trên lưới chấm (bước = cỡ chấm, gốc 0 như chữ). Nét mảnh lấy từ
        Noto thì ở cỡ chữ nhỏ, kết xuất không làm mịn, dễ rơi mất (CHỌN thành CHON); chấm của font thì không.
        Dấu thanh đi cùng mũ (ầ ấ ẩ) đặt bên phải mũ, cùng hàng, cho khỏi cao quá dòng."""
        db = bbox([self.dot])
        p = getattr(self, "pitch", None) or (db[2] - db[0])
        bb = list(bbox(cs))
        if core_top is not None:
            bb[1] = core_top
        out = list(cs)

        def put(pat, col, row_bottom):              # row_bottom: chỉ số hàng lưới của hàng dưới cùng mẫu
            for r, line in enumerate(reversed(pat)):
                for c, v in enumerate(line):
                    if v == "1":
                        out.extend(transform([self.dot], 1, (col + c) * p - db[0], (row_bottom - r) * p - db[1]))

        beads = bool(getattr(self, "pitch", None))
        marks_tbl = self.DOT_MARKS_BOLD if beads else self.DOT_MARKS
        above = [m for m in marks if m in marks_tbl and m != "\u0323"]
        if beads:
            # font hạt: không theo lưới, dấu sát chữ (cách 0,35 hạt) vì game cắt phần cao hơn ascent của font
            gap = 0.35
            row = (bb[1] - gap * p) / p - 1                  # hàng dưới cùng của dấu (y âm hướng lên)
        else:
            gap = 1
            row = int((bb[1] + p * 0.3) // p) - 2          # chừa một hàng trống trên hàng chấm trên cùng
        prev = None
        side = len(above) == 2 and above[0] in ("\u0302", "\u0306") and above[1] != "\u0303"
        for m in above:
            pat = marks_tbl[m]
            w = len(pat[0])
            if side and prev:                                # dấu thanh bên phải mũ (font chấm: cao hơn một hàng)
                put(pat, prev[1] + prev[2], prev[3] - (0 if beads else 1))
                continue
            col = round(cx / p - w / 2) - (1 if side else 0)
            put(pat, col, row)
            prev = (m, col, w, row)
            row -= len(pat) + gap
        if "\u0323" in marks:
            pat = marks_tbl["\u0323"]
            top = (max(bb[3], 0) / p + gap) if beads else int(max(bb[3], 0) // p + 0.5) + 1
            put(pat, round(cx / p - len(pat[0]) / 2), top + len(pat) - 1)
        return out

    def glyph(self, ch: str):
        return self.f.glyphs[self.idx[ord(ch)]][0]

    def _top(self, ch: str) -> int:
        if not self.has(ch):
            return 0
        bb = bbox(self.glyph(ch))
        return -bb[1] if bb else 0

    def _orient(self) -> int:
        """Chiều đường viền ngoài của font (dấu diện tích của đường lớn nhất trong chữ 'o')."""
        cs = self.glyph("o") if self.has("o") else []
        if not cs:
            return 1
        big = max(cs, key=lambda c: abs(_area(c)))
        return 1 if _area(big) > 0 else -1

    def _fix(self, contours):
        """Đường viền từ Noto: đổi chiều cho khớp font (đường ngoài cùng chiều với chữ o)."""
        if not contours:
            return contours
        big = max(contours, key=lambda c: abs(_area(c)))
        if (1 if _area(big) > 0 else -1) != self.orient:
            return [reverse(c) for c in contours]
        return contours

    def mark(self, m: str) -> list | None:
        """Nét của dấu (tọa độ gốc, chưa đặt chỗ)."""
        if m in self._marks:
            return self._marks[m]
        out = None
        src = ABOVE.get(m)
        if src and self.has(src) and self.has("a"):
            top = -self.xh * 0.92
            out = [c for c in self.glyph(src) if bbox([c])[3] < top] or None
            if out and len(self.glyph(src)) - len(out) != len(self.glyph("a")):
                out = None                                 # chữ có dấu không ghép từ a + dấu: không chắc
            if out and self.overlap:
                out = self._thicken(out)
        if out is None and m in NOTO_MARK and NOTO_MARK[m] in self.noto.gs.keys():
            s = self.xh / self.noto.xh
            out = self._fix(transform(self.noto.contours(NOTO_MARK[m]), s))
            if self.overlap:
                out = self._thicken(out, dot=(m == "\u0323"))
        self._marks[m] = out
        return out

    def _gap(self) -> int:
        """Khoảng cách dấu - đầu chữ, đo trên à của font (không có thì 8% chiều cao chữ x)."""
        if self.has("à") and self.has("a"):
            a, g = bbox(self.glyph("a")), bbox(self.glyph("à"))
            ms = [c for c in self.glyph("à") if bbox([c])[3] < -self.xh * 0.92]
            if ms:
                return max(10, a[1] - bbox(ms)[3])
        return round(self.xh * 0.08)

    def base(self, ch: str):
        """-> (nét, bước tiến) của chữ gốc trong font; ơ ư đ thiếu thì lấy của Noto co theo font."""
        if ch in "iì" and self.has("ı"):
            return self.glyph("ı"), self.f.advances[self.idx[ord("ı")]]
        if self.has(ch):
            cs = self.glyph(ch)
            if ch == "i":                                  # bỏ dấu chấm trên chữ i
                cs = [c for c in cs if bbox([c])[3] > -self.xh * 0.95] or cs
            return cs, self.f.advances[self.idx[ord(ch)]]
        if ch in NOTO_LETTER and self.overlap:
            r = self._compose_letter(ch)
            if r:
                return r
        if ch in NOTO_LETTER:
            n = NOTO_LETTER[ch]
            s = (self.cap / self.noto.cap) if ch.isupper() else (self.xh / self.noto.xh)
            return self._fix(transform(self.noto.contours(n), s)), round(self.noto.advance(n) * s)
        return None, 0

    # ------------------------------------------------------------ ơ ư đ Đ ghép (chỉ khi nét được chồng nhau)
    def _stem(self) -> float:
        for c in "lI":
            if self.has(c):
                b = bbox(self.glyph(c))
                if b:
                    return b[2] - b[0]
        return self.xh * 0.18

    def _ring(self) -> float:
        """Độ dày nét chữ đo trên vòng chữ O (viền ngoài - viền trong), không lẫn chân chữ như l/I."""
        if self.has("O"):
            cs = self.glyph("O")
            if len(cs) == 2:
                a, b = sorted((bbox([c]) for c in cs), key=lambda q: (q[2] - q[0]) * (q[3] - q[1]), reverse=True)
                t = min(b[0] - a[0], a[2] - b[2], b[1] - a[1], a[3] - b[3])
                if t > 0:
                    return t
        return self._stem()

    def _thicken(self, contours, dot: bool = False):
        """Dấu Noto mảnh hơn nét chữ của font → làm dày (đẩy đường viền ra theo pháp tuyến) cho bằng nét chữ.
        Game vẽ chữ nhỏ, không làm mịn: nét mảnh hơn nét chữ bị rơi mất tùy vị trí (CHỌN thành CHON)."""
        stem = self._ring()
        area = sum(abs(_area(c)) for c in contours)
        per = 0.0
        for c in contours:
            pts = [(c[0], c[1])] + [(sg[-2], sg[-1]) for sg in c[2]]
            per += sum(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]))
        stroke = 2 * area / per if per else stem
        # nét dấu ít nhất bằng nét chữ (chữ vẽ 16 px: nét chữ ~1,4 px, nét mảnh hơn dễ rơi)
        want = stem * (self.DOT_WEIGHT if dot else self.MARK_WEIGHT)   # chấm tròn: 2A/P = bán kính
        d = min((want - stroke) / 2, stroke * self.MAX_GROW)
        if d <= 1:
            return contours
        out = []
        for x0, y0, segs in contours:
            pts = [(x0, y0)]
            for sg in segs:
                pts += [(sg[1], sg[2]), (sg[3], sg[4])] if sg[0] == "Q" else [(sg[1], sg[2])]
            if len(pts) > 1 and pts[-1] == pts[0]:
                pts = pts[:-1]
            n = len(pts)
            sign = 1 if _area((x0, y0, [("L", *q) for q in pts[1:]])) > 0 else -1
            moved = []
            for k, (x, y) in enumerate(pts):
                (px, py), (qx, qy) = pts[k - 1], pts[(k + 1) % n]
                tx, ty = qx - px, qy - py
                ln = (tx * tx + ty * ty) ** 0.5 or 1
                nx, ny = ty / ln * sign, -tx / ln * sign
                moved.append((x + nx * d, y + ny * d))
            # dựng lại theo đúng cấu trúc đoạn
            it = iter(moved[1:] + moved[:1])
            ns = []
            for sg in segs:
                if sg[0] == "Q":
                    c1, e1 = next(it), next(it)
                    ns.append(("Q", round(c1[0]), round(c1[1]), round(e1[0]), round(e1[1])))
                else:
                    e1 = next(it)
                    ns.append(("L", round(e1[0]), round(e1[1])))
            out.append((round(moved[0][0]), round(moved[0][1]), ns))
        a0 = sum(abs(_area(c)) for c in contours)
        a1 = sum(abs(_area(c)) for c in out)
        return out if a1 > a0 else contours                 # đẩy sai chiều thì giữ nguyên

    def _rect(self, x0, y0, x1, y1):
        c = (round(x0), round(y0), [("L", round(x1), round(y0)), ("L", round(x1), round(y1)),
                                    ("L", round(x0), round(y1)), ("L", round(x0), round(y0))])
        return c if (1 if _area(c) > 0 else -1) == self.orient else reverse(c)

    def _horn(self, base: str):
        """Móc của ơ/ư cắt từ chữ Noto: phần đường viền ngoài nằm bên phải chữ o/u, khép lại bên trong nét chữ."""
        n = NOTO_LETTER[unicodedata.normalize("NFC", base + "\u031b")]
        whole = self.noto.contours(n)
        plain = self.noto.contours(self.noto.cmap[ord(base)])
        pb = bbox(plain)
        if not whole or not pb:
            return None
        outer = max(whole, key=lambda c: abs(_area(c)))
        pts = [(outer[0], outer[1])] + [(sg[-2], sg[-1]) for sg in outer[2]]
        inset = (pb[2] - pb[0]) * 0.12
        right = [k for k, (x, _) in enumerate(pts) if x > pb[2] - inset]
        if not right:
            return None
        segs = outer[2]
        nseg = len(segs)
        # đoạn liên tiếp dài nhất (vòng tròn) các điểm bên phải
        flags = [(pts[k][0] > pb[2] - inset) for k in range(nseg)]
        best, cur, start, bstart = 0, 0, 0, 0
        for k in range(2 * nseg):
            if flags[k % nseg]:
                if cur == 0:
                    start = k
                cur += 1
                if cur > best:
                    best, bstart = cur, start
            else:
                cur = 0
        best = min(best, nseg)
        if best < 2:
            return None
        k0 = bstart % nseg
        x0, y0 = pts[k0]
        piece = []
        for k in range(k0, k0 + best - 1):
            piece.append(segs[k % nseg])
        piece.append(("L", x0, y0))
        return (x0, y0, piece), pb

    def _compose_letter(self, ch: str):
        low = ch.islower()
        if ch == "Đ" and self.has("Ð"):
            return self.glyph("Ð"), self.f.advances[self.idx[ord("Ð")]]
        if ch in "đĐ":
            bch = "d" if low else "D"
            if not self.has(bch):
                return None
            cs, adv = list(self.glyph(bch)), self.f.advances[self.idx[ord(bch)]]
            b = bbox(cs)
            st = self._stem()
            th = st * 0.62
            if low:                                        # gạch ngang qua thân phải, giữa đỉnh và chiều cao x
                yc = (b[1] + (-self.xh)) / 2
                x1 = b[2] + st * 0.35
                x0 = b[2] - st - self.xh * 0.32
            else:                                          # gạch qua thân trái, giữa chiều cao chữ hoa
                yc = -self.cap / 2
                x0 = b[0] - st * 0.45
                x1 = b[0] + st + self.cap * 0.18
            hy = self.glyph("-") if self.has("-") else None
            hb = bbox(hy) if hy else None
            if hy and len(hy) > 1 and hb and (hb[3] - hb[1]) < st * 2:
                # font chấm điểm / ô vuông: gạch nối gồm nhiều chấm → lấy các chấm của chính font, vắt qua thân dọc
                # (thân trái của Đ, thân phải của đ), chỉ giữ chấm quanh thân để không lẫn vào bụng chữ (thành "B")
                dot = min(hy, key=lambda c: abs(_area(c)))      # một chấm của font
                db = bbox([dot])
                w = db[2] - db[0]
                stem_c = (b[2] - w / 2) if low else (b[0] + w / 2)
                for k in (-1, 0, 1):
                    cs += transform([dot], 1, stem_c + k * w - (db[0] + db[2]) / 2, yc - (db[1] + db[3]) / 2)
            else:
                cs.append(self._rect(x0, yc - th / 2, x1, yc + th / 2))
            return cs, adv
        bch = {"ơ": "o", "ư": "u", "Ơ": "O", "Ư": "U"}[ch]
        if not self.has(bch):
            return None
        r = self._horn(bch)
        if not r:
            return None
        (hx0, hy0, hsegs), pb = r
        s = (self.cap / self.noto.cap) if not low else (self.xh / self.noto.xh)
        cs, adv = list(self.glyph(bch)), self.f.advances[self.idx[ord(bch)]]
        b = bbox(cs)
        # giữ vị trí tương đối với mép phải và đỉnh chữ như ở Noto
        h = transform([(hx0, hy0, hsegs)], s, b[2] - pb[2] * s, b[1] - pb[1] * s)[0]
        if (1 if _area(h) > 0 else -1) != self.orient:
            h = reverse(h)
        cs.append(h)
        extra = max(0, bbox([h])[2] - b[2])
        return cs, adv + round(extra * 0.6)

    def build(self, ch: str):
        """-> (nét, bước tiến) của chữ Việt, None nếu không dựng được."""
        base, marks = _decompose(ch)
        if base == "i" and not any(m in ABOVE for m in marks):
            cs, adv = self.glyph("i"), self.f.advances[self.idx[ord("i")]]       # ị: giữ chấm trên
        else:
            cs, adv = self.base(base)
        if cs is None:
            return None
        cs = list(cs)
        bb = bbox(cs)
        cx = (bb[0] + bb[2]) / 2
        if base.lower() in ("ơ", "ư"):                    # tâm dấu theo phần o/u, không tính móc
            core = self.base("o" if base.lower() == "ơ" else "u")[0] if base.islower() else None
            if core:
                cb = bbox(core)
                cx = (cb[0] + cb[2]) / 2
        top = bb[1]
        if self.dot is not None:
            core_top = None
            if base in ("Ơ", "Ư", "ơ", "ư"):                # dấu đặt theo đầu phần O/U, không theo móc (móc cao hơn)
                c = {"Ơ": "O", "Ư": "U", "ơ": "o", "ư": "u"}[base]
                if self.has(c):
                    core_top = bbox(self.glyph(c))[1]
            return self._dot_marks(cs, marks, cx, core_top), adv
        gap = self._gap()
        for m in marks:
            mc = self.mark(m)
            if not mc:
                return None
            mb = bbox(mc)
            mw = (mb[0] + mb[2]) / 2
            if m == "\u0323":                              # dấu nặng: dưới chân chữ
                y0 = max(0, min(bb[3], 0)) + gap
                placed = transform(mc, 1, cx - mw, y0 - mb[1])
            else:
                placed = transform(mc, 1, cx - mw, top - gap - mb[3])
            cs += placed
            if m != "\u0323":
                top = bbox(placed)[1]
        return cs, adv

    def bounds(self, cs):
        b = bbox(cs)
        return (b[0], b[2], b[1], b[3])


def missing_chars(f: Font) -> list[str]:
    have = set(f.codes)
    return [ch for ch in VI_CHARS if ord(ch) not in have]


def is_latin_text_font(f: Font) -> bool:
    """Font chữ Latin dùng cho ô văn bản (có bảng bước tiến, đủ A-Z a-z); bỏ font Trung/Nhật/Hàn (chữ Việt không
    hiện bằng font đó)."""
    have = set(f.codes)
    if sum(1 for c in f.codes if c >= 0x3000) > 50:
        return False
    return f.layout and all(ord(c) in have for c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def add_vietnamese(f: Font, noto: Noto | None = None) -> tuple[dict[int, int], list[str], list[str]]:
    """Thêm chữ Việt còn thiếu vào font (sửa tại chỗ). -> (chỉ số cũ -> mới, chữ đã thêm, chữ không dựng được)."""
    noto = noto or Noto(serif=True)
    b = Builder(f, noto)
    new, failed = {}, []
    for ch in missing_chars(f):
        r = b.build(ch)
        if r is None:
            failed.append(ch)
        else:
            new[ord(ch)] = r
    if not new:
        return {k: k for k in range(len(f.codes))}, [], failed
    fills = f.glyphs[b.idx[ord("a")]][1] if b.has("a") else (0, 1)
    entries = [(c, k, None) for k, c in enumerate(f.codes)] + [(c, None, r) for c, r in new.items()]
    entries.sort(key=lambda e: e[0])
    remap, glyphs, raws, codes, advs, bnds = {}, [], [], [], [], []
    for c, old, r in entries:
        if old is not None:
            remap[old] = len(codes)
            glyphs.append(f.glyphs[old]); raws.append(f.raw_shapes[old])
            advs.append(f.advances[old] if f.layout else 0)
            bnds.append(f.bounds[old] if f.layout else (0, 0, 0, 0))
        else:
            cs, adv = r
            glyphs.append((cs, fills)); raws.append(None)
            advs.append(adv); bnds.append(b.bounds(cs))
        codes.append(c)
    f.glyphs, f.raw_shapes, f.codes, f.advances, f.bounds = glyphs, raws, codes, advs, bnds
    f.tag.body = font_write(f)
    return remap, [chr(c) for c in new], failed


# ------------------------------------------------------------------ sửa các thẻ tham chiếu chỉ số ký tự
def remap_align_zones(tag: Tag, remap: dict[int, int], n_new: int, base_of: dict[int, int]) -> None:
    """DefineFontAlignZones: mỗi ký tự một bản ghi (10 byte). Chữ mới dùng bản ghi của chữ gốc."""
    b = tag.body
    head, recs, p = b[:3], [], 3
    while p < len(b):
        n = b[p]
        ln = 1 + 4 * n + 1
        recs.append(b[p:p + ln])
        p += ln
    if len(recs) != len(remap):
        return
    out = [None] * n_new
    for old, nw in remap.items():
        out[nw] = recs[old]
    for k in range(n_new):
        if out[k] is None:
            src = base_of.get(k)
            out[k] = recs[src] if src is not None and src < len(recs) else recs[0]
    tag.body = head + b"".join(out)


def remap_text(tag: Tag, remaps: dict[int, dict[int, int]]) -> None:
    """DefineText/DefineText2: đổi chỉ số ký tự của các font đã chen chữ mới."""
    b = tag.body
    _, p = _rect_read(b, 2)
    r = BitReader(b, p)                                    # MATRIX
    if r.ub(1):
        n = r.ub(5); r.sb(n); r.sb(n)
    if r.ub(1):
        n = r.ub(5); r.sb(n); r.sb(n)
    n = r.ub(5); r.sb(n); r.sb(n)
    p = r.align()
    gbits, abits = b[p], b[p + 1]
    head = b[:p]
    p += 2
    recs, font, need = [], None, gbits
    while p < len(b) and b[p] != 0:
        flags = b[p]
        q = p + 1
        if flags & 0x08:
            font = struct.unpack_from("<H", b, q)[0]; q += 2
        if flags & 0x04:
            q += 4 if tag.code == DEFINE_TEXT2 else 3
        if flags & 0x01:
            q += 2
        if flags & 0x02:
            q += 2
        if flags & 0x08:
            q += 2
        cnt = b[q]; q += 1
        rd = BitReader(b, q)
        ents = []
        for _ in range(cnt):
            gi, adv = rd.ub(gbits), rd.sb(abits)
            if font in remaps:
                gi = remaps[font].get(gi, gi)
            need = max(need, gi.bit_length())
            ents.append((gi, adv))
        recs.append((b[p:q], ents))
        p = rd.align()
    tail = b[p:]
    out = bytearray(head + bytes([need, abits]))
    for hd, ents in recs:
        out += hd[:-1] + bytes([len(ents)])
        w = BitWriter()
        for gi, adv in ents:
            w.ub(need, gi); w.sb(abits, adv)
        out += w.bytes()
    tag.body = bytes(out + tail)


def patch_swf_bytes(data: bytes, log=lambda m: None) -> tuple[bytes, int]:
    s = swf_read(data)
    noto = None
    remaps: dict[int, dict[int, int]] = {}
    sizes: dict[int, tuple[int, dict[int, int]]] = {}
    for t in s.tags:
        if t.code not in (DEFINE_FONT2, DEFINE_FONT3):
            continue
        try:
            f = font_read(t)
        except (ValueError, IndexError, struct.error):
            continue
        if not is_latin_text_font(f) or not missing_chars(f):
            continue
        noto = noto or Noto(serif=True)
        old_codes = list(f.codes)
        remap, added, failed = add_vietnamese(f, noto)
        if not added:
            continue
        remaps[f.fid] = remap
        pos = {c: k for k, c in enumerate(f.codes)}
        base_of = {}
        for ch in added:
            bch = _decompose(ch)[0]
            bch = {"ơ": "o", "ư": "u", "Ơ": "O", "Ư": "U", "đ": "d", "Đ": "D"}.get(bch, bch)
            if ord(bch) in old_codes:
                base_of[pos[ord(ch)]] = old_codes.index(ord(bch))
        sizes[f.fid] = (len(f.codes), base_of)
        name = f.name.rstrip(b"\0").decode("utf-8", "replace")
        log(f"Font {name}: thêm {len(added)} chữ tiếng Việt" + (f", chưa dựng được: {''.join(failed)}" if failed else ""))
    if not remaps:
        return data, 0
    for t in s.tags:
        if t.code == ALIGN_ZONES:
            fid = struct.unpack_from("<H", t.body, 0)[0]
            if fid in remaps:
                remap_align_zones(t, remaps[fid], *sizes[fid])
        elif t.code in (DEFINE_TEXT, DEFINE_TEXT2):
            remap_text(t, remaps)
    return swf_write(s), len(remaps)


def swf_files(root: Path) -> list[Path]:
    return sorted(p for p in Path(root).glob("*.swf") if p.is_file())


def patch_swfs(root: Path, backup, log=lambda m: None) -> int:
    n = 0
    for p in swf_files(root):
        try:
            data = p.read_bytes()
            new, k = patch_swf_bytes(data, log)
        except Exception as e:                  # file lạ: bỏ qua, chữ vẫn ghi nhưng có thể thiếu dấu
            log(f"Không thêm được chữ có dấu vào {p.name}: {e}")
            continue
        if k:
            backup.backup(p)
            p.write_bytes(new)
            backup.record_written(p)
            n += 1
    return n
