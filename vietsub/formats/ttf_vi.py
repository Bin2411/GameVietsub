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
        if "vmtx" in font:                                # font CJK có chiều dọc: chép số đo dọc của chữ A
            font["vmtx"][name] = font["vmtx"][cmap[ord("A")]]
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


def _ring_stem(font) -> float | None:
    """Độ dày nét chữ đo trên vòng chữ O (viền ngoài - viền trong)."""
    cm = font.getBestCmap()
    g = font["glyf"]
    if ord("O") not in cm:
        return None
    gl = g[cm[ord("O")]]
    if gl.isComposite() or gl.numberOfContours != 2:
        return None
    c, ends, _ = gl.getCoordinates(g)
    boxes = []
    s = 0
    for e in ends:
        xs = [p[0] for p in c[s:e + 1]]
        ys = [p[1] for p in c[s:e + 1]]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
        s = e + 1
    a, b = sorted(boxes, key=lambda q: (q[2] - q[0]) * (q[3] - q[1]), reverse=True)
    t = min(b[0] - a[0], a[2] - b[2], b[1] - a[1], a[3] - b[3])
    return t if t > 0 else None


def thicken_marks(data: bytes, ratio: float = 0.9) -> tuple[bytes, list[str]]:
    """Font đã có chữ Việt dựng ghép (chữ gốc + dấu): làm dày các nét dấu cho gần bằng nét chữ.
    Game vẽ chữ nhỏ không làm mịn (Godot 16 px): dấu mảnh rơi mất tùy vị trí (CHỌN thành CHON, NGƯỜI mất dấu
    huyền). -> (font mới, tên các dấu đã làm dày); không làm được thì trả lại nguyên dữ liệu."""
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data))
    if "glyf" not in font:
        return data, []
    g = font["glyf"]
    cm = font.getBestCmap()
    stem = _ring_stem(font)
    if not stem:
        return data, []
    marks = set()

    def collect(name):
        gl = g[name]
        if gl.isComposite():
            for c in gl.components:
                collect(c.glyphName)
        else:
            marks.add(name)

    for ch in sf.VI_CHARS:
        n = cm.get(ord(ch))
        if n and g[n].isComposite():
            for c in g[n].components[1:]:               # thành phần đầu là chữ gốc
                collect(c.glyphName)
    done = []
    for name in sorted(marks):
        gl = g[name]
        if gl.numberOfContours <= 0:
            continue
        coords, ends, flags = gl.getCoordinates(g)
        pts = [tuple(p) for p in coords]
        area = per = 0.0
        s = 0
        contours = []
        for e in ends:
            cpts = pts[s:e + 1]
            contours.append((s, cpts))
            a2 = sum(cpts[i - 1][0] * cpts[i][1] - cpts[i][0] * cpts[i - 1][1] for i in range(len(cpts))) / 2
            area += abs(a2)
            per += sum(((cpts[i][0] - cpts[i - 1][0]) ** 2 + (cpts[i][1] - cpts[i - 1][1]) ** 2) ** 0.5
                       for i in range(len(cpts)))
            s = e + 1
        stroke = 2 * area / per if per else stem
        d = min((stem * ratio - stroke) / 2, stroke * 0.35)
        if d <= 1:
            continue
        new = list(pts)
        for s, cpts in contours:
            n = len(cpts)
            a2 = sum(cpts[i - 1][0] * cpts[i][1] - cpts[i][0] * cpts[i - 1][1] for i in range(n)) / 2
            sign = 1 if a2 > 0 else -1
            for k in range(n):
                (px, py), (qx, qy) = cpts[k - 1], cpts[(k + 1) % n]
                tx, ty = qx - px, qy - py
                ln = (tx * tx + ty * ty) ** 0.5 or 1
                # pháp tuyến hướng ra ngoài (TrueType: đường ngoài theo chiều kim đồng hồ, diện tích âm)
                nx, ny = -ty / ln * sign, tx / ln * sign
                new[s + k] = (round(cpts[k][0] - nx * d), round(cpts[k][1] - ny * d))
        old_area = area
        gl.coordinates = type(gl.coordinates)(new)
        c2, _, _ = gl.getCoordinates(g)
        a_new = 0.0
        s = 0
        for e in ends:
            cp = [tuple(p) for p in c2[s:e + 1]]
            a_new += abs(sum(cp[i - 1][0] * cp[i][1] - cp[i][0] * cp[i - 1][1] for i in range(len(cp))) / 2)
            s = e + 1
        if a_new <= old_area:                            # đẩy sai chiều: đảo lại
            gl.coordinates = type(gl.coordinates)([(2 * p[0] - q[0], 2 * p[1] - q[1]) for p, q in zip(pts, new)])
        gl.recalcBounds(g)
        done.append(name)
    if not done:
        return data, []
    for t in ("hdmx", "LTSH", "VDMX"):
        if t in font:
            del font[t]
    out = io.BytesIO()
    font.flavor = None
    font.save(out)
    return out.getvalue(), done
