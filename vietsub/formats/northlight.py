"""Northlight (Remedy: Control...): gói `.rmdp` + chỉ mục `.bin`.

Chỉ mục `.bin` (bản 8/9, little-endian):
    u8 endian (0), u32 version, u32 n_folder, u32 n_file, u64 ?, u32 kích thước bảng tên, 128 byte
    n_folder × 48 byte: u32 băm, i64 thư mục kế, i64 thư mục cha, u32 0xCACACACA, i64 tên, i64 thư mục con đầu, i64 file đầu
    n_file × 60 byte: u32 băm, i64 file kế, i64 thư mục, u32 cờ, i64 tên, i64 vị trí trong .rmdp, i64 kích thước,
                      u32 CRC32 dữ liệu, u64 thời điểm
    bảng tên (chuỗi kết thúc 0)
Chữ: `data/locale/<mã>/string_table.bin` trong gói `*-<mã>.rmdp`: u32 số câu, 8 byte, rồi từng câu
(u32 độ dài khóa, khóa ASCII, u32 số ký tự, UTF-16LE). Phụ đề có mốc thời gian `[0.24-2.33]`.

Ghi: nối file mới vào cuối `.rmdp` (sao lưu kiểu "chỉ nối": khôi phục = cắt về kích thước gốc), sửa vị trí, kích thước
và CRC của mục trong `.bin`. Font: `.binfnt` (SDF, xem binfnt.py) thêm chữ Việt; font TTF/OTF của giao diện HTML
(Coherent GT) thiếu chữ Việt thì thay bằng font cùng gói có đủ chữ Việt (đậm/thường tương ứng), giữ tên họ font cũ.
"""
from __future__ import annotations

import io
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

FOLDER, FILE = 48, 60
HEAD = 153
VI_TEST = "ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"


@dataclass
class Entry:
    path: str
    rec: int          # vị trí bản ghi trong .bin
    off: int
    size: int
    flags: int
    crc: int


