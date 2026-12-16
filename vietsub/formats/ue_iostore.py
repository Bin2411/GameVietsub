"""IoStore của Unreal Engine 5 (.utoc + .ucas): chỉ đọc. Package (.uasset/.umap) nằm trong .ucas dạng
khối nén (Oodle/Zlib); .utoc chứa bảng chunk, bảng khối nén và cây thư mục (tên file -> chỉ số chunk).
Dùng để quét FText trong package; bản dịch vẫn ghi vào Game.locres trong gói vá .pak (xem ue_pak.py).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

MAGIC = b"-==--==--==--==-"
F_COMPRESSED, F_ENCRYPTED, F_SIGNED, F_INDEXED = 1, 2, 4, 8


class IoStoreError(ValueError):
    pass


@dataclass
class IoEntry:
    path: str                 # đường dẫn đầy đủ (mount point + tên), ví dụ ../../../Game/Content/UI/W.uasset
    index: int                # chỉ số chunk trong .utoc
    uncompressed: int = 0


@dataclass
class Toc:
    utoc: Path
    version: int
    flags: int
    block_size: int
    partition_size: int
    partitions: int
    offlen: list = field(default_factory=list)       # (offset, length) theo chỉ số chunk
    blocks: list = field(default_factory=list)       # (offset, csize, usize, method)
    methods: list = field(default_factory=list)
    entries: list = field(default_factory=list)      # IoEntry

    @property
    def encrypted(self) -> bool:
        return bool(self.flags & F_ENCRYPTED)

    def ucas(self, part: int) -> Path:
        stem = self.utoc.with_suffix("")
        return Path(f"{stem}.ucas") if part == 0 else Path(f"{stem}_s{part}.ucas")


def _u40be(b: bytes, p: int) -> int:
    return int.from_bytes(b[p:p + 5], "big")


def _fstring(b: bytes, p: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<i", b, p)
    p += 4
    if n == 0:
        return "", p
    if n < 0:
        raw = b[p:p - 2 * n]
        return raw.decode("utf-16-le").rstrip("\0"), p - 2 * n
    return b[p:p + n].decode("utf-8", "replace").rstrip("\0"), p + n


def read_toc(utoc: Path) -> Toc:
    b = utoc.read_bytes()
    if b[:16] != MAGIC:
        raise IoStoreError("không phải file .utoc")
    version = b[16]
    (hsize, count, nblocks, bsize_entry, nmeth, meth_len, block_size, dir_size, partitions) = \
        struct.unpack_from("<9I", b, 20)
    flags = b[80]
    seeds, = struct.unpack_from("<I", b, 84)
    part_size, = struct.unpack_from("<Q", b, 88)
    no_hash, = struct.unpack_from("<I", b, 96)
    if version < 3:
        part_size, partitions, seeds, no_hash = 1 << 62, 1, 0, 0
    toc = Toc(utoc, version, flags, block_size, part_size or (1 << 62), max(partitions, 1))
    p = hsize
    p += 12 * count                                         # chunk id
    for i in range(count):
        toc.offlen.append((_u40be(b, p), _u40be(b, p + 5)))
        p += 10
    if version >= 4:
        p += 4 * seeds
    if version >= 5:
        p += 4 * no_hash
    for i in range(nblocks):
        e = b[p:p + 12]
        off = int.from_bytes(e[0:5], "little")
        cs = int.from_bytes(e[5:8], "little")
        us = int.from_bytes(e[8:11], "little")
        toc.blocks.append((off, cs, us, e[11]))
        p += bsize_entry or 12
    for i in range(nmeth):
        toc.methods.append(b[p:p + meth_len].split(b"\0")[0].decode("ascii", "replace"))
        p += meth_len
    if flags & F_SIGNED:
        (hs,) = struct.unpack_from("<i", b, p)
        p += 4 + 2 * hs + 20 * nblocks
    if flags & F_INDEXED and dir_size and not toc.encrypted:
        toc.entries = _dir_index(b[p:p + dir_size], toc)
    return toc


def _dir_index(b: bytes, toc: Toc) -> list[IoEntry]:
    mount, p = _fstring(b, 0)
    (nd,) = struct.unpack_from("<i", b, p)
    p += 4
    dirs = [struct.unpack_from("<4I", b, p + 16 * i) for i in range(nd)]
    p += 16 * nd
    (nf,) = struct.unpack_from("<i", b, p)
    p += 4
    files = [struct.unpack_from("<3I", b, p + 12 * i) for i in range(nf)]
    p += 12 * nf
    (ns,) = struct.unpack_from("<i", b, p)
    p += 4
    names = []
    for _ in range(ns):
        s, p = _fstring(b, p)
        names.append(s)
    NONE = 0xFFFFFFFF
    out: list[IoEntry] = []
    stack = [(0, mount.rstrip("/") + "/")] if nd else []
    seen = set()
    while stack:
        d, prefix = stack.pop()
        if d == NONE or d in seen or d >= nd:
            continue
        seen.add(d)
        name, child, sibling, ffile = dirs[d]
        here = prefix if name == NONE else prefix + names[name] + "/"
        f = ffile
        guard = 0
        while f != NONE and f < nf and guard < nf:
            fname, nxt, idx = files[f]
            if idx < len(toc.offlen):
                out.append(IoEntry(here + names[fname], idx, toc.offlen[idx][1]))
            f = nxt
            guard += 1
        stack.append((sibling, prefix))
        stack.append((child, here))
    return out


def read_chunk(toc: Toc, idx: int, game_root: Path | None = None) -> bytes:
    from .ue_pak import _decompress
    if toc.encrypted:
        raise IoStoreError("IoStore bị mã hóa AES")
    off, length = toc.offlen[idx]
    if length == 0:
        return b""
    bs = toc.block_size
    first, last = off // bs, (off + length - 1) // bs
    out = bytearray()
    handles = {}
    try:
        for bi in range(first, last + 1):
            boff, cs, us, m = toc.blocks[bi]
            part, poff = divmod(boff, toc.partition_size)
            f = handles.get(part)
            if f is None:
                f = handles[part] = toc.ucas(part).open("rb")
            f.seek(poff)
            raw = f.read(cs)
            if m == 0:
                out += raw[:us]
            else:
                name = toc.methods[m - 1] if m - 1 < len(toc.methods) else str(m)
                out += _decompress(name, raw, us, game_root)
    finally:
        for f in handles.values():
            f.close()
    start = off - first * bs
    return bytes(out[start:start + length])


def find_tocs(paks: Path) -> list[Path]:
    """Các .utoc gốc của game (bỏ global.utoc và gói vá của mod/app)."""
    out = []
    for t in sorted(paks.glob("*.utoc")):
        low = t.name.lower()
        if low == "global.utoc" or low.startswith(("zz", "z_")) or low.endswith("_p.utoc"):
            continue
        out.append(t)
    return out


@dataclass
class IoAsset:
    """Một package trong IoStore, dùng thay LocresSource cho bộ quét FText."""
    toc: Toc
    entry: IoEntry

    @property
    def pak(self) -> Path:
        return self.toc.utoc

    def read(self, game_root: Path | None = None) -> bytes:
        return read_chunk(self.toc, self.entry.index, game_root)


def find_io_text_assets(paks: Path, limit: int = 6000) -> list[IoAsset]:
    from .ue_assets import pick_text_assets
    out = []
    for t in find_tocs(paks):
        try:
            toc = read_toc(t)
        except (OSError, IoStoreError, struct.error, IndexError, UnicodeDecodeError):
            continue
        if toc.encrypted:
            continue
        out += [IoAsset(toc, e) for e in pick_text_assets(toc.entries, limit, ext=".uasset")]
    return out
