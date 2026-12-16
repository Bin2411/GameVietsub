"""Font có dấu tiếng Việt cho game XNA / MonoGame / FNA.

Chung cho mọi game: find_fonts() tìm mọi font ảnh (SpriteFont, DynamicSpriteFont) theo type reader, không theo tên;
patch_fonts_inplace() thêm chữ có dấu vào từng font và ghi đè tại chỗ (có sao lưu) – dùng cho cách ghi mặc định.

Theo hệ mod (font đặt trong gói bản dịch, không sửa file game):
- ReLogic Resource Pack (Terraria): thêm một trang chữ tiếng Việt vào mọi font, bỏ trang chữ Hán cho nhẹ.
- SMAPI Content Patcher (Stardew Valley): SpriteFont1/SmallFont/tinyFont thêm chữ; tạo thêm font BmFont (.fnt + ảnh)
  cho chữ kiểu SpriteText (tên nhân vật, tiêu đề) và nút chọn ngôn ngữ, dùng cho ngôn ngữ riêng của app.

Font chỉ dựng lại khi chưa có hoặc khi FONT_VERSION đổi (dựng font Terraria mất vài chục giây).
"""
from __future__ import annotations

import json
from pathlib import Path

from .spritefont import Font, read_font, dump_font
from .vifont import Composer, add_vietnamese

FONT_VERSION = 2
CJK_START = 0x2E80
TERRARIA_FONTS = ("Mouse_Text", "Death_Text", "Item_Stack", "Combat_Text", "Combat_Crit")
STARDEW_FONTS = ("SpriteFont1", "SmallFont", "tinyFont")
STAMP = "gamevietsub_fonts.json"


