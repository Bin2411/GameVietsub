"""Font ảnh trong file .xnb: SpriteFont của XNA/MonoGame (Stardew), DynamicSpriteFont của ReLogic (Terraria) và
SpriteFont kiểu Supergiant (Hades, Hades II: không có danh sách type reader; texture Alpha8; danh sách chỉ mở đầu
bằng số lượng 7 bit; thêm một số nguyên sau khoảng cách chữ).

Đọc/ghi cấu trúc font (texture + ô chữ + căn lề + bảng ký tự + kerning). Ghi ra .xnb không nén (cờ 0x01),
giữ nguyên danh sách type reader của file gốc nên game đọc như file gốc. Texture: Color hoặc DXT1/3/5
(trang mới luôn ghi dạng Color).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .xnb import XnbError, _r7, _rstr, xnb_body

SURFACE_COLOR = 0
SURFACE_ALPHA8 = 12
_BCN = {4: 1, 5: 2, 6: 3}             # Dxt1/Dxt3/Dxt5 -> BC1/BC2/BC3


def _w7(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _wstr(s: str) -> bytes:
    b = s.encode("utf-8")
    return _w7(len(b)) + b


@dataclass
class Texture:
    width: int
    height: int
    rgba: bytes                      # dữ liệu thô: RGBA (Color, đã nhân alpha) hoặc khối DXT1/3/5
    fmt: int = SURFACE_COLOR

    def to_image(self):
        from PIL import Image
        size = (self.width, self.height)
        if self.fmt == SURFACE_COLOR:
            return Image.frombytes("RGBA", size, self.rgba)
        if self.fmt in _BCN:
            return Image.frombytes("RGBA", size, self.rgba, "bcn", _BCN[self.fmt])
        if self.fmt == SURFACE_ALPHA8:                  # trắng đã nhân alpha, như Color
            a = Image.frombytes("L", size, self.rgba)
            return Image.merge("RGBA", (a, a, a, a))
        raise XnbError(f"texture định dạng {self.fmt} chưa hỗ trợ")

    @classmethod
    def from_image(cls, img) -> "Texture":
        img = img.convert("RGBA")
        return cls(img.width, img.height, img.tobytes())


@dataclass
class Page:
    """Một trang font: texture + với mỗi ký tự một ô trên texture (glyph) và độ dời/kích thước khi vẽ
    (cropping) + kerning (trái, rộng, phải)."""
    texture: Texture
    glyphs: list = field(default_factory=list)     # (x, y, w, h)
    cropping: list = field(default_factory=list)   # (x, y, w, h)
    chars: list = field(default_factory=list)      # str 1 ký tự
    kerning: list = field(default_factory=list)    # (a, b, c) float


@dataclass
class Font:
    kind: str                       # "spritefont" | "dynamic" | "sgg" (Supergiant)
    readers: list                   # [(tên reader, version)] của file gốc
    pages: list
    line_spacing: int
    spacing: float
    default_char: str | None
    extra: int = 0                  # sgg: số nguyên sau khoảng cách chữ
    header: bytes = b"\x05\x01"     # sgg: phiên bản + cờ của file gốc
    alpha8: bool = False            # sgg: texture gốc là Alpha8 (trang ghép lại được ghi về Alpha8)

    def glyph(self, ch: str):
        """(page, index) của ký tự, hoặc None."""
        for pg in self.pages:
            try:
                return pg, pg.chars.index(ch)
            except ValueError:
                continue
        return None

    def has(self, ch: str) -> bool:
        return self.glyph(ch) is not None


# ------------------------------------------------------------------ đọc
class _R:
    def __init__(self, b: bytes, p: int):
        self.b, self.p = b, p

    def i32(self) -> int:
        (v,) = struct.unpack_from("<i", self.b, self.p)
        self.p += 4
        return v

    def f32(self) -> float:
        (v,) = struct.unpack_from("<f", self.b, self.p)
        self.p += 4
        return v

    def u8(self) -> int:
        v = self.b[self.p]
        self.p += 1
        return v

    def r7(self) -> int:
        v, self.p = _r7(self.b, self.p)
        return v

    def char(self) -> str:
        b0 = self.b[self.p]
        n = 1 if b0 < 0x80 else 2 if b0 < 0xE0 else 3 if b0 < 0xF0 else 4
        s = self.b[self.p:self.p + n].decode("utf-8")
        self.p += n
        return s

    def texture(self) -> Texture:
        if self.r7() == 0:
            raise XnbError("texture rỗng")
        fmt, w, h, mips = self.i32(), self.i32(), self.i32(), self.i32()
        size = self.i32()
        data = self.b[self.p:self.p + size]
        self.p += size
        for _ in range(mips - 1):
            self.p += self.i32()
        if fmt != SURFACE_COLOR and fmt not in _BCN:
            raise XnbError(f"texture định dạng {fmt} chưa hỗ trợ")
        return Texture(w, h, bytes(data), fmt)

    def rects(self) -> list:
        self.r7()
        n = self.i32()
        out = [struct.unpack_from("<4i", self.b, self.p + 16 * i) for i in range(n)]
        self.p += 16 * n
        return out

    def chars(self) -> list:
        self.r7()
        return [self.char() for _ in range(self.i32())]

    def vec3s(self) -> list:
        self.r7()
        n = self.i32()
        out = [struct.unpack_from("<3f", self.b, self.p + 12 * i) for i in range(n)]
        self.p += 12 * n
        return out


def _is_sgg(b: bytes) -> bool:
    """Thân XNB mở đầu ngay bằng texture (định dạng, rộng, cao, số mip, cỡ dữ liệu) thay vì danh sách reader."""
    if len(b) < 20:
        return False
    fmt, w, h, mips, size = struct.unpack_from("<5i", b, 0)
    return (fmt in (SURFACE_COLOR, SURFACE_ALPHA8) or fmt in _BCN) and 0 < w <= 16384 and 0 < h <= 16384 \
        and mips >= 1 and 0 < size <= len(b) - 20


def _read_sgg(data: bytes, b: bytes) -> Font:
    r = _R(b, 0)
    fmt, w, h, mips, size = (r.i32() for _ in range(5))
    tex = Texture(w, h, bytes(b[20:20 + size]), fmt)
    r.p = 20 + size
    for _ in range(mips - 1):
        r.p += r.i32()

    def rects():
        n = r.r7()
        out = [struct.unpack_from("<4i", b, r.p + 16 * i) for i in range(n)]
        r.p += 16 * n
        return out
    glyphs, crop = rects(), rects()
    chars = [r.char() for _ in range(r.r7())]
    line, spacing, extra = r.i32(), r.f32(), r.i32()
    n = r.r7()
    kern = [struct.unpack_from("<3f", b, r.p + 12 * i) for i in range(n)]
    r.p += 12 * n
    default = r.char() if r.u8() else None
    if r.p != len(b):
        raise XnbError("font Supergiant: thừa dữ liệu cuối file")
    return Font("sgg", [], [Page(tex, glyphs, crop, chars, kern)], line, spacing, default, extra, bytes(data[4:6]),
                fmt == SURFACE_ALPHA8)


def _dump_sgg(font: Font, platform: bytes) -> bytes:
    pg = font.pages[0]
    t = pg.texture
    if t.fmt == SURFACE_COLOR and font.alpha8:
        t = Texture(t.width, t.height, t.to_image().getchannel("A").tobytes(), SURFACE_ALPHA8)
    body = struct.pack("<5i", t.fmt, t.width, t.height, 1, len(t.rgba)) + t.rgba
    for lst in (pg.glyphs, pg.cropping):
        body += _w7(len(lst)) + b"".join(struct.pack("<4i", *x) for x in lst)
    body += _w7(len(pg.chars)) + "".join(pg.chars).encode("utf-8")
    body += struct.pack("<ifi", font.line_spacing, font.spacing, font.extra)
    body += _w7(len(pg.kerning)) + b"".join(struct.pack("<3f", *x) for x in pg.kerning)
    body += (b"\x01" + font.default_char.encode("utf-8")) if font.default_char else b"\x00"
    return b"XNB" + platform + font.header + struct.pack("<I", 10 + len(body)) + body


def read_font(data: bytes) -> Font:
    b = xnb_body(data)
    if _is_sgg(b):
        return _read_sgg(data, b)
    r = _R(b, 0)
    readers = []
    for _ in range(r.r7()):
        name, r.p = _rstr(b, r.p)
        readers.append((name, r.i32()))
    r.r7()                                           # shared resources
    if r.r7() != 1:
        raise XnbError("không phải font")
    main = readers[0][0]
    if main.startswith("ReLogic.Graphics.DynamicSpriteFontReader"):
        spacing, line = r.f32(), r.i32()
        default = r.char()
        pages = []
        for _ in range(r.i32()):
            tex = r.texture()
            pages.append(Page(tex, r.rects(), r.rects(), r.chars(), r.vec3s()))
        return Font("dynamic", readers, pages, line, spacing, default)
    if main.startswith("Microsoft.Xna.Framework.Content.SpriteFontReader"):
        tex = r.texture()
        glyphs, crop, chars = r.rects(), r.rects(), r.chars()
        line, spacing = r.i32(), r.f32()
        kern = r.vec3s()
        default = r.char() if r.u8() else None
        return Font("spritefont", readers, [Page(tex, glyphs, crop, chars, kern)], line, spacing, default)
    raise XnbError(f"reader font lạ: {main[:60]}")


# ------------------------------------------------------------------ ghi
def _rid(font: Font, prefix: str) -> int:
    for i, (n, _) in enumerate(font.readers):
        if n.startswith(prefix):
            return i + 1
    raise XnbError(f"thiếu reader {prefix}")


def _tex(font: Font, t: Texture) -> bytes:
    return (_w7(_rid(font, "Microsoft.Xna.Framework.Content.Texture2DReader"))
            + struct.pack("<5i", t.fmt, t.width, t.height, 1, len(t.rgba)) + t.rgba)


def _list(font: Font, inner: str, items, fmt: str) -> bytes:
    rid = _rid(font, f"Microsoft.Xna.Framework.Content.ListReader`1[[{inner}")
    return _w7(rid) + struct.pack("<i", len(items)) + b"".join(struct.pack(fmt, *x) for x in items)


def _page_lists(font: Font, pg: Page) -> bytes:
    rid_c = _rid(font, "Microsoft.Xna.Framework.Content.ListReader`1[[System.Char")
    return (_list(font, "Microsoft.Xna.Framework.Rectangle", pg.glyphs, "<4i")
            + _list(font, "Microsoft.Xna.Framework.Rectangle", pg.cropping, "<4i")
            + _w7(rid_c) + struct.pack("<i", len(pg.chars)) + "".join(pg.chars).encode("utf-8"))


def dump_font(font: Font, platform: bytes = b"w") -> bytes:
    if font.kind == "sgg":
        return _dump_sgg(font, platform)
    body = _w7(len(font.readers)) + b"".join(_wstr(n) + struct.pack("<i", v) for n, v in font.readers)
    body += _w7(0) + _w7(1)
    if font.kind == "dynamic":
        body += struct.pack("<fi", font.spacing, font.line_spacing) + (font.default_char or "*").encode("utf-8")
        body += struct.pack("<i", len(font.pages))
        for pg in font.pages:
            body += _tex(font, pg.texture) + _page_lists(font, pg)
            body += _list(font, "Microsoft.Xna.Framework.Vector3", pg.kerning, "<3f")
    else:
        pg = font.pages[0]
        body += _tex(font, pg.texture) + _page_lists(font, pg)
        body += struct.pack("<if", font.line_spacing, font.spacing)
        body += _list(font, "Microsoft.Xna.Framework.Vector3", pg.kerning, "<3f")
        body += (b"\x01" + font.default_char.encode("utf-8")) if font.default_char else b"\x00"
    return b"XNB" + platform + b"\x05\x01" + struct.pack("<I", 10 + len(body)) + body
