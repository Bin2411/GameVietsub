"""Godot 3/4: gói .pck (file riêng hoặc gắn vào cuối .exe) và tài nguyên dịch OptimizedTranslation (.translation).

- Gói .pck: "GDPC", phiên bản, (v2: cờ + vị trí gốc dữ liệu), 16 int dự phòng, số file, rồi mục lục
  [độ dài + đường dẫn][offset int64][kích thước int64][md5 16 byte](v2: cờ int32).
- OptimizedTranslation (resource nhị phân RSRC): locale, hash_table, bucket_table, strings. Mỗi phần tử của bucket
  gồm (mã băm key, vị trí chuỗi, cỡ nén, cỡ gốc); chuỗi không nén khi hai cỡ bằng nhau.
- Ghi: dựng lại resource tiếng Anh với chuỗi tiếng Việt (không nén), nối dữ liệu mới vào cuối gói và sửa mục lục
  trỏ tới đó; giữ nguyên mã băm key nên game vẫn tra được.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

_EN_LOCALES = ("en", "en_us", "en-us", "en_gb", "english")


@dataclass
class PckEntry:
    path: str
    offset: int          # vị trí tuyệt đối trong file
    size: int
    index_pos: int       # vị trí của trường offset trong mục lục (để sửa)
    rel_base: int        # offset trong mục lục = offset tuyệt đối - rel_base


@dataclass
class Pck:
    file: Path
    start: int
    version: int
    entries: list[PckEntry]
    data_end: int        # cuối vùng dữ liệu (trước phần đuôi 12 byte nếu gắn vào exe)
    embedded: bool


def read_pck(path: Path) -> Pck | None:
    with path.open("rb") as f:
        head = f.read(4)
        embedded = head != b"GDPC"
        if embedded:
            f.seek(0, 2)
            end = f.tell()
            if end < 16:
                return None
            f.seek(end - 12)
            size, magic = struct.unpack("<q4s", f.read(12))
            if magic != b"GDPC":
                return None
            start, data_end = end - 12 - size, end - 12
        else:
            start = 0
            f.seek(0, 2)
            data_end = f.tell()
        f.seek(start)
        if f.read(4) != b"GDPC":
            return None
        ver, _maj, _min, _pat = struct.unpack("<4i", f.read(16))
        if ver >= 2:
            flags, base = struct.unpack("<iq", f.read(12))
            if flags & 1:
                return None                      # mục lục bị mã hóa
            rel = base + (start if embedded and base < start else 0)
        else:
            rel = start
        f.read(64)
        (n,) = struct.unpack("<i", f.read(4))
        entries = []
        for _ in range(n):
            (ln,) = struct.unpack("<i", f.read(4))
            p = f.read(ln).rstrip(b"\0").decode("utf-8", "replace")
            pos = f.tell()
            off, size = struct.unpack("<qq", f.read(16))
            f.read(16)
            if ver >= 2:
                f.read(4)
            entries.append(PckEntry(p, rel + off, size, pos, rel))
    return Pck(path, start, ver, entries, data_end, embedded)


def read_entry(pck: Pck, e: PckEntry) -> bytes:
    with pck.file.open("rb") as f:
        f.seek(e.offset)
        return f.read(e.size)


# ---------------- tài nguyên nén RSCC + font (.fontdata)
def rscc_decompress(d: bytes) -> bytes | None:
    """Tài nguyên Godot nén ("RSCC", kiểu nén 2 = zstd, chia khối)."""
    if d[:4] != b"RSCC":
        return None
    mode, bs, total = struct.unpack_from("<III", d, 4)
    if mode != 2 or bs <= 0:
        return None
    from vietsub.zstd_compat import zstd
    n = (total + bs - 1) // bs
    sizes = struct.unpack_from(f"<{n}I", d, 16)
    pos, out = 16 + 4 * n, bytearray()
    for sz in sizes:
        out += zstd.decompress(d[pos:pos + sz])
        pos += sz
    return bytes(out[:total])


def rscc_compress(raw: bytes, bs: int = 4096) -> bytes:
    from vietsub.zstd_compat import zstd
    blocks = [zstd.compress(raw[i:i + bs]) for i in range(0, len(raw), bs)]
    return (b"RSCC" + struct.pack("<III", 2, bs, len(raw)) + struct.pack(f"<{len(blocks)}I", *map(len, blocks))
            + b"".join(blocks))


_FONT_MAGIC = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"wOF2", b"wOFF")


def fontdata_font(raw: bytes) -> tuple[int, int] | None:
    """Vị trí (bắt đầu, độ dài) của file font TTF/OTF trong FontFile (thuộc tính "data", PackedByteArray = kiểu 31)."""
    i = raw.find(b"\x1f\x00\x00\x00")
    while i >= 0:
        if i + 12 <= len(raw):
            (ln,) = struct.unpack_from("<I", raw, i + 4)
            if raw[i + 8:i + 12] in _FONT_MAGIC and i + 8 + ln <= len(raw):
                return i + 8, ln
        i = raw.find(b"\x1f\x00\x00\x00", i + 1)
    return None


def fontdata_replace(raw: bytes, font: bytes) -> bytes:
    off, ln = fontdata_font(raw)
    end = off + ln + ((-ln) % 4)
    return raw[:off - 4] + struct.pack("<I", len(font)) + font + b"\0" * ((-len(font)) % 4) + raw[end:]


def patch_vietnamese_fonts(pck: Pck, log=lambda m: None) -> list[tuple[PckEntry, bytes]]:
    """Font chữ Latin (FontFile .fontdata) thiếu chữ Việt: thêm chữ (ttf_vi). Không thêm thì Godot mượn chữ của font
    khác, và chữ có trong font chính (A) bị ghép với dấu của font khác (Á) nên dấu lệch chỗ."""
    from . import ttf_vi
    out = []
    for e in pck.entries:
        if not e.path.endswith(".fontdata"):
            continue
        d = read_entry(pck, e)
        try:
            raw = rscc_decompress(d) if d[:4] == b"RSCC" else d
            loc = fontdata_font(raw) if raw else None
            if not loc:
                continue
            font = raw[loc[0]:loc[0] + loc[1]]
            if ttf_vi.missing(font, ttf_vi.LATIN) or not ttf_vi.missing(font):     # cả font CJK có chữ Latin (DotGothic16)
                continue
            new, added, _failed = ttf_vi.add_vietnamese(font)
        except Exception:
            continue
        if added:
            raw2 = fontdata_replace(raw, new)
            out.append((e, rscc_compress(raw2) if d[:4] == b"RSCC" else raw2))
            log(f"Font {e.path.rsplit('/', 1)[-1].split('.')[0]}: thêm {len(added)} chữ tiếng Việt")
    return out


def _font_bytes(raw: bytes) -> bytes:
    """WOFF/WOFF2 → TTF/OTF thường (Godot đọc được cả hai)."""
    if raw[:4] not in (b"wOF2", b"wOFF"):
        return raw
    import io
    from fontTools.ttLib import TTFont
    f = TTFont(io.BytesIO(raw))
    f.flavor = None
    out = io.BytesIO()
    f.save(out)
    return out.getvalue()


def _shift_local_offsets(raw: bytes, after: int, delta: int) -> bytes:
    """Resource nhị phân: bảng tài nguyên con [local://... + offset u64]; dời offset nằm sau chỗ đã đổi cỡ."""
    import re
    b = bytearray(raw)
    for m in re.finditer(rb"local://[A-Za-z0-9_]+\x00", raw):
        (off,) = struct.unpack_from("<Q", raw, m.end())
        if off > after:
            struct.pack_into("<Q", b, m.end(), off + delta)
    return bytes(b)


def patch_embedded_fonts(pck: Pck, log=lambda m: None) -> list[tuple[PckEntry, bytes]]:
    """FontFile nhúng thẳng trong theme / scene (.res, .scn), thường là WOFF2 kèm ảnh chữ vẽ sẵn: thiếu chữ Việt
    thì thêm, đã có thì làm dày nét dấu (game vẽ chữ nhỏ không làm mịn làm rơi dấu mảnh)."""
    from . import ttf_vi
    out = []
    for e in pck.entries:
        if not e.path.endswith((".res", ".scn")):
            continue
        d = read_entry(pck, e)
        try:
            raw = rscc_decompress(d) if d[:4] == b"RSCC" else d
        except Exception:
            continue
        if not raw or raw[:4] != b"RSRC" or b"FontFile" not in raw:
            continue
        loc = fontdata_font(raw)
        if not loc:
            continue
        try:
            font = _font_bytes(raw[loc[0]:loc[0] + loc[1]])
            if ttf_vi.missing(font, ttf_vi.LATIN):
                continue
            if ttf_vi.missing(font):
                new, done, _ = ttf_vi.add_vietnamese(font)
                what = f"thêm {len(done)} chữ tiếng Việt"
            else:
                new, done = ttf_vi.thicken_marks(font)
                what = f"làm dày {len(done)} dấu"
        except Exception:
            continue
        if not done:
            continue
        raw2 = fontdata_replace(raw, new)
        raw2 = _shift_local_offsets(raw2, loc[0], len(raw2) - len(raw))
        out.append((e, rscc_compress(raw2) if d[:4] == b"RSCC" else raw2))
        log(f"Font nhúng trong {e.path.rsplit('/', 1)[-1].split('-')[-1]}: {what}")
    return out


def append_entries(path: Path, pck: Pck, patches: list[tuple[PckEntry, bytes]]) -> None:
    """Nối dữ liệu mới vào cuối gói và sửa mục lục trỏ tới đó (gói gắn trong exe: ghi lại phần đuôi 12 byte)."""
    with path.open("r+b") as f:
        end = pck.data_end
        f.seek(end)
        tail = f.read()
        f.seek(end)
        for e, data in patches:
            pos = f.tell()
            f.write(data)
            f.write(b"\0" * ((-f.tell()) % 16))
            here = f.tell()
            f.seek(e.index_pos)
            f.write(struct.pack("<qq", pos - e.rel_base, len(data)) + hashlib.md5(data).digest())
            f.seek(here)
        if pck.embedded and len(tail) == 12:
            f.write(struct.pack("<q", f.tell() - pck.start) + b"GDPC")
        f.truncate()


# ---------------- OptimizedTranslation
@dataclass
class OptTranslation:
    data: bytes
    locale: str
    hash_table: list[int]
    bucket_table: list[int]
    strings: bytes
    spans: dict[str, tuple[int, int]]     # tên thuộc tính -> (đầu, cuối) của giá trị trong data


def _read_props(d: bytes, pos: int, count: int):
    props = {}
    spans = {}
    for _ in range(count):
        (_name,) = struct.unpack_from("<i", d, pos)
        pos += 4
        start = pos
        (vt,) = struct.unpack_from("<i", d, pos)
        pos += 4
        if vt == 5:                                    # String
            (n,) = struct.unpack_from("<i", d, pos)
            val = d[pos + 4:pos + 4 + n].rstrip(b"\0").decode("utf-8", "replace")
            pos += 4 + n
            key = "locale"
        elif vt == 32:                                 # PackedInt32Array
            (n,) = struct.unpack_from("<i", d, pos)
            val = list(struct.unpack_from(f"<{n}i", d, pos + 4))
            pos += 4 + 4 * n
            key = "hash_table" if "hash_table" not in props else "bucket_table"
        elif vt == 31:                                 # PackedByteArray
            (n,) = struct.unpack_from("<i", d, pos)
            val = d[pos + 4:pos + 4 + n]
            pos += 4 + n + (-n) % 4
            key = "strings"
        elif vt == 1:                                  # Nil (vd. script trống)
            continue
        else:
            break                                      # kiểu khác: dừng, giữ các thuộc tính đã đọc
        props[key] = val
        spans[key] = (start, pos)
    return props, spans, pos


def parse_opt_translation(d: bytes) -> OptTranslation | None:
    if d[:4] != b"RSRC":
        return None
    marker = b"\x15\x00\x00\x00OptimizedTranslation\x00"
    i = d.rfind(marker)
    if i < 0:
        return None
    pos = i + len(marker)
    try:
        (count,) = struct.unpack_from("<i", d, pos)
        got = _read_props(d, pos + 4, count)
    except struct.error:
        return None
    if not got:
        return None
    props, spans, _ = got
    if not all(k in props for k in ("hash_table", "bucket_table", "strings")):
        return None
    return OptTranslation(d, props.get("locale", ""), props["hash_table"], props["bucket_table"],
                          props["strings"], spans)


def _elements(t: OptTranslation):
    """(vị trí phần tử trong bucket_table, mã băm key, vị trí chuỗi, cỡ nén, cỡ gốc)"""
    bt = t.bucket_table
    for off in t.hash_table:
        if off < 0 or off + 2 > len(bt):
            continue
        size = bt[off]
        for j in range(size):
            k = off + 2 + j * 4
            if k + 4 <= len(bt):
                yield k, bt[k], bt[k + 1], bt[k + 2], bt[k + 3]


def messages(t: OptTranslation) -> list[tuple[int, str]]:
    out = []
    for _k, h, so, comp, unc in _elements(t):
        if comp != unc:
            continue                                   # chuỗi nén smaz: chưa đọc
        raw = t.strings[so:so + unc].split(b"\0", 1)[0]
        out.append((h & 0xFFFFFFFF, raw.decode("utf-8", "replace")))
    return out


def rebuild(t: OptTranslation, new_text: dict[int, str]) -> bytes:
    """Resource mới: chuỗi được thay theo mã băm key (giữ nguyên chuỗi nén / chuỗi không đổi)."""
    bt = list(t.bucket_table)
    strings = bytearray()
    for k, h, so, comp, unc in _elements(t):
        old = t.strings[so:so + comp]
        if comp == unc and (h & 0xFFFFFFFF) in new_text:
            b = new_text[h & 0xFFFFFFFF].encode("utf-8") + b"\0"
            bt[k + 1], bt[k + 2], bt[k + 3] = len(strings), len(b), len(b)
            strings += b
        else:
            bt[k + 1] = len(strings)
            strings += old
    d = t.data
    a, b = t.spans["bucket_table"]
    c, e = t.spans["strings"]
    bt_bytes = struct.pack("<ii", 32, len(bt)) + struct.pack(f"<{len(bt)}i", *bt)
    pad = (-len(strings)) % 4
    st_bytes = struct.pack("<ii", 31, len(strings)) + bytes(strings) + b"\0" * pad
    if a < c:
        return d[:a] + bt_bytes + d[b:c] + st_bytes + d[e:]
    return d[:c] + st_bytes + d[e:a] + bt_bytes + d[b:]


def is_english_translation(path: str, t: OptTranslation) -> bool:
    loc = t.locale.lower().replace(" ", "")
    if loc in _EN_LOCALES or loc.startswith("en_") or loc.startswith("en-"):
        return True
    stem = path.rsplit("/", 1)[-1].rsplit(".", 2)
    return len(stem) >= 2 and stem[-2].lower() in _EN_LOCALES


def find_pck(root: Path) -> list[Path]:
    out = [p for p in root.rglob("*.pck") if p.stat().st_size > 32]
    for exe in root.rglob("*.exe"):
        try:
            with exe.open("rb") as f:
                f.seek(-4, 2)
                if f.read(4) == b"GDPC":
                    out.append(exe)
        except OSError:
            continue
    return out


class GodotPckHandler(Handler):
    """Đích là chính file .pck / .exe chứa gói."""
    name = "godot-pck"

    def _english(self, path: Path):
        pck = read_pck(path)
        if not pck:
            return None, []
        out = []
        for e in pck.entries:
            if not e.path.endswith(".translation"):
                continue
            t = parse_opt_translation(read_entry(pck, e))
            if t and is_english_translation(e.path, t):
                out.append((e, t))
        return pck, out

    def extract(self, path: Path) -> list[TextUnit]:
        _, found = self._english(path)
        units = []
        for e, t in found:
            name = e.path.rsplit("/", 1)[-1]
            for h, s in messages(t):
                if is_translatable(s):
                    units.append(TextUnit(file=path, key=f"{e.path}|{h:08x}", source=s, context=name))
        return units

    def write(self, path: Path, units, translations) -> bool:
        pck, found = self._english(path)
        if not pck:
            return False
        patches = []
        for e, t in found:
            new = {h: translations[s] for h, s in messages(t) if s in translations and translations[s] != s}
            if new:
                patches.append((e, rebuild(t, new)))
        if not patches:
            return False
        patches += patch_vietnamese_fonts(pck, self._log)
        patches += patch_embedded_fonts(pck, self._log)
        append_entries(path, pck, patches)
        return True

    _log = staticmethod(lambda m: None)
