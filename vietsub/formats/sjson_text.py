"""Supergiant Games (Hades, Hades II, Pyre, Transistor): chữ trong Content/Game/Text/<mã>/*.<mã>.sjson.

SJSON: `khóa = giá trị`, không dấu phẩy, chú thích /* */ và //, chuỗi "..." (thoát \\ \" \\n) hoặc \"\"\"...\"\"\"
(nhiều dòng). Mỗi câu là một mục trong mảng `Texts`: { Id = "..." DisplayName = "..." Description = "..." }.
Câu thoại có thêm Speaker (tên nhân vật nói) và Event; InheritFrom trỏ tới mục mẫu. Ngôn ngữ chọn theo
Text/Languages.sjson, font theo Game/Fonts.sjson (mục `default` dùng cho ngôn ngữ không khai báo riêng).

Đọc: mọi trường chuỗi của một mục có Id, trừ trường kỹ thuật (Id, InheritFrom, Speaker, Event...). Ghi: sửa tại
chỗ các file tiếng Anh (có sao lưu), chỉ thay phần chữ của chuỗi nên định dạng, chú thích, thụt lề giữ nguyên.
Sau đó thêm chữ có dấu vào các font `default` khai báo trong Fonts.sjson (SpriteFont kiểu Supergiant, xem
spritefont.py), sửa tại chỗ có sao lưu.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .base import Handler, TextUnit, classify, is_translatable, read_text, write_text

_LATIN_ACCENT = re.compile(r"[àáãèéìíòóõùúýÀÁÃÈÉÌÍÒÓÕÙÚÝ]")
META_FIELDS = {"Id", "InheritFrom", "Speaker", "Event", "lang", "Texts", "Font", "Sound", "Icon", "Animation"}
_IDENT = re.compile(r"[A-Za-z_$][\w$.\-]*")


@dataclass
class Field:
    obj: int              # vị trí dấu { của mục chứa trường
    key: str
    value: str            # chữ đã bỏ thoát (chuỗi ba nháy: đã bỏ khoảng trắng đầu/cuối)
    start: int            # [start, end) là phần chữ thay được trong file
    end: int
    triple: bool


def _unescape(s: str) -> str:
    return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def parse_fields(text: str) -> list[Field]:
    """Mọi cặp `khóa = "chuỗi"` kèm mục {…} chứa nó. Bỏ qua chú thích; không cần hiểu hết cú pháp SJSON."""
    out: list[Field] = []
    stack: list[int] = []
    i, n = 0, len(text)
    last_key: str | None = None       # khóa vừa gặp dấu = (chờ giá trị)
    pending: str | None = None        # định danh vừa đọc (có thể là khóa)
    while i < n:
        c = text[i]
        if c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == '"':
            if text.startswith('"""', i):
                j = text.find('"""', i + 3)
                if j < 0:
                    break
                raw = text[i + 3:j]
                core = raw.strip()
                s = i + 3 + (len(raw) - len(raw.lstrip()))
                field = Field(stack[-1] if stack else -1, last_key or "", core, s, s + len(core), True)
                i = j + 3
            else:
                j = i + 1
                while j < n and text[j] != '"':
                    j += 2 if text[j] == "\\" else 1
                field = Field(stack[-1] if stack else -1, last_key or "", _unescape(text[i + 1:j]), i + 1, j, False)
                i = j + 1
            if last_key:
                out.append(field)
            last_key = pending = None
            continue
        if c == "{" or c == "[":
            stack.append(i)
            last_key = pending = None
        elif c == "}" or c == "]":
            if stack:
                stack.pop()
            last_key = pending = None
        elif c == "=" or c == ":":
            last_key, pending = pending, None
        elif not c.isspace():
            m = _IDENT.match(text, i)
            if m:
                pending, last_key = m.group(0), None
                i = m.end()
                continue
            last_key = pending = None
        i += 1
    return out


