"""Font tiếng Việt dùng chung: có trong app, đủ chữ Việt, kèm giấy phép, vẽ được chữ."""
import pytest

from vietsub import vi_fonts
from vietsub.formats.vifont import VIETNAMESE


@pytest.mark.parametrize("serif", [False, True])
def test_fallback_font_covers_vietnamese(serif):
    ttlib = pytest.importorskip("fontTools.ttLib")
    p = vi_fonts.fallback_font(serif)
    cmap = ttlib.TTFont(str(p)).getBestCmap()
    assert not [c for c in list(VIETNAMESE) + ["đ", "Đ"] if ord(c) not in cmap]
    assert "Open Font License" in (vi_fonts.FONT_DIR / "OFL.txt").read_text(encoding="utf-8")


def test_render_glyph():
    pytest.importorskip("PIL")
    img, x, y, adv = vi_fonts.render("ệ", 32, serif=True)
    assert img.mode == "RGBA" and img.getchannel("A").getbbox() and adv > 0 and img.height > img.width * 0.8
