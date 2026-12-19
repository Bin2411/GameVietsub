"""Thêm chữ tiếng Việt vào font TrueType/OpenType của game, giữ nét chữ gốc.

Dùng chung bộ dựng chữ của swf_font (chữ gốc của font + dấu lấy từ à á â ã ă của chính font; dấu hỏi, nặng, móc ơ ư
và gạch đ khi font thiếu thì lấy từ Noto, co theo chiều cao chữ x/chữ hoa). Font CFF (.otf) được đổi sang TrueType
(glyf, đường cong bậc hai) trước; file vẫn giữ tên cũ, thư viện vẽ chữ nhận dạng theo nội dung.
"""
from __future__ import annotations

import io

from . import swf_font as sf

LATIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
SOURCES = "àáâãăıÀÁÂÃĂÐ-"


def _to_glyf(font) -> None:
    """CFF → glyf (giống công cụ otf2ttf của fontTools)."""
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import newTable
    order = font.getGlyphOrder()
    gs = font.getGlyphSet()
    glyf = newTable("glyf")
    glyf.glyphOrder = order
    glyf.glyphs = {}
    for name in order:
        pen = TTGlyphPen(gs)
        gs[name].draw(Cu2QuPen(pen, 1.0, reverse_direction=True))
        glyf[name] = pen.glyph()
    font["loca"] = newTable("loca")
    font["glyf"] = glyf
    for t in ("CFF ", "CFF2", "VORG"):
        if t in font:
            del font[t]
    maxp = font["maxp"]
    maxp.tableVersion = 0x00010000
    for k, v in dict(maxZones=1, maxTwilightPoints=0, maxStorage=0, maxFunctionDefs=0, maxInstructionDefs=0,
                     maxStackElements=0, maxSizeOfInstructions=0, maxComponentElements=0, maxPoints=0,
                     maxContours=0, maxCompositePoints=0, maxCompositeContours=0, maxComponentDepth=0).items():
        setattr(maxp, k, v)
    font["head"].glyphDataFormat = 0
    if "post" in font:
        font["post"].formatType = 3.0
    font.sfntVersion = "\x00\x01\x00\x00"


class _Reader(sf.Noto):
    """Đọc nét chữ của font game theo cách của swf_font.Noto (y hướng xuống)."""

    def __init__(self, font):                       # không gọi Noto.__init__ (không nạp Noto)
        from fontTools.pens.recordingPen import DecomposingRecordingPen
        self.f = font
        self.gs = font.getGlyphSet()
        self.cmap = font.getBestCmap()
        self.Pen = DecomposingRecordingPen


def is_latin_text_font(data: bytes) -> bool:
    """Font chữ Latin (không phải font Trung/Nhật/Hàn hay Thái: chữ Việt không hiện bằng các font đó)."""
    from fontTools.ttLib import TTFont
    try:
        cm = TTFont(io.BytesIO(data), lazy=True).getBestCmap()
    except Exception:
        return False
    cjk = sum(1 for c in cm if 0x3040 <= c <= 0x9FFF or 0xAC00 <= c <= 0xD7AF)
    thai = sum(1 for c in cm if 0x0E00 <= c <= 0x0E7F)
    return cjk < 500 and thai < 20 and all(ord(c) in cm for c in LATIN)


def missing(data: bytes, chars: str = sf.VI_CHARS) -> list[str]:
    from fontTools.ttLib import TTFont
    cm = TTFont(io.BytesIO(data), lazy=True).getBestCmap()
    return [c for c in chars if ord(c) not in cm]


def add_vietnamese(data: bytes, noto: sf.Noto | None = None) -> tuple[bytes, list[str], list[str]]:
    """-> (font mới, chữ đã thêm, chữ không dựng được). Font đã đủ chữ Việt thì trả lại nguyên dữ liệu."""
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data))
    cmap = font.getBestCmap()
    todo = [c for c in sf.VI_CHARS if ord(c) not in cmap]
    if not todo or not all(ord(c) in cmap for c in LATIN):
        return data, [], todo
    if "glyf" not in font:
        _to_glyf(font)
    rd = _Reader(font)
    hmtx = font["hmtx"]
    codes = sorted({ord(c) for c in LATIN + SOURCES + sf.VI_CHARS if ord(c) in cmap})
    glyphs, adv = [], []
    for c in codes:
        name = cmap[c]
        glyphs.append((rd.contours(name), (0, 1)))
        adv.append(hmtx[name][0])
    f = sf.Font(sf.Tag(0, b""), 0, 0x80, 0, b"", glyphs, codes, advances=adv, raw_shapes=[None] * len(codes))
    b = sf.Builder(f, noto or sf.Noto(serif=False), overlap=True)
    order = list(font.getGlyphOrder())
    added, failed = [], []
    for ch in todo:
        try:
            r = b.build(ch)
        except Exception:
            r = None
        if not r:
            failed.append(ch)
            continue
        cs, a = r
        pen = TTGlyphPen(None)
        for x0, y0, segs in cs:
            pen.moveTo((x0, -y0))
            for s in segs:
                if s[0] == "L":
                    pen.lineTo((s[1], -s[2]))
                else:
                    pen.qCurveTo((s[1], -s[2]), (s[3], -s[4]))
            pen.closePath()
        name = f"uni{ord(ch):04X}"
        while name in font["glyf"].glyphs:
            name += ".vi"
        g = pen.glyph()
        g.recalcBounds(font["glyf"])
        font["glyf"][name] = g
        order.append(name)
        hmtx[name] = (a, getattr(g, "xMin", 0))
        for t in font["cmap"].tables:
            if t.isUnicode():
                t.cmap[ord(ch)] = name
        added.append(ch)
    if not added:
        return data, [], failed
    font.setGlyphOrder(order)
    font["glyf"].glyphOrder = order
    for t in ("hdmx", "LTSH", "VDMX"):
        if t in font:
            del font[t]
    out = io.BytesIO()
    font.save(out)
    return out.getvalue(), added, failed
