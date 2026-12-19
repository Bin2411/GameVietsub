"""Gói PSARC (Sony; Naughty Dog: The Last of Us Part I...) nén Oodle, và bảng chữ `text2/<mã>.*` của Naughty Dog.

PSARC (big-endian): "PSAR", u16.u16 bản, 4 byte kiểu nén ("oodl"/"zlib"), u32 độ dài mục lục, u32 cỡ mục (30),
u32 số mục, u32 cỡ khối (65536), u32 cờ; mỗi mục: MD5 tên (16), u32 khối đầu, u40 kích thước, u40 vị trí; rồi bảng
cỡ nén của từng khối (u16 khi cỡ khối 64 KiB; 0 = khối đầy không nén; bằng cỡ thật = không nén). Mục 0 là danh sách
tên (ngăn bằng \\0 hoặc xuống dòng); mục lục được sắp theo MD5 nên ghép tên ↔ mục bằng MD5 của tên.
Oodle: gọi thư viện oo2core_*_win64.dll có sẵn trong thư mục game (không tải thêm).

Bảng chữ text2 (little-endian): u32 số câu, số câu × (u64 băm, u32 vị trí từ đầu vùng chữ, u32 0) sắp theo băm,
rồi vùng chữ UTF-8 kết thúc 0.

Ghi (gói không còn chỗ trống trong mục lục): dữ liệu mới nén Oodle nối vào cuối gói; dải khối của file mới mượn của
các file "hy sinh" (bảng chữ của một ngôn ngữ khác có dung lượng lớn nhất), các file đó được trỏ về dữ liệu gốc của
file tiếng Anh (người chơi ngôn ngữ đó thấy tiếng Anh). Sao lưu: phần mục lục ở đầu gói + kích thước gốc.
"""
from __future__ import annotations

import ctypes
import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

_OODLE: dict[str, object] = {}


def oodle_dll(root: Path) -> Path | None:
    for p in sorted(Path(root).glob("oo2core_*_win64.dll"), reverse=True):
        return p
    return None


