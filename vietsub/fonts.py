"""Kiểm tra font có đủ chữ tiếng Việt và thay font khi engine cho phép (font là file rời)."""
from __future__ import annotations

import io
import shutil
from pathlib import Path

VI_CHARS = (
    "ăâđêôơưĂÂĐÊÔƠƯ"
    "àáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ"
    "ÀÁẢÃẠẰẮẲẴẶẦẤẨẪẬÈÉẺẼẸỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌỒỐỔỖỘỜỚỞỠỢÙÚỦŨỤỪỨỬỮỰỲÝỶỸỴ"
)
FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2", ".ttc"}


def missing_glyphs(data: bytes) -> list[str] | None:
    """Danh sách ký tự tiếng Việt font thiếu; None nếu không đọc được font."""
    try:
        from fontTools.ttLib import TTFont, TTCollection
    except ImportError:
        return None
    try:
        if data[:4] == b"ttcf":
            font = TTCollection(io.BytesIO(data)).fonts[0]
        else:
            font = TTFont(io.BytesIO(data), lazy=True)
        cmap = font.getBestCmap() or {}
    except Exception:
        return None
    return [c for c in VI_CHARS if ord(c) not in cmap]


def check_font_file(path: Path) -> dict:
    miss = missing_glyphs(path.read_bytes())
    return {"path": path, "missing": miss, "ok": miss is not None and len(miss) == 0}


def find_font_files(root: Path, limit: int = 200) -> list[Path]:
    out = []
    for p in root.rglob("*"):
        if p.suffix.lower() in FONT_EXTS and p.is_file():
            out.append(p)
            if len(out) >= limit:
                break
    return out


def convert_font(src: Path, dst_ext: str) -> bytes:
    """Đổi font sang đúng định dạng file đích (ttf/otf/woff/woff2)."""
    data = src.read_bytes()
    want = {".woff": "woff", ".woff2": "woff2"}.get(dst_ext.lower())
    have = {"wOFF": "woff", "wOF2": "woff2"}.get(data[:4].decode("latin-1"), None)
    if want == have:
        return data
    from fontTools.ttLib import TTFont

    font = TTFont(io.BytesIO(data))
    font.flavor = want
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def replace_font(target: Path, new_font: Path) -> None:
    """Ghi đè font của game bằng font mới (giữ tên file để game vẫn tìm thấy). Cần sao lưu trước."""
    target.write_bytes(convert_font(new_font, target.suffix))


def system_vietnamese_fonts() -> list[Path]:
    """Một số font có sẵn trên Windows hỗ trợ tiếng Việt."""
    import os

    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    names = ["arial.ttf", "segoeui.ttf", "tahoma.ttf", "times.ttf", "verdana.ttf", "calibri.ttf"]
    return [win / n for n in names if (win / n).exists()]