def is_index(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            h = f.read(HEAD)
    except OSError:
        return False
    if len(h) < HEAD or h[0] != 0:
        return False
    ver = struct.unpack_from("<I", h, 1)[0]
    return ver in (7, 8, 9) and p.with_suffix(".rmdp").exists()


def read_index(p: Path) -> list[Entry]:
    d = Path(p).read_bytes()
    nfo, nfi = struct.unpack_from("<II", d, 5)
    ns = struct.unpack_from("<I", d, 21)[0]
    names = d[len(d) - ns:]

    def nm(o: int) -> str:
        if o < 0 or o >= len(names):
            return ""
        return names[o:names.index(b"\0", o)].decode("utf-8", "replace")

    folders = []
    for k in range(nfo):
        _, _, par, _, no, _, _ = struct.unpack_from("<IqqIqqq", d, HEAD + FOLDER * k)
        folders.append((nm(no), par))

    cache: dict[int, str] = {}

    def path(i: int) -> str:
        if i in cache:
            return cache[i]
        parts, j = [], i
        while 0 <= j < len(folders) and len(parts) < 64:
            parts.append(folders[j][0])
            j = folders[j][1]
        cache[i] = "/".join(x for x in reversed(parts) if x)
        return cache[i]

    fb = HEAD + FOLDER * nfo
    out = []
    for k in range(nfi):
        pos = fb + FILE * k
        _, _, fo, flags, no, off, size, crc, _ = struct.unpack_from("<IqqIqqqIQ", d, pos)
        out.append(Entry(f"{path(fo)}/{nm(no)}", pos, off, size, flags, crc))
    return out


def read_entry(index: Path, e: Entry) -> bytes:
    if e.flags:
        raise ValueError(f"{e.path}: file nén/mã hóa (cờ {e.flags}) chưa hỗ trợ")
    with open(Path(index).with_suffix(".rmdp"), "rb") as f:
        f.seek(e.off)
        return f.read(e.size)


def find(root: Path, suffix: str) -> list[tuple[Path, Entry]]:
    out = []
    for b in sorted(Path(root).rglob("*.bin")):
        if is_index(b):
            out += [(b, e) for e in read_index(b) if e.path.lower().endswith(suffix)]
    return out


# ------------------------------------------------------------------ bảng chữ
def parse_strings(b: bytes) -> tuple[bytes, list[tuple[str, str]]]:
    head, p, out = b[:12], 12, []
    while p < len(b):
        kl = struct.unpack_from("<I", b, p)[0]
        key = b[p + 4:p + 4 + kl].decode("utf-8", "replace")
        p += 4 + kl
        sl = struct.unpack_from("<I", b, p)[0]
        s = b[p + 4:p + 4 + 2 * sl].decode("utf-16le", "replace")
        p += 4 + 2 * sl
        out.append((key, s))
    return head, out


def build_strings(head: bytes, items: list[tuple[str, str]]) -> bytes:
    out = [head]
    for k, s in items:
        kb = k.encode("utf-8")
        sb = s.encode("utf-16le")
        out.append(struct.pack("<I", len(kb)) + kb + struct.pack("<I", len(sb) // 2) + sb)
    return b"".join(out)


def english_tables(root: Path) -> list[tuple[Path, Entry]]:
    return [(b, e) for b, e in find(root, "string_table.bin") if "/locale/en/" in e.path.lower()]


def has_vietnamese(items) -> bool:
    n = sum(1 for _, s in items[:3000] if any(c in VI_TEST for c in s.lower()))
    return n > 50


# ------------------------------------------------------------------ ghi: nối vào cuối gói
def append_files(index: Path, changes: list[tuple[Entry, bytes]], backup, log=lambda m: None) -> None:
    rmdp = Path(index).with_suffix(".rmdp")
    backup.backup(index)
    backup.backup_tail(rmdp)
    d = bytearray(Path(index).read_bytes())
    with open(rmdp, "r+b") as f:
        f.seek(0, 2)
        for e, data in changes:
            pad = (-f.tell()) % 64
            f.write(b"\0" * pad)
            pos = f.tell()
            f.write(data)
            struct.pack_into("<qqI", d, e.rec + 32, pos, len(data), zlib.crc32(data))
            e.off, e.size, e.crc = pos, len(data), zlib.crc32(data)
    Path(index).write_bytes(bytes(d))
    backup.record_written(index)
    backup.record_written(rmdp)


# ------------------------------------------------------------------ font
def _vi_coverage(data: bytes) -> bool:
    from fontTools.ttLib import TTFont
    try:
        cm = TTFont(io.BytesIO(data), lazy=True).getBestCmap()
    except Exception:
        return False
    return all(ord(c) in cm for c in VI_TEST + VI_TEST.upper())


def _is_bold(name: str) -> bool:
    n = name.lower()
    return any(k in n for k in ("bold", "_bd", "bol.", "black", "heavy"))


def renamed_font(donor: bytes, like: bytes) -> bytes:
    """Font nguồn (đủ chữ Việt) mang tên họ/kiểu của font cũ để giao diện vẫn tìm thấy."""
    from fontTools.ttLib import TTFont
    src, old = TTFont(io.BytesIO(donor)), TTFont(io.BytesIO(like))
    names = {(r.nameID, r.platformID, r.platEncID, r.langID): r.toUnicode() for r in old["name"].names
             if r.nameID in (1, 2, 3, 4, 6, 16, 17)}
    for r in list(src["name"].names):
        if r.nameID in (1, 2, 3, 4, 6, 16, 17):
            src["name"].removeNames(nameID=r.nameID)
    for (nid, pid, eid, lid), v in names.items():
        src["name"].setName(v, nid, pid, eid, lid)
    out = io.BytesIO()
    src.save(out)
    return out.getvalue()


class NorthlightHandler(Handler):
    """Đích là file chỉ mục `.bin` của gói tiếng Anh; chữ nằm trong string_table.bin của gói."""
    name = "northlight"

    def __init__(self, root: Path):
        self.root = Path(root)
        self.pending: dict[Path, list[tuple[Entry, bytes]]] = {}

    def _table(self, path: Path):
        for e in read_index(path):
            if e.path.lower().endswith("string_table.bin") and "/locale/en/" in e.path.lower():
                return e, *parse_strings(read_entry(path, e))
        return None

    def extract(self, path: Path) -> list[TextUnit]:
        t = self._table(path)
        if not t:
            return []
        _, _, items = t
        return [TextUnit(Path(path), k, s, context=k) for k, s in items
                if s.strip() and s != k and is_translatable(s)]

    def write(self, path: Path, units, translations) -> bool:
        t = self._table(path)
        if not t:
            return False
        e, head, items = t
        new = [(k, translations.get(s, s) if s != k else s) for k, s in items]
        if new == items:
            return False
        self.pending.setdefault(Path(path), []).append((e, build_strings(head, new)))
        return True

    def finalize(self, backup, log=lambda m: None) -> int:
        n = 0
        for index, changes in self.pending.items():
            append_files(index, changes, backup, log)
            n += len(changes)
        self.pending.clear()
        n += self.patch_fonts(backup, log)
        return n

    # ---------------------------------------------------------------- font
    def patch_fonts(self, backup, log=lambda m: None) -> int:
        from . import binfnt
        ttfs = find(self.root, ".ttf") + find(self.root, ".otf")
        donors = {}
        for b, e in ttfs:
            try:
                data = read_entry(b, e)
            except (OSError, ValueError):
                continue
            if _vi_coverage(data) and _latin(data) and "imgui" not in e.path.lower():
                donors.setdefault(_is_bold(e.path), data)
        if not donors:
            from ..vi_fonts import font_bytes
            donors = {False: font_bytes(False)}
        pick = lambda bold: donors.get(bold) or next(iter(donors.values()))
        changes: dict[Path, list[tuple[Entry, bytes]]] = {}
        for b, e in ttfs:                                  # font giao diện HTML thiếu chữ Việt: thay font
            try:
                data = read_entry(b, e)
            except (OSError, ValueError):
                continue
            if _vi_coverage(data) or "imgui" in e.path.lower() or not _latin(data):
                continue
            changes.setdefault(b, []).append((e, renamed_font(pick(_is_bold(e.path)), data)))
            log(f"Font {e.path.rsplit('/', 1)[-1]}: thay bằng font có đủ chữ Việt (giữ tên cũ)")
        for b, e in find(self.root, ".binfnt"):
            if "/locale/en/" not in e.path.lower():
                continue
            try:
                f = binfnt.read(read_entry(b, e))
            except (OSError, ValueError, struct.error):
                continue
            if binfnt.has_vietnamese(f):
                continue
            added = binfnt.add_vietnamese(f, pick(_is_bold(e.path)))
            if added:
                changes.setdefault(b, []).append((e, binfnt.write(f)))
                log(f"Font {e.path.rsplit('/', 1)[-1]}: thêm {len(added)} chữ tiếng Việt")
        for b, ch in changes.items():
            append_files(b, ch, backup, log)
        return sum(len(c) for c in changes.values())


def _latin(data: bytes) -> bool:
    """Font chữ Latin (không phải font Trung/Nhật/Hàn)."""
    from fontTools.ttLib import TTFont
    try:
        cm = TTFont(io.BytesIO(data), lazy=True).getBestCmap()
    except Exception:
        return False
    cjk = sum(1 for c in cm if 0x3040 <= c <= 0x9FFF or 0xAC00 <= c <= 0xD7AF)
    return all(ord(c) in cm for c in "aeoAEO") and cjk < 500
