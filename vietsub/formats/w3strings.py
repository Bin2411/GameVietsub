"""The Witcher 3: file chữ .w3strings (content/content0/en.w3strings...).

Bố cục (số nguyên little-endian): "RTSW", version u32, key1 u16, [số mục bit6][mục 12 byte: id^magic, offset, độ dài]
[số mục bit6][mục 8 byte: mã băm key, id^magic][số đơn vị UTF-16 bit6][dữ liệu chuỗi] ... key2 u16 ở 2 byte cuối.
(key1<<16)|key2 cho biết ngôn ngữ và hằng số magic. Mỗi ký tự UTF-16 được XOR với khóa xoay vòng.

Ghi: không sửa file gốc mà tạo mod mods/modGameVietsub/content/en.w3strings: game nạp chuỗi của mod đè lên
chuỗi gốc cùng id.
"""
from __future__ import annotations

import io
import struct
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

# (key1<<16)|key2 -> (mã ngôn ngữ, magic)
LANGS = {
    0x83496237: ("pl", 0x73946816), 0x43975139: ("en", 0x79321793), 0x75886138: ("de", 0x42791159),
    0x45931894: ("it", 0x12375973), 0x23863176: ("fr", 0x75921975), 0x24987354: ("cz", 0x21793217),
    0x18796651: ("es", 0x42387566), 0x18632176: ("zh", 0x16875467), 0x63481486: ("ru", 0x42386347),
    0x42378932: ("hu", 0x67823218), 0x54834893: ("jp", 0x59825646),
}
EN_KEY = 0x43975139


def read_bit6(f) -> int:
    result, shift, i = 0, 0, 1
    while True:
        b = f.read(1)[0]
        s, mask = 6, 0xFF
        if b > 127:
            mask, s = 127, 7
        elif b > 63 and i == 1:
            mask = 63
        if shift < 32:
            result |= (b & mask) << shift
        shift += s
        if b < 64 or (i >= 3 and b < 128):
            break
        i += 1
    return result


def write_bit6(c: int) -> bytes:
    """Ngược với read_bit6: byte 1 mang 6 bit (cờ tiếp 0x40); byte 2 kết thúc nếu < 64, tiếp nối mang 7 bit
    (cờ 0x80); từ byte 3 kết thúc khi < 128."""
    if c < 64:
        return bytes([c])
    out = [0x40 | (c & 63)]
    c >>= 6
    i = 2
    while True:
        limit = 64 if i == 2 else 128
        if c < limit:
            out.append(c)
            return bytes(out)
        out.append(0x80 | (c & 127))
        c >>= 7
        i += 1


def _crypt(units: list[int], magic: int, mask: int = 0xFFFF) -> list[int]:
    """XOR với khóa xoay vòng; mask 0xFF cho bản Remastered (chuỗi UTF-8, XOR từng byte)."""
    k = (magic >> 8) & 0xFFFF
    ck_mul = len(units) + 1
    out = []
    for u in units:
        ck = (ck_mul * k) & 0xFFFF
        out.append(u ^ (ck & mask))
        k = ((k << 1) | (k >> 15)) & 0xFFFF
    return out


def _encode(s: str, wide: bool) -> list[int]:
    if wide:
        b = s.encode("utf-16-le")
        return list(struct.unpack(f"<{len(b) // 2}H", b))
    return list(s.encode("utf-8"))


def _decode(units: list[int], wide: bool) -> str:
    if wide:
        return struct.pack(f"<{len(units)}H", *units).decode("utf-16-le", "replace")
    return bytes(units).decode("utf-8", "replace")


class W3Strings:
    def __init__(self, version: int, key: int, strings: dict[int, str], keys: list[tuple[int, int]],
                 wide: bool = True):
        self.version, self.key, self.strings, self.keys, self.wide = version, key, strings, keys, wide

    @property
    def magic(self) -> int:
        return LANGS[self.key][1]

    @classmethod
    def load(cls, data: bytes) -> "W3Strings":
        if data[:4] != b"RTSW":
            raise ValueError("không phải w3strings")
        version, key1 = struct.unpack_from("<IH", data, 4)
        key = (key1 << 16) | struct.unpack_from("<H", data, len(data) - 2)[0]
        if key not in LANGS:
            raise ValueError("ngôn ngữ w3strings không rõ")
        magic = LANGS[key][1]
        f = io.BytesIO(data)
        f.seek(10)
        b1 = [struct.unpack("<III", f.read(12)) for _ in range(read_bit6(f))]
        b2 = [struct.unpack("<II", f.read(8)) for _ in range(read_bit6(f))]
        total = read_bit6(f)
        start = f.tell()
        wide = len(data) - 2 - start != total          # bản cũ: UTF-16; Remastered: UTF-8 (đơn vị = byte)
        unit = 2 if wide else 1
        strings = {}
        for sid, off, ln in b1:
            p = start + off * unit
            units = list(struct.unpack_from(f"<{ln}H", data, p)) if wide else list(data[p:p + ln])
            strings[sid ^ magic] = _decode(_crypt(units, magic, 0xFFFF if wide else 0xFF), wide)
        keys = [(h, sid ^ magic) for h, sid in b2]
        return cls(version, key, strings, keys, wide)

    def dump(self) -> bytes:
        magic = self.magic
        ids = sorted(self.strings, key=lambda i: i ^ magic)
        buf, b1 = bytearray(), bytearray()
        unit = 2 if self.wide else 1
        for sid in ids:
            units = _encode(self.strings[sid], self.wide)
            b1 += struct.pack("<III", sid ^ magic, len(buf) // unit, len(units))
            enc = _crypt(units, magic, 0xFFFF if self.wide else 0xFF)
            buf += (struct.pack(f"<{len(enc)}H", *enc) if self.wide else bytes(enc)) + b"\0" * unit
        b2 = b"".join(struct.pack("<II", h, sid ^ magic) for h, sid in sorted(self.keys))
        return (b"RTSW" + struct.pack("<IH", self.version, self.key >> 16)
                + write_bit6(len(ids)) + bytes(b1) + write_bit6(len(self.keys)) + b2
                + write_bit6(len(buf) // unit) + bytes(buf) + struct.pack("<H", self.key & 0xFFFF))


def english_files(root: Path) -> list[Path]:
    return sorted(p for p in (root / "content").rglob("en.w3strings")) + \
        sorted(p for p in (root / "dlc").rglob("en.w3strings") if (root / "dlc").is_dir())


class W3StringsHandler(Handler):
    """Đích: mods/modGameVietsub/content/en.w3strings; nguồn: mọi en.w3strings của game (gộp lại)."""
    name = "w3strings"

    def __init__(self, sources: list[Path]):
        self.sources = sources

    def _all(self) -> tuple[W3Strings | None, dict[int, str]]:
        first, merged = None, {}
        for p in self.sources:
            try:
                w = W3Strings.load(p.read_bytes())
            except (OSError, ValueError, struct.error):
                continue
            first = first or w
            merged.update(w.strings)
        return first, merged

    def extract(self, path: Path) -> list[TextUnit]:
        _, merged = self._all()
        return [TextUnit(file=path, key=str(sid), source=s, context=str(sid))
                for sid, s in merged.items() if is_translatable(s)]

    def write(self, path: Path, units, translations) -> bool:
        first, merged = self._all()
        if first is None:
            return False
        out = {sid: translations[s] for sid, s in merged.items() if s in translations and translations[s] != s}
        if not out:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(W3Strings(first.version, EN_KEY, out, [], first.wide).dump())
        return True
