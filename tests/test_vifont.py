from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw  # noqa: E402

from vietsub.formats.spritefont import Font, Page, Texture, dump_font, read_font  # noqa: E402
from vietsub.formats.vifont import VIETNAMESE, add_vietnamese  # noqa: E402
from vietsub.formats.xna_fonts import bmfont  # noqa: E402

READERS = [
    ("Microsoft.Xna.Framework.Content.SpriteFontReader, Microsoft.Xna.Framework.Graphics", 0),
    ("Microsoft.Xna.Framework.Content.Texture2DReader, Microsoft.Xna.Framework.Graphics", 0),
    ("Microsoft.Xna.Framework.Content.ListReader`1[[Microsoft.Xna.Framework.Rectangle, Microsoft.Xna.Framework]]", 0),
    ("Microsoft.Xna.Framework.Content.RectangleReader", 0),
    ("Microsoft.Xna.Framework.Content.ListReader`1[[System.Char, mscorlib]]", 0),
    ("Microsoft.Xna.Framework.Content.CharReader", 0),
    ("Microsoft.Xna.Framework.Content.ListReader`1[[Microsoft.Xna.Framework.Vector3, Microsoft.Xna.Framework]]", 0),
    ("Microsoft.Xna.Framework.Content.Vector3Reader", 0),
]

# chữ giả 8x12: thân chữ ở hàng 4..10 (chữ thường) hoặc 1..10 (chữ hoa / d), dấu ở hàng 0..2
W, H = 8, 12


def _draw(ch: str) -> Image.Image:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    white = (255, 255, 255, 255)
    low = ch.lower()
    tall = ch.isupper() or low in "dh"
    if ch == ".":
        d.rectangle((3, 9, 4, 10), fill=white)
    elif ch == "?":
        d.rectangle((2, 1, 5, 2), fill=white)
        d.rectangle((5, 3, 5, 5), fill=white)
        d.rectangle((3, 9, 4, 10), fill=white)
    elif ch == "'":
        d.rectangle((3, 1, 4, 3), fill=white)
    elif ch == "-":
        d.rectangle((1, 6, 6, 6), fill=white)
    else:
        d.rectangle((1, 1 if tall else 4, 6, 10), outline=white)
        if ch in "éÉ":
            d.line((3, 2, 5, 0) if ch == "é" else (3, 0, 5, -1), fill=white)
        if ch in "êÊ":
            d.line((2, 2, 4, 0), fill=white)
            d.line((4, 0, 6, 2), fill=white)
    return im


def _font(chars: str) -> Font:
    chars = sorted(chars, key=ord)
    tex = Image.new("RGBA", (W * len(chars), H), (0, 0, 0, 0))
    pg = Page(Texture.from_image(tex))
    for i, ch in enumerate(chars):
        tex.alpha_composite(_draw(ch), (i * W, 0))
        pg.glyphs.append((i * W, 0, W, H))
        pg.cropping.append((0, 0, W, H))
        pg.chars.append(ch)
        pg.kerning.append((0.0, float(W), 1.0))
    pg.texture = Texture.from_image(tex)
    return Font("spritefont", READERS, [pg], 14, 0.0, "*")


def test_add_vietnamese_to_spritefont_roundtrip():
    base = "aeiouydxHAEIOUYD.?'-éêÉÊ"
    font = _font(base)
    added, failed = add_vietnamese(font)
    assert failed == []
    assert added == len([c for c in VIETNAMESE if c not in base])
    back = read_font(dump_font(font))
    assert back.kind == "spritefont" and back.default_char == "*"
    chars = back.pages[0].chars
    assert chars == sorted(chars, key=ord)                 # XNA cần bảng ký tự đã sắp xếp
    for ch in "ệỗựĐđẳỉ":
        assert ch in chars
    img = back.pages[0].texture.to_image()
    pg = back.pages[0]
    x, y, w, h = pg.glyphs[chars.index("ệ")]
    assert img.crop((x, y, x + w, y + h)).getchannel("A").getbbox()     # có nét vẽ thật
    xml, page = bmfont(back, "p_0")
    assert f'id="{ord("ệ")}"' in xml and page.size == img.size


REAL = Path("D:/SteamLibrary/steamapps/common/Stardew Valley/Content/Fonts/SmallFont.xnb")


@pytest.mark.skipif(not REAL.exists(), reason="không có Stardew Valley trên máy")
def test_real_stardew_font():
    font = read_font(REAL.read_bytes())
    added, failed = add_vietnamese(font)
    assert added > 80 and not failed
    assert read_font(dump_font(font)).has("ữ")