def _fresh(out_dir: Path, names) -> bool:
    try:
        st = json.loads((out_dir / STAMP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return st.get("version") == FONT_VERSION and all((out_dir / f"{n}.xnb").exists() for n in names)


def _stamp(out_dir: Path, names, info: dict):
    (out_dir / STAMP).write_text(json.dumps({"version": FONT_VERSION, "fonts": list(names), **info},
                                            ensure_ascii=False, indent=2), encoding="utf-8")


def vietnamese_fonts(src_dir: Path, out_dir: Path, names, log=lambda m: None,
                     drop_cjk: bool = False) -> dict[str, Font]:
    """Đọc font gốc, thêm chữ tiếng Việt, ghi .xnb vào out_dir. Trả {tên: Font đã thêm chữ}.
    drop_cjk: bỏ các trang chỉ chứa chữ Hán/Nhật/Hàn (font Terraria lưu không nén sẽ nhẹ đi ~15 lần)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fonts, info = {}, {}
    for n in names:
        src = src_dir / f"{n}.xnb"
        if not src.exists():
            continue
        data = src.read_bytes()
        font = read_font(data)
        added, failed = add_vietnamese(font)
        if drop_cjk and font.kind == "dynamic":
            font.pages = [pg for pg in font.pages if any(ord(c) < CJK_START for c in pg.chars)]
        (out_dir / f"{n}.xnb").write_bytes(dump_font(font, data[3:4]))
        fonts[n] = font
        info[n] = {"added": added, "failed": "".join(failed)}
        log(f"Font {n}: thêm {added} chữ tiếng Việt" + (f", chưa dựng được: {''.join(failed)}" if failed else ""))
    _stamp(out_dir, list(fonts), info)
    return fonts


FONT_READERS = ("Microsoft.Xna.Framework.Content.SpriteFontReader", "ReLogic.Graphics.DynamicSpriteFontReader")


def find_fonts(content: Path) -> list[Path]:
    """Mọi file font ảnh trong Content (nhận theo type reader). Xem thư mục/tên có chữ "font" trước;
    không có thì quét cả Content."""
    from .xnb import MAX_TEXT_XNB, main_reader
    files = [f for f in sorted(content.rglob("*.xnb")) if f.stat().st_size < MAX_TEXT_XNB]
    likely = [f for f in files if "font" in f.relative_to(content).as_posix().lower()]
    for group in (likely, [f for f in files if f not in set(likely)]):
        found = [f for f in group if main_reader(f).startswith(FONT_READERS)]
        if found:
            return found
    return []


def patch_fonts_inplace(content: Path, backup, log=lambda m: None) -> int:
    """Thêm chữ có dấu vào mọi font của game, ghi đè tại chỗ (sao lưu trước). Trả số font đã sửa."""
    n = 0
    for f in find_fonts(content):
        try:
            data = f.read_bytes()
            font = read_font(data)
            added, failed = add_vietnamese(font)
            if not added:
                continue
            backup.backup(f)
            f.write_bytes(dump_font(font, data[3:4]))
            backup.record_written(f)
            n += 1
            log(f"Font {f.name}: thêm {added} chữ tiếng Việt" + (f", chưa dựng được: {''.join(failed)}" if failed else ""))
        except Exception as e:                    # font lạ: bỏ qua, chữ vẫn hiện nhưng có thể thiếu dấu
            log(f"Không thêm được chữ có dấu vào font {f.name}: {e}")
    return n


def terraria_fonts(game_content: Path, pack_dir: Path, log=lambda m: None) -> bool:
    out = pack_dir / "Content" / "Fonts"
    names = [f.stem for f in find_fonts(game_content / "Fonts")] or list(TERRARIA_FONTS)
    if _fresh(out, names):
        return True
    return bool(vietnamese_fonts(game_content / "Fonts", out, names, log, drop_cjk=True))


# ------------------------------------------------------------------ Stardew: BmFont + nút ngôn ngữ
def bmfont(font: Font, page_name: str) -> tuple[str, object]:
    """Đổi SpriteFont (một trang) sang BmFont XML + ảnh trang (Pillow Image)."""
    pg = font.pages[0]
    img = pg.texture.to_image()
    comp = Composer(font)
    base = comp.baseline()
    rows = []
    for ch, (x, y, w, h), (cx, cy, _, _), (a, b, c) in zip(pg.chars, pg.glyphs, pg.cropping, pg.kerning):
        adv = round(a + b + c + font.spacing)
        rows.append(f'    <char id="{ord(ch)}" x="{x}" y="{y}" width="{w}" height="{h}" xoffset="{round(a + cx)}" '
                    f'yoffset="{cy}" xadvance="{adv}" page="0" chnl="15" />')
    xml = (
        '<?xml version="1.0"?>\n<font>\n'
        f'  <info face="GameVietsub" size="{font.line_spacing}" bold="0" italic="0" charset="" unicode="1" '
        'stretchH="100" smooth="0" aa="1" padding="0,0,0,0" spacing="1,1" outline="0"/>\n'
        f'  <common lineHeight="{font.line_spacing}" base="{base}" scaleW="{img.width}" scaleH="{img.height}" '
        'pages="1" packed="0" alphaChnl="0" redChnl="4" greenChnl="4" blueChnl="4"/>\n'
        f'  <pages>\n    <page id="0" file="{page_name}" />\n  </pages>\n'
        f'  <chars count="{len(rows)}">\n' + "\n".join(rows) + "\n  </chars>\n</font>\n")
    return xml, img


def _read_texture(path: Path):
    from .xnb import _rstr, xnb_body
    from .spritefont import _R
    b = xnb_body(path.read_bytes())
    r = _R(b, 0)
    for _ in range(r.r7()):
        _, r.p = _rstr(b, r.p)
        r.i32()
    r.r7()
    return r.texture().to_image()


def language_button(game_content: Path, font: Font, text: str = "TIẾNG VIỆT"):
    """Nút 174x78 (trên: thường, dưới: rê chuột) dựng từ nút English của game, chữ vẽ bằng font đã thêm dấu."""
    from collections import Counter
    from PIL import Image
    sheet = _read_texture(game_content / "LooseSprites" / "LanguageButtons.xnb")
    comp = Composer(font)
    out = Image.new("RGBA", (174, 78), (0, 0, 0, 0))
    for half in (0, 1):
        btn = sheet.crop((0, 39 * half, 174, 39 * half + 39)).convert("RGBA")
        inner = (10, 7, 164, 32)
        bg = btn.getpixel((12, 19))
        cols = Counter(p for p in btn.crop(inner).getdata() if p[3] == 255 and p != bg)
        ink = max(cols, key=lambda p: (cols[p] > 5, -(p[0] + p[1] + p[2]))) if cols else (180, 60, 60, 255)
        btn.paste(bg, inner)
        # vẽ chữ trắng rồi nhuộm màu chữ của nút gốc
        line = Image.new("RGBA", (800, font.line_spacing * 2), (0, 0, 0, 0))
        x = 0
        for ch in text:
            g = comp.get(ch) or comp.get(font.default_char or "*")
            a, b, c = g.kern
            line.alpha_composite(g.img, (max(0, int(x + a + g.x)), int(g.y + font.line_spacing // 2)))
            x += a + b + c + font.spacing
        bb = line.getchannel("A").getbbox()
        if bb:
            line = line.crop(bb)
            scale = min((inner[3] - inner[1] - 4) / line.height, (inner[2] - inner[0] - 8) / line.width, 1.0)
            line = line.resize((max(1, int(line.width * scale)), max(1, int(line.height * scale))), Image.LANCZOS)
            tint = Image.new("RGBA", line.size, ink)
            tint.putalpha(line.getchannel("A"))
            btn.alpha_composite(tint, ((174 - line.width) // 2, (39 - line.height) // 2))
        out.paste(btn, (0, 39 * half))
    return out


def stardew_fonts(game_content: Path, pack_dir: Path, log=lambda m: None) -> bool:
    """Ghi assets/ (font .xnb, BmFont, nút) vào gói Content Patcher. Trả True nếu có font."""
    out = pack_dir / "assets"
    names = STARDEW_FONTS
    if _fresh(out, names) and (out / "GameVietsub.fnt").exists() and (out / "Button.png").exists():
        return True
    fonts = vietnamese_fonts(game_content / "Fonts", out, names, log)
    main = fonts.get("SpriteFont1")
    if not main:
        return False
    xml, img = bmfont(main, "GameVietsub_0")
    (out / "GameVietsub.fnt").write_text(xml, encoding="utf-8")
    img.save(out / "GameVietsub_0.png")
    try:
        language_button(game_content, main).save(out / "Button.png")
    except Exception as e:                       # thiếu ảnh nút: dùng nút trống
        from PIL import Image
        Image.new("RGBA", (174, 78), (220, 150, 80, 255)).save(out / "Button.png")
        log(f"Không dựng được nút ngôn ngữ: {e}")
    return True
