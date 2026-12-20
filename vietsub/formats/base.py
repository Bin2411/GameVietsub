"""Kiểu dữ liệu chung cho các bộ đọc/ghi định dạng."""
from __future__ import annotations

import codecs
import contextlib
import threading
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..lang import has_non_latin


@dataclass
class TextUnit:
    """Một chuỗi cần dịch trong một file."""
    file: Path            # file thật trên đĩa sẽ bị ghi lại
    key: str              # vị trí của chuỗi trong file (handler tự hiểu)
    source: str
    kind: str = "auto"    # "short" | "long" | "auto"
    context: str = ""     # gợi ý cho người dịch (tên nhân vật, loại chuỗi...)
    meta: dict = field(default_factory=dict)


class Handler:
    """Mỗi định dạng cài đặt extract() và write()."""
    name = "base"

    def extract(self, path: Path) -> list[TextUnit]:
        raise NotImplementedError

    def write(self, path: Path, units: list[TextUnit], translations: dict[str, str]) -> bool:
        """translations: source -> bản dịch. Trả về True nếu file đã thay đổi."""
        raise NotImplementedError


# ---------------------------------------------------------------- đọc/ghi văn bản giữ nguyên mã hóa

@dataclass
class TextFile:
    text: str
    encoding: str
    bom: bool
    newline: str


def read_text(path: Path) -> TextFile:
    raw = path.read_bytes()
    bom = False
    if raw.startswith(codecs.BOM_UTF8):
        enc, raw, bom = "utf-8", raw[3:], True
    elif raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        enc, bom = "utf-16", True
    else:
        enc = "utf-8"
    try:
        text = raw.decode(enc)
    except UnicodeDecodeError:
        enc = "cp1252"
        text = raw.decode(enc, errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    return TextFile(text=text.replace("\r\n", "\n"), encoding=enc, bom=bom, newline=newline)


def write_text(path: Path, tf: TextFile, text: str) -> None:
    enc = tf.encoding
    if enc == "cp1252":  # tiếng Việt không vừa cp1252: chuyển sang UTF-8
        enc = "utf-8"
    data = text.replace("\n", tf.newline).encode(enc if enc != "utf-16" else "utf-16")
    if tf.bom and enc == "utf-8":
        data = codecs.BOM_UTF8 + data
    path.write_bytes(data)


# ---------------------------------------------------------------- lọc chuỗi đáng dịch

_IDENT = re.compile(r"^[A-Za-z0-9_.\-/\\:#@$]+$")
_HAS_LETTER = re.compile(r"[^\W\d_]")
_URLISH = re.compile(r"^(https?://|www\.|[\w\-]+\.(png|jpg|ogg|wav|mp3|json|txt|ttf|otf|asset|prefab|rpy|png)$)", re.I)
_VI_MARKS = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


def is_charset(s: str) -> bool:
    """Chuỗi liệt kê ký tự (Naughty Dog: bảng ký tự cho hiệu ứng chữ chạy): dài, không khoảng trắng, ít lặp."""
    t = s.strip()
    return len(t) >= 30 and not re.search(r"\s", t) and len(set(t)) > len(t) * 0.8


def is_translatable(s: str) -> bool:
    t = s.strip()
    if len(t) < 2 or not _HAS_LETTER.search(t):
        return False
    if t in ("true", "false", "null", "none", "nan", "True", "False", "None", "NULL"):
        return False
    if re.fullmatch(r"\(\s*\w+\s*=[^()]*\)", t):  # (Action=UseItem): giá trị cấu hình
        return False
    if _URLISH.match(t):
        return False
    if is_charset(t):     # bảng ký tự của game ("etoanirsl..."): không phải câu chữ
        return False
    if " " not in t and _IDENT.match(t):
        # một từ đơn: chỉ dịch nếu trông như từ ngữ tự nhiên (Viết Hoa hoặc thường, không có _ . / số lẫn)
        if re.search(r"[_./\\:#@$0-9]", t) or re.search(r"[a-z][A-Z]", t):
            return False
    if _VI_MARKS.search(t) and not getattr(_reading, "vi", False):  # đã là tiếng Việt
        return False
    if has_non_latin(t):  # chỉ dịch từ tiếng Anh: bỏ chữ Trung, Nhật, Hàn, Nga, Thái...
        return False
    return True


_reading = threading.local()


@contextlib.contextmanager
def reading_vietnamese():
    """Đọc file tiếng Việt chính thức của game (để đối chiếu theo mã câu): không bỏ qua câu có dấu."""
    _reading.vi = True
    try:
        yield
    finally:
        _reading.vi = False


def classify(s: str, short_max: int = 40) -> str:
    t = s.strip()
    if len(t) <= short_max and "\n" not in t and len(t.split()) <= 6 and not re.search(r"[.!?…]\s*\S", t):
        return "short"
    return "long"
