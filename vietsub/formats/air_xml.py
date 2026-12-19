"""Bảng dịch XML nhiều ngôn ngữ của game Adobe AIR / Flash (họ game Rusty Lake: Paradise, Hotel, Cube Escape...).

File `*translations*.xml` cạnh file .swf:
    <language><TRANSLATION name="khóa"><ENGLISH>câu</ENGLISH><RUSSIAN>...</RUSSIAN>...</TRANSLATION>...</language>
Thẻ tiếng Anh tùy game: ENGLISH / English / General / Master; file có thể nằm trong thư mục con (swfs/). "\\n" trong câu là xuống dòng (game tự đổi).
Bản dịch ghi đè vào thẻ tiếng Anh (trong game chọn English), giữ nguyên mọi ký tự khác của file.
Chữ hiện bằng font nhúng trong .swf: font thiếu chữ có dấu thì swf_font.py thêm vào (finalize).
"""
from __future__ import annotations

import re
from html import unescape
from pathlib import Path

from ..placeholders import strip_vietnamese_diacritics
from .base import Handler, TextUnit, is_translatable, read_text, write_text

ENGLISH_TAGS = ("ENGLISH", "English", "english", "General", "GENERAL", "Master", "EN", "en")
VI_TAGS = ("VIETNAMESE", "Vietnamese", "vietnamese", "VI", "vi")
# Cột ngôn ngữ chữ Latin ghi thêm bản dịch: game Rusty Lake dùng chữ tiếng Anh viết sẵn trong .swf khi chọn English
# và chỉ đọc bảng XML cho ngôn ngữ khác, nên người chơi chọn ngôn ngữ này để thấy tiếng Việt. Ưu tiên ngôn ngữ ít người
# Việt dùng, chữ Latin (font Latin của game có sẵn).
SLOT_TAGS = ("DANISH", "Danish", "NEDERLANDS", "Nederlands", "DUTCH", "Dutch", "POLISH", "Polish", "TURKISH", "Turkish")
SLOT_NAMES = {"danish": "Dansk", "nederlands": "Nederlands", "dutch": "Nederlands", "polish": "Polski",
              "turkish": "Türkçe"}
_BLOCK = re.compile(r"<TRANSLATION\b([^>]*)>(.*?)</TRANSLATION>", re.S | re.I)
_NAME = re.compile(r'name\s*=\s*"([^"]*)"')


def _child(tags, body: str):
    for t in tags:
        m = re.search(rf"<{t}>(.*?)</{t}>", body, re.S)
        if m:
            return t, m
    return None, None


def is_translation_xml(text: str) -> bool:
    head = text[:4000]
    return "<language" in head.lower() and _BLOCK.search(text) is not None and _child(ENGLISH_TAGS, text)[0] is not None


def has_vietnamese(text: str) -> bool:
    """File đã có cột tiếng Việt có nội dung (bản Việt hóa chính thức)."""
    n = 0
    for m in _BLOCK.finditer(text):
        _, v = _child(VI_TAGS, m.group(2))
        if v and v.group(1).strip():
            n += 1
            if n >= 5:
                return True
    return False


def slot_tag(text: str) -> str | None:
    """Cột ngôn ngữ dùng để hiện bản dịch (xem SLOT_TAGS), None nếu bảng không có."""
    for t in SLOT_TAGS:
        if f"<{t}>" in text:
            return t
    return None


def translation_files(root: Path) -> list[Path]:
    out = []
    for p in sorted([*Path(root).glob("*.xml"), *Path(root).glob("*/*.xml")]):
        try:
            if "translat" in p.name.lower() and is_translation_xml(read_text(p).text):
                out.append(p)
        except OSError:
            continue
    return out


def _decode(s: str) -> str:
    return unescape(s).replace("\\n", "\n")


def _encode(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "")
            .replace("\n", "\\n"))


class AirXmlHandler(Handler):
    name = "air-xml"

    def __init__(self, swf_root: Path | None = None, plain: bool = False):
        self.swf_root = swf_root            # thư mục có file .swf: thêm chữ có dấu vào font nhúng sau khi ghi
        self.plain = plain                  # .swf bị khóa (không thêm được chữ vào font): ghi tiếng Việt không dấu
        self.written: list[Path] = []

    def extract(self, path: Path) -> list[TextUnit]:
        text = read_text(Path(path)).text
        units = []
        for i, m in enumerate(_BLOCK.finditer(text)):
            tag, en = _child(ENGLISH_TAGS, m.group(2))
            if not en:
                continue
            src = _decode(en.group(1))
            if src.strip() and is_translatable(src):
                nm = _NAME.search(m.group(1))
                units.append(TextUnit(Path(path), f"{i}", src, context=nm.group(1) if nm else ""))
        return units

    def write(self, path: Path, units, translations) -> bool:
        tf = read_text(Path(path))
        changed = False
        slot = slot_tag(tf.text)

        def block(m):
            nonlocal changed
            tag, en = _child(ENGLISH_TAGS, m.group(2))
            if not en:
                return m.group(0)
            vi = translations.get(_decode(en.group(1)))
            if not vi:
                return m.group(0)
            if self.plain:
                vi = strip_vietnamese_diacritics(vi)
            body = m.group(2)
            new_body = body[:en.start(1)] + _encode(vi) + body[en.end(1):]
            if slot:                                     # thêm vào cột ngôn ngữ thay thế
                sm = re.search(rf"<{slot}>(.*?)</{slot}>", new_body, re.S)
                if sm:
                    new_body = new_body[:sm.start(1)] + _encode(vi) + new_body[sm.end(1):]
            changed = changed or new_body != body
            return m.group(0)[:m.start(2) - m.start(0)] + new_body + m.group(0)[m.end(2) - m.start(0):]

        new = _BLOCK.sub(block, tf.text)
        if changed:
            write_text(Path(path), tf, new)
            self.written.append(Path(path))
        return changed

    def finalize(self, backup, log=lambda m: None) -> int:
        if not self.swf_root:
            return 0
        from .swf_font import patch_swfs
        n = 0 if self.plain else patch_swfs(self.swf_root, backup, log)
        self._resign(backup, log)
        return n

    def _resign(self, backup, log) -> None:
        """Gói AIR có chữ ký (META-INF/signatures.xml): sửa file thì runtime báo "invalid license" và thoát, nên ký
        lại bằng khóa của app."""
        from . import air_sign
        from ..paths import data_dir
        roots = {p for f in self.written + [Path(self.swf_root) / "x"] for p in Path(f).parents
                 if air_sign.is_signed(p)}
        for root in roots:
            sig = root / air_sign.SIG
            backup.backup(sig)
            n = air_sign.resign(root, data_dir() / "air_signing_key.json")
            backup.record_written(sig)
            log(f"Đã ký lại gói Adobe AIR ({n} file thay đổi) để game chấp nhận file đã sửa.")
