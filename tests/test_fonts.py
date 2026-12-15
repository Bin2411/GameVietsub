from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from vietsub.fonts import check_font_file, replace_font, VI_CHARS


def _font(path, chars):
    names = [".notdef"] + [f"g{ord(c)}" for c in chars]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): f"g{ord(c)}" for c in chars})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0)); pen.lineTo((0, 500)); pen.lineTo((500, 0)); pen.closePath()
    g = pen.glyph()
    fb.setupGlyf({n: g for n in names})
    fb.setupHorizontalMetrics({n: (500, 0) for n in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "T", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    fb.save(str(path))


def test_font_check_and_replace(tmp_path):
    latin = tmp_path / "game_font.woff"
    _font(tmp_path / "latin.ttf", "abcABC")
    from fontTools.ttLib import TTFont
    f = TTFont(str(tmp_path / "latin.ttf")); f.flavor = "woff"; f.save(str(latin))
    r = check_font_file(latin)
    assert not r["ok"] and len(r["missing"]) == len(VI_CHARS)
    vi = tmp_path / "vi.ttf"
    _font(vi, "abcABC" + VI_CHARS)
    assert check_font_file(vi)["ok"]
    replace_font(latin, vi)  # giữ đuôi .woff: tự chuyển định dạng
    assert latin.read_bytes()[:4] == b"wOFF"
    assert check_font_file(latin)["ok"]