def text_entries(text: str) -> list[tuple[str, str, Field, str]]:
    """-> [(Id, khóa, trường, người nói)] cho các trường chữ của mục có Id."""
    by_obj: dict[int, list[Field]] = {}
    for f in parse_fields(text):
        by_obj.setdefault(f.obj, []).append(f)
    out = []
    for fields in by_obj.values():
        ids = [f.value for f in fields if f.key == "Id"]
        if not ids:
            continue
        speaker = next((f.value for f in fields if f.key == "Speaker"), "")
        for f in fields:
            if f.key in META_FIELDS or f.key.endswith(("MaxLength", "Format", "Id")):
                continue
            out.append((ids[0], f.key, f, speaker))
    return out


# ---------------------------------------------------------------- vị trí file

def text_root(root: Path) -> Path | None:
    for d in (root / "Content" / "Game" / "Text", root / "Content" / "Text"):
        if (d / "en").is_dir() and any((d / "en").glob("*.en.sjson")):
            return d
    return None


def english_files(root: Path) -> list[Path]:
    d = text_root(root)
    if d is None:
        return []
    return sorted(p for p in (d / "en").glob("*.en.sjson") if not p.name.startswith(("$", "PatchNotes")))


def has_vietnamese(files: list[Path], sample: int = 20) -> bool:
    """File tiếng Anh đã bị bản Việt hóa khác sửa tại chỗ (nhiều câu có dấu)?"""
    from .base import _VI_MARKS
    hits = total = 0
    for p in files[:sample]:
        for _id, _k, f, _s in text_entries(read_text(p).text):
            total += 1
            hits += bool(_VI_MARKS.search(f.value))
    return total > 0 and hits * 5 > total


def default_fonts(root: Path) -> list[Path]:
    """Font dùng cho ngôn ngữ không khai báo riêng (tiếng Anh, và tiếng Việt ghi đè lên tiếng Anh)."""
    bins = [d for d in (root / "Content" / "Fonts" / "bin", root / "Content" / "Fonts") if d.is_dir()]
    cfg = next((c for c in (root / "Content" / "Game" / "Fonts.sjson",) if c.exists()), None)
    if not bins:
        return []
    out: list[Path] = []
    if cfg:
        for f in parse_fields(read_text(cfg).text):
            if f.key == "default" and f.value.lower().endswith(".xnb"):
                p = bins[0] / f.value
                if p.exists() and p not in out:
                    out.append(p)
    if not out:
        out = sorted((bins[0] / "en").glob("*.xnb"))
    return out


def patch_fonts(root: Path, backup, log=lambda m: None) -> int:
    from .spritefont import dump_font, read_font
    from .vifont import add_vietnamese
    n = 0
    for f in default_fonts(root):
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


class SjsonTextHandler(Handler):
    """Một file .en.sjson; khóa = Id|trường. Một đối tượng chung cho mọi file: thêm dấu vào font một lần."""
    name = "sjson-text"

    def __init__(self, root: Path | None = None, modded: bool = False):
        self.root = root
        self.modded = modded        # file en đã bị bản Việt hóa khác sửa: câu chỉ có dấu kiểu Latin-1 ("Thoát") cũng
                                    # là tiếng Việt, không dịch lại

    def finalize(self, backup, log=lambda m: None) -> int:
        return patch_fonts(self.root, backup, log) if self.root else 0

    def extract(self, path: Path) -> list[TextUnit]:
        units = []
        for tid, key, f, speaker in text_entries(read_text(path).text):
            if not is_translatable(f.value) or (self.modded and _LATIN_ACCENT.search(f.value)):
                continue
            ctx = f"Nhân vật nói: {speaker}" if speaker else ""
            units.append(TextUnit(file=path, key=f"{tid}|{key}", source=f.value, kind=classify(f.value), context=ctx))
        return units

    def write(self, path: Path, units, translations) -> bool:
        tf = read_text(path)
        text = tf.text
        edits = []
        for tid, key, f, _s in text_entries(text):
            t = translations.get(f.value)
            if not t or t == f.value:
                continue
            if f.triple:
                new = t.replace('"""', '"\u201d"')
            else:
                new = _escape(t)
            edits.append((f.start, f.end, new))
        if not edits:
            return False
        for s, e, new in sorted(edits, reverse=True):
            text = text[:s] + new + text[e:]
        write_text(path, tf, text)
        return True
