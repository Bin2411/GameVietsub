"""Thêm chữ tiếng Việt vào font ảnh của game (SpriteFont / DynamicSpriteFont) bằng cách ghép từ nét chữ gốc:
dấu sắc/huyền/ngã/mũ/trăng lấy từ các chữ có sẵn (é, è, ã, ê, ă...), dấu hỏi tạo từ dấu "?", dấu nặng từ ".",
móc của ơ/ư từ dấu nháy "'", gạch của đ từ "-". Nhờ vậy chữ mới cùng kiểu dáng với chữ gốc của game.
"""
from __future__ import annotations

import unicodedata

from .spritefont import Font, Page, Texture

GRAVE, ACUTE, HOOK, TILDE, DOT = "̀", "́", "̉", "̃", "̣"
BREVE, CIRC, HORN = "̆", "̂", "̛"
TONES = (GRAVE, ACUTE, HOOK, TILDE, DOT)
MODS = (BREVE, CIRC, HORN)

_LOWER = ("aăâeêioôơuưy")
VIETNAMESE = sorted({unicodedata.normalize("NFC", b + t) for b in _LOWER for t in ("",) + TONES}
                    | {"đ"})
VIETNAMESE = sorted(set(VIETNAMESE) | {c.upper() for c in VIETNAMESE})

# (dấu, chữ có dấu, chữ gốc) để tách dấu ra từ font
_MARK_SOURCES = {
    ACUTE: [("é", "e"), ("á", "a"), ("ó", "o")],
    GRAVE: [("è", "e"), ("à", "a"), ("ò", "o")],
    TILDE: [("ã", "a"), ("õ", "o"), ("ñ", "n")],
    CIRC: [("ê", "e"), ("â", "a"), ("ô", "o")],
    BREVE: [("ă", "a"), ("ŭ", "u"), ("й", "и"), ("ğ", "g")],
}


class Glyph:
    """Ảnh chữ (RGBA) + vị trí trong ô dòng (x, y = cropping) + kerning (a, b, c)."""

    def __init__(self, img, x: int, y: int, kern):
        self.img, self.x, self.y, self.kern = img, x, y, tuple(kern)

    def ink(self):
        bb = self.img.getchannel("A").getbbox()
        if not bb:
            return None
        return (self.x + bb[0], self.y + bb[1], self.x + bb[2], self.y + bb[3])

    def crop_ink(self):
        bb = self.img.getchannel("A").getbbox()
        if not bb:
            return self
        return Glyph(self.img.crop(bb), self.x + bb[0], self.y + bb[1], self.kern)


def _paste(base: Glyph, part, px: int, py: int) -> Glyph:
    """Dán ảnh `part` vào ô của `base` tại toạ độ ô (px, py); nới canvas khi cần."""
    from PIL import Image
    x0, y0 = min(base.x, px), min(base.y, py)
    x1 = max(base.x + base.img.width, px + part.width)
    y1 = max(base.y + base.img.height, py + part.height)
    canvas = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    canvas.alpha_composite(base.img, (base.x - x0, base.y - y0))
    canvas.alpha_composite(part, (px - x0, py - y0))
    return Glyph(canvas, x0, y0, base.kern)


