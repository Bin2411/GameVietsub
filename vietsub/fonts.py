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
    names = ["arial.ttf", "segoeui.ttf", "tahoma.ttf", "times.ttf", "verdana.ttf", "calibri.ttf",
             "bahnschrift.ttf", "georgia.ttf", "trebuc.ttf", "cambria.ttc", "consola.ttf", "comic.ttf"]
    return [win / n for n in names if (win / n).exists()]


def font_family_name(data: bytes) -> str:
    """Tên hiển thị của font (bảng name), dùng cho danh sách chọn font."""
    try:
        from fontTools.ttLib import TTFont, TTCollection
        font = TTCollection(io.BytesIO(data)).fonts[0] if data[:4] == b"ttcf" else TTFont(io.BytesIO(data), lazy=True)
        name = font["name"]
        return str(name.getBestFullName() or name.getBestFamilyName() or "")
    except Exception:
        return ""


class GameFont:
    """Một font của game: file font rời, hoặc font nằm trong file .assets của Unity."""

    def __init__(self, name: str, kind: str, path: Path, data: bytes):
        self.name, self.kind, self.path, self.data = name, kind, Path(path), data
        self.missing = missing_glyphs(data)

    @property
    def ok(self) -> bool:
        return self.missing is not None and not self.missing

    @property
    def label(self) -> str:
        where = "file rời" if self.kind == "file" else f"trong {self.path.name}"
        return f"{self.name} ({where})"


def collect_game_fonts(font_files: list[Path], data_dir: Path | None = None, limit: int = 12) -> list[GameFont]:
    out: list[GameFont] = []
    for f in font_files[:limit]:
        try:
            out.append(GameFont(f.stem, "file", f, f.read_bytes()))
        except OSError:
            continue
    if data_dir is not None and len(out) < limit:
        try:
            from .formats.unity import embedded_fonts
            for path, name, data in embedded_fonts(data_dir, limit - len(out)):
                out.append(GameFont(name, "unity", path, data))
        except Exception:
            pass
    return out