class Oodle:
    def __init__(self, dll: Path):
        key = str(dll)
        if key not in _OODLE:
            _OODLE[key] = ctypes.WinDLL(key)
        lib = _OODLE[key]
        self.dec = lib.OodleLZ_Decompress
        self.dec.restype = ctypes.c_ssize_t
        self.dec.argtypes = [ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int]
        self.comp = lib.OodleLZ_Compress
        self.comp.restype = ctypes.c_ssize_t
        self.comp.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_int,
                              ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t]

    def decompress(self, src: bytes, n: int) -> bytes:
        dst = ctypes.create_string_buffer(n)
        r = self.dec(src, len(src), dst, n, 1, 0, 0, None, 0, None, None, None, 0, 3)
        if r != n:
            raise ValueError("giải nén Oodle lỗi")
        return dst.raw

    def compress(self, raw: bytes, compressor: int = 8, level: int = 4) -> bytes:
        dst = ctypes.create_string_buffer(len(raw) + 65536 + len(raw) // 2)
        r = self.comp(compressor, raw, len(raw), dst, level, None, None, None, None, 0)
        if r <= 0:
            raise ValueError("nén Oodle lỗi")
        return dst.raw[:r]


@dataclass
class Entry:
    index: int
    md5: bytes
    block: int
    size: int
    off: int


class Psarc:
    def __init__(self, path: Path, oodle: Oodle | None = None):
        self.path = Path(path)
        self.oodle = oodle
        with open(self.path, "rb") as f:
            h = f.read(32)
            magic, ver, comp, toclen, esz, n, bs, flags = struct.unpack(">4sI4sIIIII", h)
            if magic != b"PSAR":
                raise ValueError("không phải gói PSARC")
            self.comp, self.toclen, self.esz, self.bs = comp, toclen, esz, bs
            self.toc = bytearray(h + f.read(toclen - 32))
        self.entries = []
        for k in range(n):
            o = 32 + k * esz
            e = self.toc[o:o + esz]
            self.entries.append(Entry(k, bytes(e[:16]), struct.unpack(">I", e[16:20])[0],
                                      int.from_bytes(e[20:25], "big"), int.from_bytes(e[25:30], "big")))
        self.nb = 2 if bs <= 65536 else (3 if bs <= 1 << 24 else 4)
        self.btab = 32 + n * esz
        nblocks = (toclen - self.btab) // self.nb
        self.blocks = [int.from_bytes(self.toc[self.btab + i * self.nb:self.btab + (i + 1) * self.nb], "big")
                       for i in range(nblocks)]
        names = self.read(self.entries[0]).decode("utf-8", "replace").replace("\0", "\n").split("\n")
        bym = {e.md5: e for e in self.entries}
        self.byname: dict[str, Entry] = {}
        for nm in names:
            e = bym.get(hashlib.md5(nm.encode("utf-8")).digest())
            if nm and e:
                self.byname[nm] = e

    def read(self, e: Entry) -> bytes:
        out, left, bi = [], e.size, e.block
        with open(self.path, "rb") as f:
            f.seek(e.off)
            while left > 0:
                want = min(self.bs, left)
                cs = self.blocks[bi] or self.bs
                raw = f.read(cs)
                if cs == want:
                    out.append(raw)
                elif self.comp == b"zlib":
                    import zlib
                    out.append(zlib.decompress(raw))
                else:
                    if not self.oodle:
                        raise ValueError("gói nén Oodle: không thấy thư viện oo2core trong thư mục game")
                    out.append(self.oodle.decompress(raw, want))
                left -= want
                bi += 1
        return b"".join(out)

    def nblocks(self, size: int) -> int:
        return max(1, -(-size // self.bs))

    def compressor(self) -> int:
        """Bộ nén Oodle gói đang dùng (byte thứ 2 của khối nén: 0x06 Kraken, 0x0A Mermaid, 0x0C Leviathan...)."""
        with open(self.path, "rb") as f:
            for e in self.entries[1:200]:
                if self.blocks[e.block] and self.blocks[e.block] < min(self.bs, e.size):
                    f.seek(e.off)
                    h = f.read(2)
                    return {0x06: 8, 0x0A: 9, 0x0C: 13, 0x0B: 11}.get(h[1], 8) if h[:1] == b"\x8c" else 8
        return 8

    def patch(self, files: dict[str, bytes], donors: list[tuple[str, str]], backup, log=lambda m: None) -> list[str]:
        """files: tên → dữ liệu mới. donors: [(file hy sinh, file gốc để nó trỏ về)].
        Trả về tên các file đã ghi. Dữ liệu nối vào cuối gói, mục lục sửa tại chỗ."""
        pool = []                                          # các dải khối mượn được: [khối đầu, số khối]
        redirect = []
        for victim, alias in donors:
            v, a = self.byname.get(victim), self.byname.get(alias)
            if not v or not a:
                continue
            pool.append([v.block, self.nblocks(v.size)])
            redirect.append((v, a))
        plan = []
        for name, data in files.items():
            e = self.byname.get(name)
            if not e:
                continue
            need = self.nblocks(len(data))
            slot = next((p for p in pool if p[1] >= need), None)
            if slot is None:
                log(f"Không đủ chỗ trong gói cho {name} (cần {need} khối)")
                continue
            start = slot[0]
            slot[0] += need
            slot[1] -= need
            plan.append((e, data, start))
        if not plan:
            return []
        backup.backup_tail(self.path, head=self.toclen)
        comp = self.compressor() if self.comp == b"oodl" else None
        with open(self.path, "r+b") as f:
            f.seek(0, 2)
            for e, data, start in plan:
                pos = f.tell()
                bi = start
                for k in range(0, len(data), self.bs):
                    raw = data[k:k + self.bs]
                    blob = raw
                    if comp is not None and self.oodle:
                        c = self.oodle.compress(raw, comp)
                        if len(c) < len(raw):
                            blob = c
                    elif self.comp == b"zlib":
                        import zlib
                        c = zlib.compress(raw, 9)
                        if len(c) < len(raw):
                            blob = c
                    f.write(blob)
                    self.blocks[bi] = 0 if len(blob) == self.bs else len(blob)
                    bi += 1
                for v, a in redirect:                     # file hy sinh trỏ về dữ liệu gốc của file tiếng Anh
                    if a is e:
                        self._set(v, a.block, a.size, a.off)
                self._set(e, start, len(data), pos)
            for i, b in enumerate(self.blocks):
                self.toc[self.btab + i * self.nb:self.btab + (i + 1) * self.nb] = b.to_bytes(self.nb, "big")
            f.seek(0)
            f.write(self.toc)
        backup.record_written(self.path)
        done = {id(e) for e, _, _ in plan}
        return [nm for nm in files if id(self.byname.get(nm)) in done]

    def _set(self, e: Entry, block: int, size: int, off: int) -> None:
        o = 32 + e.index * self.esz
        self.toc[o + 16:o + 20] = struct.pack(">I", block)
        self.toc[o + 20:o + 25] = size.to_bytes(5, "big")
        self.toc[o + 25:o + 30] = off.to_bytes(5, "big")
        e.block, e.size, e.off = block, size, off


# ------------------------------------------------------------------ bảng chữ Naughty Dog (text2)
def first_string(b: bytes) -> str:
    """Chuỗi ở vị trí 0 của vùng chữ ("UNKNOWN STRING!!!"): giữ nguyên ở đầu khi dựng lại."""
    n = struct.unpack_from("<I", b, 0)[0]
    base = 4 + 16 * n
    return b[base:b.index(b"\0", base)].decode("utf-8", "replace")


def parse_text(b: bytes) -> list[tuple[int, str]]:
    n = struct.unpack_from("<I", b, 0)[0]
    base = 4 + 16 * n
    out = []
    for k in range(n):
        h, o, _ = struct.unpack_from("<QII", b, 4 + 16 * k)
        e = b.index(b"\0", base + o)
        out.append((h, b[base + o:e].decode("utf-8", "replace")))
    return out


def build_text(items: list[tuple[int, str]], first: str = "") -> bytes:
    items = sorted(items)
    pool, offs, seen = bytearray(), [], {}
    if first:
        seen[first] = 0
        pool += first.encode("utf-8") + b"\0"
    for _, s in items:
        if s not in seen:
            seen[s] = len(pool)
            pool += s.encode("utf-8") + b"\0"
        offs.append(seen[s])
    head = struct.pack("<I", len(items)) + b"".join(struct.pack("<QII", h, o, 0) for (h, _), o in zip(items, offs))
    return head + bytes(pool)