class Composer:
    def __init__(self, font: Font):
        self.font = font
        self._pages = {}
        self.marks: dict[tuple[str, bool], tuple] = {}
        self.missing: list[str] = []
        self.override: dict[str, Glyph] = {}
        self._bad: set[str] = set()

    def get(self, ch: str) -> Glyph | None:
        if ch in self.override:
            return self.override[ch]
        g = self.font.glyph(ch)
        if g is None:
            return None
        pg, i = g
        key = id(pg)
        if key not in self._pages:
            self._pages[key] = pg.texture.to_image()
        x, y, w, h = pg.glyphs[i]
        cx, cy, _, _ = pg.cropping[i]
        img = self._pages[key].crop((x, y, x + w, y + h))
        return Glyph(img, cx, cy, pg.kerning[i] if i < len(pg.kerning) else (0, w, 0))

    # ---------------- số đo chung
    def _metric(self, chars: str, which: int, fallback: int) -> int:
        for c in chars:
            g = self.get(c)
            if g and g.ink():
                return g.ink()[which]
        return fallback

    def x_top(self) -> int:
        return self._metric("xzvwm", 1, 0)

    def cap_top(self) -> int:
        return self._metric("HEIT", 1, 0)

    def baseline(self) -> int:
        return self._metric("xHnm", 3, self.font.line_spacing)

    def unit(self) -> int:
        """Độ dày nét chữ: cạnh nhỏ của dấu chấm, hoặc bề ngang thân chữ l/I nếu mảnh hơn (font có dấu chấm tròn
        to gấp đôi nét chữ, như TalkFont của Dark Souls: tính theo chấm thì dấu nặng, móc ư lệch xa chữ)."""
        sizes = []
        g = self.get(".")
        if g and g.ink():
            i = g.ink()
            sizes.append(min(i[2] - i[0], i[3] - i[1]))
        for ch in "lI":                                    # bề ngang nét ở giữa thân (bỏ chân serif)
            g = self.get(ch)
            if g and g.ink():
                bb = g.img.getchannel("A").getbbox()
                a = g.img.getchannel("A")
                y = (bb[1] + bb[3]) // 2
                run = best = 0
                for x in range(bb[0], bb[2]):
                    run = run + 1 if a.getpixel((x, y)) >= 128 else 0
                    best = max(best, run)
                if best:
                    sizes.append(best)
        return max(1, min(sizes)) if sizes else 1

    def color(self):
        g = self.get("o") or self.get("O")
        if g:
            data = g.img.get_flattened_data() if hasattr(g.img, "get_flattened_data") else g.img.getdata()
            px = max(data, key=lambda p: (p[3], p[0] + p[1] + p[2]))
            if px[3]:
                return px
        return (255, 255, 255, 255)

    def pattern(self, rows: list[str], height: int | None = None):
        """Vẽ dấu theo ô điểm ảnh; mỗi ô = một nét chữ, nhưng cả dấu không cao quá `height`."""
        from PIL import Image
        u = self.unit()
        if height:
            u = max(1, min(u, round(height / len(rows))))
        img = Image.new("RGBA", (len(rows[0]) * u, len(rows) * u), (0, 0, 0, 0))
        col = self.color()
        for y, r in enumerate(rows):
            for x, c in enumerate(r):
                if c == "X":
                    img.paste(col, (x * u, y * u, (x + 1) * u, (y + 1) * u))
        return img

    # ---------------- dấu
    def mark(self, mark: str, upper: bool):
        """(ảnh dấu, khoảng hở với chữ, lệch ngang so với tâm chữ)."""
        key = (mark, upper)
        if key in self.marks:
            return self.marks[key]
        res = None
        for acc, base in _MARK_SOURCES.get(mark, []):
            if upper:
                acc, base = acc.upper(), base.upper()
            ga, gb = self.get(acc), self.get(base)
            if not ga or not gb or not ga.ink() or not gb.ink():
                continue
            bt = gb.ink()[1]
            top_rows = bt - ga.y
            if top_rows <= 0:
                continue
            part = Glyph(ga.img.crop((0, 0, ga.img.width, top_rows)), ga.x, ga.y, ga.kern).crop_ink()
            pi = part.ink()
            if not pi:
                continue
            bi = gb.ink()
            res = (part.img, bt - pi[3], (pi[0] + pi[2]) / 2 - (bi[0] + bi[2]) / 2)
            break
        if res is None:
            res = self._fallback_mark(mark, upper)
        self.marks[key] = res
        return res

    def _fallback_mark(self, mark: str, upper: bool):
        from PIL import ImageOps
        if upper:                                     # chữ hoa: mượn dấu của chữ thường
            low = self.mark(mark, False)
            if low:
                return low
        mirror = {GRAVE: ACUTE, ACUTE: GRAVE}.get(mark)
        if mirror:
            for acc, base in _MARK_SOURCES[mirror]:
                if self.get(acc) and self.get(base):
                    m = self.mark(mirror, upper)
                    if m:
                        return ImageOps.mirror(m[0]), m[1], -m[2]
        return self._synth_mark(mark, upper)

    def _ref_height(self, upper: bool) -> tuple[int, int]:
        """Cao, rộng chuẩn của một dấu (theo dấu sắc, hoặc 1/3 chiều cao chữ x)."""
        for acc, base in _MARK_SOURCES[ACUTE] + _MARK_SOURCES[CIRC]:
            if upper:
                acc, base = acc.upper(), base.upper()
            ga, gb = self.get(acc), self.get(base)
            if ga and gb and ga.ink() and gb.ink():
                h = gb.ink()[1] - ga.ink()[1]
                if h > 1:
                    return h, max(2, ga.ink()[2] - ga.ink()[0])
        xh = self.baseline() - self.x_top()
        return max(2, xh // 3), max(2, xh // 2)

    def _synth_mark(self, mark: str, upper: bool):
        h, _ = self._ref_height(upper)
        gap = max(1, min(self.unit(), h // 3))
        if mark == HOOK:
            return self.pattern(["XX.", "..X", ".X."], h - gap), gap, 0.0
        if mark == BREVE:
            return self.pattern(["X..X", ".XX."], max(2, (h - gap) * 2 // 3)), gap, 0.0
        if mark == CIRC:
            return self.pattern([".X.", "X.X"], max(2, (h - gap) * 2 // 3)), gap, 0.0
        if mark == TILDE:
            return self.pattern([".X.X", "X.X."], max(2, (h - gap) * 2 // 3)), gap, 0.0
        if mark == ACUTE:
            return self.pattern([".X", "X."], h - gap), gap, 0.0
        if mark == GRAVE:
            return self.pattern(["X.", ".X"], h - gap), gap, 0.0
        return None

    # ---------------- dựng chữ
    def _dotless_i(self, upper: bool) -> Glyph | None:
        if upper:
            return self.get("I")
        g = self.get("ı")
        if g:
            return g
        src = self.get("í") or self.get("ì")
        if not src:
            return None
        cut = self.x_top() - src.y
        if cut <= 0:
            return None
        img = src.img.copy()
        img.paste((0, 0, 0, 0), (0, 0, img.width, cut))
        return Glyph(img, src.x, src.y, src.kern)

    def _put_above(self, g: Glyph, mark: str, upper: bool) -> Glyph | None:
        m = self.mark(mark, upper)
        if not m:
            return None
        img, gap, dx = m
        ink = g.ink()
        cx = (ink[0] + ink[2]) / 2 + dx
        return _paste(g, img, round(cx - img.width / 2), ink[1] - gap - img.height)

    def _put_dot(self, g: Glyph, base_ink) -> Glyph | None:
        d = self.get(".")
        if not d or not d.ink():
            return None
        d = d.crop_ink()
        gap = max(1, self.unit())
        cx = (base_ink[0] + base_ink[2]) / 2
        return _paste(g, d.img, round(cx - d.img.width / 2), self.baseline() + gap)

    def _horn(self, g: Glyph, upper: bool) -> Glyph | None:
        from PIL import Image
        # dấu nháy cong ’ giống hình móc hơn nháy thẳng ' (font serif: một vạch dọc); móc nhô ra ngoài mép phải,
        # chỉ chạm nét chữ ở chân móc (dán đè vào nét thì nhìn như chữ không dấu)
        ap = next((a for a in (self.get("’"), self.get("'")) if a and a.ink()), None)
        if not ap:
            return None
        ap = ap.crop_ink()
        ink = g.ink()
        top = self.cap_top() if upper else self.x_top()
        hh = max(2, round((self.baseline() - self.x_top()) * 0.45))
        ww = max(2, round(ap.img.width * hh / max(1, ap.img.height)))
        img = ap.img.resize((ww, hh), Image.LANCZOS if min(ww, hh) > 6 else Image.NEAREST)
        u = self.unit()
        out = _paste(g, img, ink[2] - max(1, round(ww * 0.3)), top - hh + u)
        a, b, c = out.kern
        extra = max(0, (out.ink()[2]) - ink[2])
        out.kern = (a, b + extra, c)
        return out

    def _dstroke(self, upper: bool) -> Glyph | None:
        if upper and self.get("Ð"):
            g = self.get("Ð")
            return Glyph(g.img, g.x, g.y, g.kern)
        d, bar = self.get("D" if upper else "d"), self.get("-")
        if not d or not bar or not d.ink() or not bar.ink():
            return None
        from PIL import Image
        bar = bar.crop_ink()
        di = d.ink()
        w = max(3, round((di[2] - di[0]) * 0.6))
        img = bar.img.resize((w, bar.img.height), Image.NEAREST)
        if upper:                                     # gạch ngang ở nửa thân chữ, bên trái
            y = round((di[1] + di[3]) / 2 - img.height / 2)
            return _paste(d, img, di[0] - self.unit(), y)
        y = round(di[1] + (self.x_top() - di[1]) * 0.45 - img.height / 2)
        return _paste(d, img, di[2] - w + self.unit(), y)

    def build_fresh(self, ch: str) -> Glyph | None:
        """Dựng lại chữ dù font đã có (bản có sẵn bị lệch): không dùng chính nó làm chữ cơ sở."""
        self._skip = ch
        try:
            return self.build(ch)
        finally:
            self._skip = None

    _skip = None

    def build(self, ch: str) -> Glyph | None:
        if ch in "đĐ":
            return self._dstroke(ch == "Đ")
        nfd = unicodedata.normalize("NFD", ch)
        base, rest = nfd[0], nfd[1:]
        upper = base.isupper()
        mod = next((m for m in rest if m in MODS), "")
        tone = next((t for t in rest if t in TONES), "")
        mid = unicodedata.normalize("NFC", base + mod)
        g = None
        if mid != self._skip and (mid in self.override or (self.font.has(mid) and mid not in self._bad)):
            g = self.get(mid)
        elif mod == HORN:
            b = self.get(base)
            g = self._horn(b, upper) if b else None
        elif mod:
            b = self.get(base)
            g = self._put_above(b, mod, upper) if b and b.ink() else None
        else:
            if base in "iI" and tone and tone != DOT:
                g = self._dotless_i(upper)
            else:
                g = self.get(base)
        if g is None or not g.ink():
            return None
        if not tone:
            return g
        if tone == DOT:
            b = self.get(base)
            return self._put_dot(g, (b or g).ink())
        return self._put_above(g, tone, upper)


def _pack(glyphs: dict[str, Glyph], width: int = 256, pad: int = 1):
    """Xếp các ảnh chữ lên một texture; trả (ảnh, {ký tự: (x, y, w, h)})."""
    from PIL import Image
    x = y = row_h = 0
    pos = {}
    for ch, g in glyphs.items():
        w, h = g.img.size
        if x + w + pad > width:
            x, y, row_h = 0, y + row_h + pad, 0
        pos[ch] = (x, y, w, h)
        x += w + pad
        row_h = max(row_h, h)
    height = 1
    while height < y + row_h + pad:
        height *= 2
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for ch, g in glyphs.items():
        img.alpha_composite(g.img, pos[ch][:2])
    return img, pos


def _misaligned(comp: Composer, ch: str) -> bool:
    """Chữ có sẵn nhưng lệch dòng so với chữ gốc (ví dụ ơ/ư lấy từ font khác): đáy chữ không khớp."""
    nfd = unicodedata.normalize("NFD", ch)
    if DOT in nfd or ch in "đĐ":
        return False
    g, b = comp.get(ch), comp.get(nfd[0])
    if not g or not b or not g.ink() or not b.ink():
        return False
    return abs(g.ink()[3] - b.ink()[3]) >= 2


def _order(ch: str) -> int:
    nfd = unicodedata.normalize("NFD", ch)
    return len(nfd)                                   # chữ có ít dấu dựng trước (ơ trước ớ)


def build_missing(font: Font, chars=VIETNAMESE) -> tuple[dict[str, Glyph], list[str], list[str]]:
    """Trả (chữ dựng mới, chữ không dựng được, chữ có sẵn bị lệch cần thay)."""
    comp = Composer(font)
    bad = [ch for ch in chars if font.has(ch) and _misaligned(comp, ch)]
    comp._bad = set(bad)
    made, failed = {}, []
    for ch in sorted(chars, key=_order):
        if font.has(ch) and ch not in bad:
            continue
        if ch in bad:
            g = comp.build_fresh(ch)
        else:
            g = comp.build(ch)
        if g is None:
            failed.append(ch)
        else:
            made[ch] = g
            comp.override[ch] = g
    return made, failed, bad


def add_vietnamese(font: Font, chars=VIETNAMESE) -> tuple[int, list[str]]:
    """Thêm chữ tiếng Việt còn thiếu vào font (sửa tại chỗ). Trả (số chữ thêm, các chữ không dựng được)."""
    made, failed, bad = build_missing(font, chars)
    if not made:
        return 0, failed
    for ch in bad:                                     # bỏ bản lệch có sẵn, dùng bản dựng lại
        if ch not in made:
            continue
        for pg in font.pages:
            if ch in pg.chars:
                i = pg.chars.index(ch)
                for lst in (pg.chars, pg.glyphs, pg.cropping, pg.kerning):
                    if i < len(lst):
                        del lst[i]
    if font.kind == "dynamic":
        img, pos = _pack(made, 256 if font.line_spacing < 48 else 512)
        pg = Page(Texture.from_image(img))
        for ch, g in made.items():
            x, y, w, h = pos[ch]
            pg.glyphs.append((x, y, w, h))
            pg.cropping.append((g.x, g.y, w, h))
            pg.chars.append(ch)
            pg.kerning.append(g.kern)
        font.pages.append(pg)
    else:
        from PIL import Image
        pg = font.pages[0]
        old = pg.texture.to_image()
        add, pos = _pack(made, old.width)
        tex = Image.new("RGBA", (old.width, old.height + add.height), (0, 0, 0, 0))
        tex.paste(old, (0, 0))
        tex.paste(add, (0, old.height))
        pg.texture = Texture.from_image(tex)
        rows = list(zip(pg.chars, pg.glyphs, pg.cropping, pg.kerning))
        for ch, g in made.items():
            x, y, w, h = pos[ch]
            rows.append((ch, (x, y + old.height, w, h), (g.x, g.y, w, h), g.kern))
        rows.sort(key=lambda r: ord(r[0]))               # XNA tra ký tự bằng tìm kiếm nhị phân
        pg.chars = [r[0] for r in rows]
        pg.glyphs = [r[1] for r in rows]
        pg.cropping = [r[2] for r in rows]
        pg.kerning = [r[3] for r in rows]
    return len(made), failed
