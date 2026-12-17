"""IoStore của Unreal Engine 5 (.utoc + .ucas). Package (.uasset/.umap) nằm trong .ucas dạng khối nén
(Oodle/Zlib); .utoc chứa bảng chunk, bảng khối nén và cây thư mục (tên file -> chỉ số chunk).

Đọc: quét FText và bảng chữ đa ngôn ngữ trong package. Ghi (`write_container`): một container vá riêng, không nén,
chứa các package đã sửa với đúng mã chunk của game; game nạp container có hậu tố _P sau container gốc nên bản
sửa được dùng thay. Container cần: mã băm chunk BLAKE3 (20 byte), mã container = CityHash64 tên, và chunk
"container header" (danh sách package + mục lưu trữ chép từ container gốc). Đã đối chiếu từng byte với gói Việt
hóa cộng đồng của một game UE5 (xem tests/test_ue_iostore_write.py).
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
    ids: list = field(default_factory=list)          # mã chunk 12 byte theo chỉ số chunk
    container_id: int = 0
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
    toc.container_id, = struct.unpack_from("<Q", b, 56)
    p = hsize
    toc.ids = [b[p + 12 * i:p + 12 * i + 12] for i in range(count)]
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


# ------------------------------------------------------------------ ghi
CHUNK_EXPORT_BUNDLE, CHUNK_CONTAINER_HEADER = 1, 6
HEADER_MAGIC = 0x496F436E                          # "nCoI"


def _fstring_utf8(s: str) -> bytes:
    try:
        e = s.encode("ascii") + b"\0"
        return struct.pack("<i", len(e)) + e
    except UnicodeEncodeError:
        e = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(e) // 2)) + e


def fstring_size(data: bytes, off: int) -> int:
    (n,) = struct.unpack_from("<i", data, off)
    return 4 + (n if n >= 0 else -2 * n)


def patch_zen_strings(pkg: bytes, edits: dict[int, str]) -> bytes:
    """Thay FString tại các vị trí (trong package zen) và sửa kích thước export chứa nó trong export map.
    Thuộc tính unversioned không có trường kích thước, nên chỉ cần sửa CookedSerialSize/Offset."""
    hsize, = struct.unpack_from("<I", pkg, 4)
    emap, ebundle = struct.unpack_from("<ii", pkg, 0x20)
    nexp = (ebundle - emap) // 72
    # dữ liệu export nằm sau header theo thứ tự lệnh "serialize" trong export bundle
    order = []
    p = ebundle
    while len(order) < nexp and p + 8 <= hsize:
        idx, cmd = struct.unpack_from("<II", pkg, p)
        if cmd == 1 and idx < nexp:
            order.append(idx)
        p += 8
    if sorted(order) != list(range(nexp)):
        order = list(range(nexp))
    spans, pos = [], hsize
    for i in order:
        size, = struct.unpack_from("<Q", pkg, emap + 72 * i + 8)
        spans.append((i, pos, pos + size))
        pos += size
    tag = pkg[pos:] == b"\xc1\x83\x2a\x9e"            # dữ liệu export kết thúc bằng PACKAGE_FILE_TAG
    if pos != len(pkg) and not tag:
        raise IoStoreError("kích thước export không khớp package")
    out = bytearray(pkg)
    delta = {i: 0 for i in range(nexp)}
    for off in sorted(edits, reverse=True):
        old = fstring_size(pkg, off)
        if off < hsize or off + old > pos:
            raise IoStoreError("vị trí chữ nằm ngoài dữ liệu export")
        new = _fstring_utf8(edits[off])
        out[off:off + old] = new
        exp = next(i for i, a, b in spans if a <= off < b)
        delta[exp] += len(new) - old
    # CookedSerialOffset là vị trí trong file .uasset+.uexp gốc (game đọc dữ liệu zen tuần tự theo kích thước):
    # export nằm sau export bị sửa (theo vị trí đó) dời theo phần chênh lệch
    offs = {i: struct.unpack_from("<Q", pkg, emap + 72 * i)[0] for i in range(nexp)}
    for i in range(nexp):
        e = emap + 72 * i
        so, sz = struct.unpack_from("<QQ", out, e)
        shift = sum(delta[j] for j in range(nexp) if offs[j] < offs[i])
        struct.pack_into("<QQ", out, e, so + shift, sz + delta[i])
    return bytes(out)


def container_header(toc: Toc, game_root: Path | None = None) -> bytes | None:
    for i, cid in enumerate(toc.ids):
        if cid[11] == CHUNK_CONTAINER_HEADER:
            return read_chunk(toc, i, game_root)
    return None


def _store_entries(hdr: bytes) -> tuple[int, dict[bytes, bytes], bytes]:
    """-> (phiên bản, {mã package 8 byte: mục lưu trữ đã tách khỏi bộ đệm}, phần đuôi)."""
    magic, ver = struct.unpack_from("<II", hdr, 0)
    if magic != HEADER_MAGIC:
        raise IoStoreError("container header lạ")
    n, = struct.unpack_from("<I", hdr, 16)
    ids = [hdr[20 + 8 * i:28 + 8 * i] for i in range(n)]
    p = 20 + 8 * n
    size, = struct.unpack_from("<I", hdr, p)
    buf = hdr[p + 4:p + 4 + size]
    tail = hdr[p + 4 + size:]
    if size < 16 * n:
        raise IoStoreError("container header lạ (mục lưu trữ)")
    out = {}
    for i, pid in enumerate(ids):
        e = 16 * i
        parts = []
        for k, width in ((0, 8), (8, 20)):              # package được import (8 byte), mã shader map (20 byte)
            num, rel = struct.unpack_from("<II", buf, e + k)
            start = e + k + rel
            parts.append((num, buf[start:start + num * width] if num else b""))
        out[pid] = parts
    return ver, out, tail


def build_container_header(src_hdrs: list[bytes], container_id: int, package_ids: list[bytes]) -> bytes:
    """Container header mới cho các package vá: mục lưu trữ chép từ container header gốc chứa package đó."""
    entries: dict = {}
    for h in reversed(src_hdrs):
        ver, e, tail = _store_entries(h)
        entries.update(e)
    src_hdr = src_hdrs[0]
    ver, _, tail = _store_entries(src_hdr)
    package_ids = sorted(package_ids, key=lambda x: struct.unpack("<Q", x)[0])   # như UnrealPak: tăng dần
    if len(tail) != 40 or struct.unpack_from("<Q", tail, 20)[0] != len(src_hdr) - 4:
        raise IoStoreError("phiên bản container header chưa hỗ trợ")
    n = len(package_ids)
    head = bytearray(16 * n)
    data = bytearray()
    for i, pid in enumerate(package_ids):
        parts = entries.get(pid, [(0, b""), (0, b"")])
        for k, (num, raw) in zip((0, 8), parts):
            field_pos = 16 * i + k
            rel = 16 * n + len(data) - field_pos if num else 0
            struct.pack_into("<II", head, field_pos, num, rel)
            data += raw
    store = bytes(head + data)
    out = bytearray(struct.pack("<IIQI", HEADER_MAGIC, ver, container_id, n))
    for pid in package_ids:
        out += pid
    out += struct.pack("<I", len(store)) + store
    out += tail
    struct.pack_into("<Q", out, len(out) - 20, len(out) - 4)
    return bytes(out)


def _dir_index_bytes(mount: str, files: list[tuple[str, int]]) -> bytes:
    """Cây thư mục .utoc: thư mục con và file mới nối vào cuối danh sách (như gói UE5 mẫu)."""
    NONE = 0xFFFFFFFF
    dirs = [[NONE, NONE, NONE, NONE]]                    # name, first child, next sibling, first file
    fent: list[list[int]] = []
    strings: list[str] = []
    sidx: dict[str, int] = {}

    def sid(x: str) -> int:
        if x not in sidx:
            sidx[x] = len(strings)
            strings.append(x)
        return sidx[x]

    last_file: dict[int, int] = {}
    for path, chunk in files:
        rel = path[len(mount):] if path.startswith(mount) else path
        *parts, fname = rel.split("/")
        d = 0
        for part in parts:
            c, prev = dirs[d][1], NONE
            while c != NONE and strings[dirs[c][0]] != part:
                c, prev = dirs[c][2], c
            if c == NONE:
                c = len(dirs)
                dirs.append([sid(part), NONE, NONE, NONE])
                if prev == NONE:
                    dirs[d][1] = c
                else:
                    dirs[prev][2] = c
            d = c
        fent.append([sid(fname), NONE, chunk])
        k = len(fent) - 1
        if d in last_file:
            fent[last_file[d]][1] = k
        else:
            dirs[d][3] = k
        last_file[d] = k
    out = bytearray(_fstring_utf8(mount))
    out += struct.pack("<i", len(dirs)) + b"".join(struct.pack("<4I", *x) for x in dirs)
    out += struct.pack("<i", len(fent)) + b"".join(struct.pack("<3I", *x) for x in fent)
    out += struct.pack("<i", len(strings)) + b"".join(_fstring_utf8(x) for x in strings)
    return bytes(out)


def pick_filler(toc: Toc, paths: list[str]) -> IoEntry | None:
    """Package phụ khi mọi package vá nằm chung một thư mục.

    Kiểm chứng trong game (UE5.x, PUKEY): container mod chỉ chứa file của đúng một thư mục bị game bỏ qua hoàn
    toàn; thêm bất kỳ package nguyên bản nào ở thư mục khác (kể cả Engine/…/Master.uasset 301 byte) là game nhận.
    Chọn package export bundle nhỏ nhất ngoài thư mục đó; nội dung chép nguyên nên không đổi gì trong game.
    """
    dirs = {x.rsplit("/", 1)[0] for x in paths}
    if len(dirs) != 1:
        return None
    best = None
    for e in toc.entries:
        if not e.path.endswith(".uasset") or e.path.rsplit("/", 1)[0] in dirs:
            continue
        if toc.ids[e.index][11] != CHUNK_EXPORT_BUNDLE:
            continue
        if best is None or toc.offlen[e.index][1] < toc.offlen[best.index][1]:
            best = e
    return best


def write_container(utoc: Path, packages: list[tuple[str, bytes, bytes]], src_headers: list[bytes],
                    mount: str = "../../../", block_size: int = 0x10000) -> None:
    """Ghi utoc + ucas (không nén). packages: [(đường dẫn đầy đủ, mã chunk 12 byte của game, dữ liệu)]."""
    from .ue_hash import blake3, ue_name_hash
    cid = ue_name_hash(utoc.stem)
    hdr = build_container_header(src_headers, cid, [c[:8] for _, c, _ in packages])
    chunks = [(c, d) for _, c, d in packages] + [(struct.pack("<Q", cid) + b"\0\0\0" + bytes([CHUNK_CONTAINER_HEADER]), hdr)]
    ucas = bytearray()
    offlen, blocks = [], []
    voff = 0
    for _, d in chunks:
        offlen.append((voff, len(d)))
        for i in range(0, max(len(d), 1), block_size):
            part = d[i:i + block_size]
            if not part:
                break
            blocks.append((len(ucas), len(part)))
            ucas += part
        voff += -(-len(d) // block_size) * block_size if d else 0
    dindex = _dir_index_bytes(mount, [(path, i) for i, (path, _, _) in enumerate(packages)])
    head = bytearray(144)
    head[0:16] = MAGIC
    head[16] = 8
    struct.pack_into("<9I", head, 20, 144, len(chunks), len(blocks), 12, 0, 32, block_size, len(dindex), 1)
    struct.pack_into("<Q", head, 56, cid)
    head[80] = F_INDEXED
    struct.pack_into("<IQI", head, 84, 0, (1 << 64) - 1, 0)
    out = bytearray(head)
    for c, _ in chunks:
        out += c
    for off, ln in offlen:
        out += off.to_bytes(5, "big") + ln.to_bytes(5, "big")
    for off, ln in blocks:
        out += off.to_bytes(5, "little") + ln.to_bytes(3, "little") + ln.to_bytes(3, "little") + b"\0"
    out += dindex
    for _, d in chunks:
        out += blake3(d, 20) + b"\0" * 4
    utoc.with_suffix(".ucas").write_bytes(bytes(ucas))
    utoc.write_bytes(bytes(out))
