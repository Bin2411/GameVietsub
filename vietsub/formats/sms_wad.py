"""Gói .wad của engine Santa Monica Studio (God of War 2018 PC; cùng họ: God of War Ragnarök).

Cấu trúc file .wad: chuỗi mục liên tiếp, mỗi mục = phần đầu 0x60 byte + dữ liệu, căn 16 byte.
    +0x00 u16 tag, u16 cờ, u32 kích thước dữ liệu
    +0x08 16 byte (mã loại), +0x18 tên (56 byte, kết thúc \\0), +0x50 16 byte đệm
Mục tag 25 ("autopad") đệm để mục sau bắt đầu ở mốc 0x10000 (texture font); khi dựng lại phải tính lại.

Chữ của mỗi ngôn ngữ nằm trong exec/wad/<nền tảng>/r_lang_<mã>.wad, mục "MSGS_TXT" (văn bản UTF-8):
    dòng đầu: 4 số (số câu, mã phụ đề lớn nhất - 99999, 207, số chưa rõ) – giữ nguyên vì không đổi mã câu
    rồi lặp:  *<mã câu>*\\n<nội dung, có thể nhiều dòng>\\n ;  kết thúc bằng \\0
Phụ đề có dòng điều khiển đầu "[[S:NHÂN VẬT:tên file thoại:mốc thời gian]]" – không dịch, giữ nguyên.
Mã câu giao diện (< 100000) giống nhau giữa các ngôn ngữ; mã phụ đề (>= 100000) thì KHÁC nhau giữa các slot ngôn ngữ,
nên khi đối chiếu hai ngôn ngữ phụ đề được khớp theo tên file thoại + thứ tự dòng (line_keys).
Thẻ trong câu: [EconomyXP], [Icons:VITALITY] (placeholders.py đã bảo vệ dạng [..]).

Font: mục SMF_* (mô tả font "SMF3") + texture (tag 29) – font tiếng Anh gốc thiếu chữ Việt; khi ghi bản dịch,
smf_font.font_replacements ghép thêm chữ có dấu vào chính các font đó (xem smf_font.py).
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

HDR = 0x60
AUTOPAD = 25
PAD_ALIGN = 0x10000
_VI = re.compile("[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
_ID = re.compile(r"^\*(\d+)\*\n", re.M)
_CTRL = re.compile(r"^(\[\[[^\]\n]*\]\]\n)")


@dataclass
class Entry:
    off: int
    tag: int
    flags: int
    size: int
    name: str


def entries(b: bytes) -> list[Entry]:
    out, p = [], 0
    while p + HDR <= len(b):
        tag, flags, size = struct.unpack_from("<HHI", b, p)
        if p + HDR + size > len(b):
            raise ValueError(f"mục ở 0x{p:x} vượt cuối file")
        name = b[p + 0x18:p + 0x50].split(b"\0")[0].decode("latin1")
        out.append(Entry(p, tag, flags, size, name))
        p = (p + HDR + size + 15) & ~15
    return out


def rebuild(b: bytes, replace: dict) -> bytes:
    """Dựng lại .wad, thay dữ liệu các mục theo tên hoặc (tên, tag) (texture và header của nó trùng tên);
    tính lại kích thước và các mục autopad."""
    out = bytearray()
    for e in entries(b):
        head = bytearray(b[e.off:e.off + HDR])
        data = replace.get((e.name, e.tag), replace.get(e.name, b[e.off + HDR:e.off + HDR + e.size]))
        if e.tag == AUTOPAD:
            data = bytes((-(len(out) + HDR)) % PAD_ALIGN)
        struct.pack_into("<I", head, 4, len(data))
        out += head + data
        out += bytes(-len(out) % 16)
    return bytes(out)


def entry_data(b: bytes, name: str) -> bytes | None:
    for e in entries(b):
        if e.name == name:
            return b[e.off + HDR:e.off + HDR + e.size]
    return None


# ------------------------------------------------------------------ MSGS_TXT
def parse_msgs(data: bytes) -> tuple[str, list[tuple[str, str]]]:
    """-> (dòng đầu, [(mã câu, nội dung kèm \\n cuối)])."""
    text = data.rstrip(b"\0").decode("utf-8")
    head, rest = text.split("\n", 1)
    parts = _ID.split(rest)
    if parts[0]:
        raise ValueError("MSGS_TXT không bắt đầu bằng *mã*")
    return head, list(zip(parts[1::2], parts[2::2]))


def dump_msgs(head: str, items: list[tuple[str, str]]) -> bytes:
    return (head + "\n" + "".join(f"*{k}*\n{v}" for k, v in items)).encode("utf-8") + b"\0"


def split_value(v: str) -> tuple[str, str, str]:
    """(dòng điều khiển, lời, phần xuống dòng cuối)."""
    m = _CTRL.match(v)
    ctrl = m.group(1) if m else ""
    body = v[len(ctrl):]
    core = body.rstrip("\n")
    return ctrl, core, body[len(core):]


def is_lang_wad(path: Path) -> bool:
    return path.suffix.lower() == ".wad" and path.stem.lower().startswith("r_lang_")


def lang_wads(root: Path) -> list[Path]:
    base = root / "exec" / "wad"
    return sorted(p for p in base.glob("*/r_lang_*.wad")) if base.is_dir() else []


SUB_START = 100000
# Hàm viết hoa của engine (tiêu đề, nút bấm tự viết hoa) chỉ xử lý các dải này (thử trong God of War: Latin-1,
# Latin mở rộng A, Kirin có; Latin mở rộng B, Latin mở rộng thêm, Hy Lạp không) -> chữ Việt ngoài dải được thay
# bằng cặp mã thay thế trong dải (smf_font.plan_aliases) để viết hoa đúng.
CASE_RANGES = ((0xC0, 0xFF), (0x100, 0x17F), (0x400, 0x45F))
_VO = re.compile(r"\[\[S:([^:\]]*):([^:\]]*):")


def line_keys(items: list[tuple[str, str]]) -> list[tuple]:
    """Khóa ổn định giữa các ngôn ngữ: ("ui", mã) cho giao diện; ("vo", file thoại, thứ tự dòng) cho phụ đề."""
    out, cur, idx = [], None, 0
    for k, v in items:
        if int(k) < SUB_START:
            out.append(("ui", k))
            continue
        m = _VO.match(v)
        if m and m.group(2):
            cur, idx = m.group(2), 0
        else:
            idx += 1
        out.append(("vo", cur, idx))
    return out


def read_texts(path: Path) -> dict[tuple, str] | None:
    """{khóa ổn định (line_keys): lời}"""
    try:
        data = entry_data(path.read_bytes(), "MSGS_TXT")
        if data is None:
            return None
        items = parse_msgs(data)[1]
        dec = _decoder(path.read_bytes())
        return {key: split_value(v)[1].translate(dec) for key, (_, v) in zip(line_keys(items), items)}
    except (OSError, ValueError, UnicodeDecodeError, struct.error):
        return None


def vietnamese_wad(root: Path) -> tuple[Path, dict[str, str]] | None:
    """Gói ngôn ngữ đã được Việt hóa (bản Việt hóa cộng đồng thường thay một slot như en-gb)."""
    for p in lang_wads(root):
        texts = read_texts(p)
        if texts and sum(1 for v in list(texts.values())[:4000] if _VI.search(v)) > 200:
            return p, texts
    return None


def _smfs(b: bytes) -> list:
    from .smf_font import parse_smf
    out = []
    for e in entries(b):
        d = b[e.off + HDR:e.off + HDR + e.size]
        if d.startswith(b"SMF3"):
            try:
                out.append(parse_smf(d))
            except (ValueError, struct.error):
                pass
    return out


def _decoder(b: bytes) -> dict:
    """Bảng đọc ngược mã thay thế (đã ghi lần trước) về chữ Việt thật; rỗng nếu file chưa có."""
    from .smf_font import alias_candidates, case_pairs, existing_aliases
    pairs, cands = case_pairs(CASE_RANGES), alias_candidates(CASE_RANGES)
    for smf in _smfs(b):
        al = existing_aliases(smf, pairs, cands)
        if len(al) == 2 * len(pairs):
            return str.maketrans({c: v for v, c in al.items()})
    return {}


class SmsWadHandler(Handler):
    """Đích: r_lang_<mã>.wad (mặc định en). Sửa tại chỗ (pipeline sao lưu trước).
    Nếu máy có slot ngôn ngữ đã Việt hóa: lấy câu đã dịch theo mã câu làm bản chính thức (chỉ dịch phần thiếu)."""
    name = "sms-wad"

    def __init__(self, official: dict[tuple, str] | None = None, official_name: str = "", fonts: bool = True):
        self.official = official or {}
        self.fonts = fonts
        self.font_log: list[str] = []
        self.notes: list[str] = []
        if self.official:
            self.notes.append(f"Có bản tiếng Việt trong {official_name}: dùng lại câu đã dịch theo mã câu, "
                              "app chỉ dịch phần còn thiếu.")

    def extract(self, path: Path) -> list[TextUnit]:
        b = path.read_bytes()
        data = entry_data(b, "MSGS_TXT")
        if data is None:
            return []
        units = []
        dec = _decoder(b)
        items = parse_msgs(data)[1]
        for key, (k, v) in zip(line_keys(items), items):
            ctrl, core, _ = split_value(v)
            core = core.translate(dec)
            if not is_translatable(core):
                continue
            speaker = ctrl[4:].split(":", 1)[0] if ctrl.startswith("[[S:") else ""
            u = TextUnit(file=path, key=k, source=core, kind="long" if ctrl else "auto",
                         context=f"lời thoại của {speaker}" if speaker else "")
            off = self.official.get(key)
            if off and off.strip() and off.strip() != core.strip() and _VI.search(off):
                u.meta["official_vi"] = off
            units.append(u)
        return units

    def write(self, path: Path, units, translations) -> bool:
        b = path.read_bytes()
        data = entry_data(b, "MSGS_TXT")
        if data is None:
            return False
        head, items = parse_msgs(data)
        aliases = self._aliases(b, data, translations) if self.fonts else {}
        table = str.maketrans(aliases)
        dec = _decoder(b)
        changed = False
        out = []
        for k, v in items:
            ctrl, core, tail = split_value(v)
            t = translations.get(core.translate(dec))
            if t and t != core:
                v = ctrl + t.replace("\r", "").translate(table) + tail
                v = re.sub(r"^\*(\d+)\*$", r"* \1*", v, flags=re.M)     # không để dòng giống mã câu
                changed = True
            out.append((k, v))
        if not changed:
            return False
        replace = {"MSGS_TXT": dump_msgs(head, out)}
        if self.fonts:
            from .smf_font import font_replacements
            try:
                fonts, self.font_log = font_replacements(b, entries(b), aliases)
                replace.update(fonts)
            except Exception as e:                    # lỗi font không được chặn việc ghi chữ
                self.font_log = [f"không thêm được chữ Việt vào font: {e}"]
        path.write_bytes(rebuild(b, replace))
        return True

    @staticmethod
    def _aliases(b: bytes, data: bytes, translations) -> dict[str, str]:
        from .smf_font import plan_aliases
        smfs = _smfs(b)
        if not smfs:
            return {}
        used = set(data.decode("utf-8", "replace"))
        for t in translations.values():
            used.update(t)
        return plan_aliases(smfs, used, CASE_RANGES)

    def finalize(self, backup, log=lambda m: None) -> int:
        for line in self.font_log:
            log(line)
        return len(self.font_log)
