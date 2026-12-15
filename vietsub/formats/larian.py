"""Larian (Baldur's Gate 3, Divinity: Original Sin 2): gói .pak (LSPK) và file chữ .loca.

Chữ tiếng Anh nằm ở Data/Localization/English.pak -> Localization/English/english.loca.
Khi ghi, app dựng lại English.pak (các file khác giữ nguyên byte), nên game đọc như bản gốc.
Hỗ trợ LSPK phiên bản 15-18 (DOS2 DE, BG3); nén LZ4 / zlib / zstd / không nén.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

try:
    import lz4.block as _lz4  # type: ignore
except ImportError:
    _lz4 = None
try:
    import zstandard as _zstd  # type: ignore
except ImportError:
    _zstd = None

_MAGIC = b"LSPK"


def available() -> bool:
    return _lz4 is not None


# ------------------------------------------------------------------ LSPK

@dataclass
class PakEntry:
    name: str
    offset: int
    part: int
    flags: int
    size_on_disk: int
    size: int        # 0 nếu không nén

    @property
    def method(self) -> int:
        return self.flags & 0x0F


@dataclass
class Pak:
    version: int
    flags: int
    priority: int
    md5: bytes
    parts: int
    entries: list[PakEntry]


def _decompress(method: int, data: bytes, size: int) -> bytes:
    if method == 0:
        return data
    if method == 1:
        return zlib.decompress(data)
    if method == 2:
        return _lz4.decompress(data, uncompressed_size=size)
    if method == 3 and _zstd:
        return _zstd.ZstdDecompressor().decompress(data, max_output_size=size)
    raise ValueError(f"kiểu nén LSPK {method} chưa hỗ trợ")


def read_pak(path: Path) -> Pak:
    with path.open("rb") as f:
        head = f.read(40)
        if head[:4] != _MAGIC:
            raise ValueError("không phải gói LSPK")
        version = struct.unpack_from("<I", head, 4)[0]
        if version < 15:
            raise ValueError(f"LSPK phiên bản {version} chưa hỗ trợ")
        list_off, list_size = struct.unpack_from("<QI", head, 8)
        flags, priority = head[20], head[21]
        md5 = head[22:38]
        parts = struct.unpack_from("<H", head, 38)[0]
        f.seek(list_off)
        n, csize = struct.unpack("<II", f.read(8))
        esize = 272 if version >= 18 else 296
        raw = _lz4.decompress(f.read(csize), uncompressed_size=n * esize)
    entries = []
    for i in range(n):
        e = raw[i * esize:(i + 1) * esize]
        name = e[:256].split(b"\0", 1)[0].decode("utf-8", "replace")
        if version >= 18:
            off1, off2, part, fl, sod, size = struct.unpack_from("<IHBBII", e, 256)
            off = off1 | (off2 << 32)
        else:  # LSPK 15-16 (Divinity: Original Sin 2 DE)
            off, sod, size, part, fl, _crc = struct.unpack_from("<QQQIII", e, 256)
        entries.append(PakEntry(name, off, part, fl, sod, size))
    return Pak(version, flags, priority, md5, parts, entries)


def read_entry(path: Path, e: PakEntry) -> bytes:
    if e.part != 0:
        raise ValueError("file nằm ở gói phụ (_1.pak...), chưa hỗ trợ")
    with path.open("rb") as f:
        f.seek(e.offset)
        data = f.read(e.size_on_disk)
    return _decompress(e.method, data, e.size or e.size_on_disk)


def write_pak(path: Path, pak: Pak, replace: dict[str, bytes]) -> None:
    """Dựng lại gói: file trong `replace` được ghi mới (nén LZ4), file khác chép nguyên byte."""
    if pak.version < 18:
        raise ValueError("chỉ ghi được LSPK 18 (BG3)")
    with path.open("rb") as f:
        blobs = []
        for e in pak.entries:
            if e.name in replace:
                plain = replace[e.name]
                comp = _lz4.compress(plain, store_size=False)
                blobs.append((e.name, comp, 0x02 | (e.flags & 0xF0), len(plain)))
            else:
                f.seek(e.offset)
                blobs.append((e.name, f.read(e.size_on_disk), e.flags, e.size))
    path.write_bytes(_assemble(blobs, pak.version, pak.flags, pak.priority))


def build_pak(files: dict[str, bytes], priority: int = 0) -> bytes:
    """Tạo gói LSPK 18 mới (nén LZ4) từ danh sách file."""
    blobs = [(n, _lz4.compress(d, store_size=False), 0x02, len(d)) for n, d in files.items()]
    return _assemble(blobs, 18, 0, priority)


def _assemble(blobs, version: int, flags: int, priority: int) -> bytes:
    out = bytearray(b"\0" * 40)
    table = bytearray()
    for name, data, fl, size in blobs:
        off = len(out)
        out += data
        nb = name.encode("utf-8")[:255].ljust(256, b"\0")
        table += nb + struct.pack("<IHBBII", off & 0xFFFFFFFF, off >> 32, 0, fl, len(data), size)
    comp_table = _lz4.compress(bytes(table), store_size=False)
    list_off = len(out)
    out += struct.pack("<II", len(blobs), len(comp_table)) + comp_table
    # bỏ cờ "solid" (0x04): gói dựng lại nén từng file riêng
    struct.pack_into("<4sIQIBB16sH", out, 0, _MAGIC, version, list_off, 8 + len(comp_table),
                     flags & ~0x04, priority, bytes(16), 1)
    return bytes(out)


# ------------------------------------------------------------------ LOCA

def parse_loca(data: bytes) -> list[tuple[str, int, str]]:
    if data[:4] != b"LOCA":
        raise ValueError("không phải file .loca")
    n, text_off = struct.unpack_from("<II", data, 4)
    out, p, t = [], 12, text_off
    for _ in range(n):
        key = data[p:p + 64].split(b"\0", 1)[0].decode("utf-8", "replace")
        ver, ln = struct.unpack_from("<HI", data, p + 64)
        p += 70
        text = data[t:t + ln].rstrip(b"\0").decode("utf-8", "replace")
        t += ln
        out.append((key, ver, text))
    return out


def build_loca(entries: list[tuple[str, int, str]]) -> bytes:
    head = bytearray(b"LOCA" + struct.pack("<II", len(entries), 12 + 70 * len(entries)))
    body = bytearray()
    for key, ver, text in entries:
        b = text.encode("utf-8") + b"\0"
        head += key.encode("utf-8")[:63].ljust(64, b"\0") + struct.pack("<HI", ver, len(b))
        body += b
    return bytes(head + body)


def _loca_names(pak: Pak) -> list[str]:
    return [e.name for e in pak.entries if e.name.lower().endswith(".loca")]


class LarianLocaHandler(Handler):
    """Đọc/ghi các file .loca trong một gói LSPK (vd. Localization/English.pak)."""
    name = "larian-loca"

    def extract(self, path: Path) -> list[TextUnit]:
        pak = read_pak(path)
        units = []
        for e in pak.entries:
            if not e.name.lower().endswith(".loca"):
                continue
            for key, _, text in parse_loca(read_entry(path, e)):
                if is_translatable(text):
                    units.append(TextUnit(file=path, key=f"{e.name}:{key}", source=text, context=key))
        return units

    def write(self, path: Path, units, translations) -> bool:
        pak = read_pak(path)
        replace = {}
        for e in pak.entries:
            if not e.name.lower().endswith(".loca"):
                continue
            rows = parse_loca(read_entry(path, e))
            new = [(k, v, translations.get(t, t)) for k, v, t in rows]
            if new != rows:
                replace[e.name] = build_loca(new)
        if not replace:
            return False
        write_pak(path, pak, replace)
        return True


def english_paks(root: Path) -> list[Path]:
    loc = root / "Data" / "Localization"
    if not loc.is_dir():
        return []
    return [p for p in loc.glob("*.pak") if p.stem.lower() == "english"]
