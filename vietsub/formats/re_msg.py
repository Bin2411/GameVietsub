"""RE Engine (Capcom): file chữ `.msg.<bản>` (GMSG) và gói `.pak` (KPKA bản 4).

MSG: u32 bản, "GMSG", u64 0x10, u32 số mục, u32 số thuộc tính, u32 số ngôn ngữ, u32 0, u64 vị trí vùng chữ,
u64 ?, u64 bảng ngôn ngữ, u64 thuộc tính, u64 tên thuộc tính, rồi bảng vị trí mục (u64). Mỗi mục: GUID 16 byte, u32,
u32 băm, u64 tên, u64 thuộc tính, rồi u64 vị trí chuỗi cho từng ngôn ngữ (UTF-16, kết thúc 0). Vùng chữ được mã hóa
XOR với khóa 16 byte và byte trước đó. Ngôn ngữ: 0 Nhật, 1 Anh, 2 Pháp...

PAK (KPKA bản 4, cờ 0): u32 "KPKA", u8 4, u8 0, u16 cờ, u32 số file, u32 dấu; mỗi file 48 byte: u32 băm tên thường,
u32 băm tên hoa, u64 vị trí, u64 kích thước nén, u64 kích thước, u64 thuộc tính (4 bit thấp: 0 không nén, 1 deflate,
2 zstd), u64 kiểm tra. Tên file chỉ có dạng băm nên file chữ được nhận theo dấu hiệu "GMSG" ở byte 4.

Hiện app dùng để nhận ra game đã có bản Việt hóa (cột tiếng Anh đã là tiếng Việt), chưa ghi bản dịch.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

KEY = (207, 206, 251, 248, 236, 10, 51, 102, 147, 169, 29, 147, 80, 57, 95, 9)
ENGLISH = 1
VI_TEST = "ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"


def decrypt(b: bytes) -> bytes:
    out = bytearray(len(b))
    prev = 0
    for i, c in enumerate(b):
        out[i] = c ^ prev ^ KEY[i & 15]
        prev = c
    return bytes(out)


def encrypt(b: bytes) -> bytes:
    out = bytearray(len(b))
    prev = 0
    for i, c in enumerate(b):
        prev = out[i] = c ^ prev ^ KEY[i & 15]
    return bytes(out)


def is_msg(b: bytes) -> bool:
    return len(b) > 72 and b[4:8] == b"GMSG"


def read_msg(b: bytes) -> list[tuple[str, list[str]]]:
    """-> [(tên mục, [chuỗi theo ngôn ngữ])]."""
    ne, _, nl, _ = struct.unpack_from("<4I", b, 16)
    data_off = struct.unpack_from("<Q", b, 32)[0]
    pool = decrypt(b[data_off:])

    def s(o: int) -> str:
        p = o - data_off
        if p < 0 or p >= len(pool):
            return ""
        e = p
        while e + 1 < len(pool) and pool[e:e + 2] != b"\0\0":
            e += 2
        return pool[p:e].decode("utf-16le", "replace")

    eoffs = struct.unpack_from(f"<{ne}Q", b, 72)
    out = []
    for e in eoffs:
        name = s(struct.unpack_from("<Q", b, e + 24)[0])
        strs = struct.unpack_from(f"<{nl}Q", b, e + 40)
        out.append((name, [s(x) for x in strs]))
    return out


def english_is_vietnamese(entries) -> bool:
    texts = [l[ENGLISH] for _, l in entries if len(l) > ENGLISH and l[ENGLISH].strip()]
    vi = sum(1 for t in texts if any(c in VI_TEST for c in t.lower()))
    return bool(texts) and vi >= max(1, len(texts) // 5)


# ------------------------------------------------------------------ pak
def pak_entries(path: Path):
    with open(path, "rb") as f:
        h = f.read(16)
        if len(h) < 16 or h[:4] != b"KPKA":
            return []
        _, major, minor, feat, n, _ = struct.unpack("<4sBBHII", h)
        if major != 4 or feat:
            return []                                   # bảng mục mã hóa: chưa hỗ trợ
        tab = f.read(48 * n)
    out = []
    for k in range(n):
        lo, hi, off, csz, usz, attr, _ = struct.unpack_from("<IIQQQQQ", tab, 48 * k)
        out.append((hi << 32 | lo, off, csz, usz, attr))
    return out


def _data(f, e, limit: int | None = None) -> bytes:
    _, off, csz, usz, attr = e
    f.seek(off)
    raw = f.read(csz if limit is None else min(csz, max(limit, 4096)))
    c = attr & 0xF
    if c == 0:
        return raw
    if c == 1:
        d = zlib.decompressobj(-15)
        return d.decompress(raw, limit or 0)
    if c == 2:
        from compression import zstd
        dec = zstd.ZstdDecompressor()
        return dec.decompress(raw, limit or -1)
    return b""


def pak_msgs(path: Path, max_files: int = 20000):
    """Các file chữ trong gói: [(băm, dữ liệu)]."""
    es = pak_entries(path)
    if not es or len(es) > max_files:
        return []
    out = []
    with open(path, "rb") as f:
        for e in es:
            if e[3] < 72:
                continue
            try:
                if _data(f, e, 64)[4:8] != b"GMSG":
                    continue
                out.append((e[0], _data(f, e)))
            except Exception:
                continue
    return out


def installed_vietnamese(root: Path) -> str | None:
    """Tìm bản Việt hóa đã cài: file chữ rời trong natives/ hoặc gói patch. Trả về mô tả nơi tìm thấy."""
    root = Path(root)
    loose = [p for p in (root / "natives").rglob("*.msg.*")] if (root / "natives").is_dir() else []
    for p in loose[:40]:
        try:
            if english_is_vietnamese(read_msg(p.read_bytes())):
                return "natives/ (file chữ rời, cần REFramework)"
        except Exception:
            continue
    patches = sorted((p for p in root.glob("*.pak.patch_*.pak") if p.stat().st_size > 0), reverse=True)
    for p in patches:
        if p.stat().st_size > 2 << 30:
            continue
        for _, data in pak_msgs(p)[:40]:
            try:
                if english_is_vietnamese(read_msg(data)):
                    return p.name
            except Exception:
                continue
    return None
