"""Font tiếng Việt dùng chung cho mọi game (Noto Sans / Noto Serif, giấy phép SIL OFL 1.1: vietsub/data/fonts/OFL.txt).

Cách chính vẫn là ghép dấu từ chính chữ của game (vifont), để chữ Việt cùng kiểu với game. Font chung dùng khi:
- engine đọc thẳng TTF/OTF (Godot, Unreal, Unity dynamic font, Ren'Py): thêm làm font dự phòng cho chữ game thiếu;
- không ghép được dấu từ font của game: vẽ chữ từ font chung vào ảnh chữ của game.
"""
from __future__ import annotations

from pathlib import Path

FONT_DIR = Path(__file__).parent / "data" / "fonts"
SANS = FONT_DIR / "NotoSans-Regular.ttf"
SERIF = FONT_DIR / "NotoSerif-Regular.ttf"


def fallback_font(serif: bool = False) -> Path:
    """Đường dẫn font chung: có chân (game cổ điển, chữ serif) hoặc không chân."""
    return SERIF if serif else SANS


def font_bytes(serif: bool = False) -> bytes:
    return fallback_font(serif).read_bytes()


def render(ch: str, size: int, serif: bool = False):
    """Ảnh RGBA chữ trắng trên nền trong suốt cỡ `size` điểm ảnh, kèm (x, y) của ảnh so với đỉnh dòng và bước tiến.
    -> (ảnh, x, y, advance)."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(str(fallback_font(serif)), size)
    l, t, r, b = font.getbbox(ch)
    img = Image.new("RGBA", (max(1, r - l), max(1, b - t)), (255, 255, 255, 0))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text((-l, -t), ch, font=font, fill=255)
    img.putalpha(mask)
    return img, l, t, round(font.getlength(ch))
