"""Frostbite (EA: Dead Space 2023 và các game Frostbite đời mới dùng mục lục nhị phân + cas).

Bố cục thư mục: `Data/layout.toc` (DbObject) liệt kê superbundle và `installManifest.installChunks` (mỗi mục có
`persistentIndex` và `name` = thư mục cas, ví dụ `streaminginstall/beyonddefaultinstallpackage`); mỗi superbundle là
một file `Data/<nền tảng>/<tên>.toc`; dữ liệu nằm trong `Data/<nền tảng>/<install chunk>/cas_NN.cas`
(`Patch/...` khi cờ isPatch bật).

Mục lục `.toc`: 4 byte `00 D1 CE 01` (ký số) hoặc `00 D1 CE 00`, chữ ký, nội dung bắt đầu ở 0x22C (big-endian):
    u32 × 15: [0] bảng băm bundle, [1] bảng bundle, [2] số bundle, [3..7] bảng chunk, [5] số chunk, [8] dữ liệu tên,
              [11] cờ, [12] số u32 dữ liệu tên, [13] số nút cây Huffman, [14] vị trí cây (vị trí tính từ 0x22C)
    bảng bundle: mỗi mục u32 vị trí bit của tên, u32 cỡ (cờ 0x40000000 = bundle nằm ngay trong toc), u64 vị trí
    tên bundle: mã Huffman (cây gồm cặp nút; giá trị có bit cao = lá, mã ký tự = NOT giá trị; ký tự 0 = hết tên),
    đọc bit từ thấp lên trong từng u32.
Bundle trong toc: u32 ×2, u32 vị trí bảng cờ, u32 số mục, u32 vị trí bảng mục, ...; mỗi mục: [cas id 4 byte nếu
    cờ = 1: ?, isPatch, persistentIndex của install chunk, số cas] u32 vị trí, u32 cỡ trong cas.
    Mục 0 là "bản kê" bundle (không nén): u32 BE cỡ, u32 magic, rồi little-endian u32 tổng, ebx, res, chunk, vị trí
    chuỗi (tính từ byte 4), meta; SHA1 × tổng (SHA1 của dữ liệu NÉN), ebx × (tên, cỡ gốc), res × (tên, cỡ gốc),
    kiểu res × u32, meta res × 16 byte, RID × u64, chunk × 24 byte. Các mục sau theo thứ tự ebx, res, chunk.
Dữ liệu trong cas: các khối, mỗi khối u32 BE (cờ << 24 | cỡ gốc), u16 BE kiểu nén (0x0070 không nén, 0x0F70 zstd),
    u16 BE cỡ nén.

Bảng chữ (res `.../localization/...` trong `loctext/<mã>.toc`), little-endian:
    header 0x2C byte (u32 0, u32 phiên bản, u32 băm, u32 số mục, 2 × u32, u32 số câu, 4 × u32)
    số mục × (u32 số thứ tự câu, u32 mã câu, u64 0)
    số câu × (u32 số thứ tự, u32 độ dài kể cả byte 0, UTF-8 kết thúc 0)
Font giao diện: res TTF thô (kiểu 0x063994C5) trong các bundle có "font" ở tên.

Ghi (không thêm/bớt byte trong toc, không đổi cas id): dữ liệu mới (nén zstd) và bản kê bundle mới (cỡ gốc + SHA1
mới) được NỐI vào cuối đúng file cas mục đó đang trỏ tới; toc chỉ đổi vị trí/cỡ. Game không kiểm chữ ký toc (Frosty
Mod Manager cũng sửa toc tại chỗ). Sao lưu: toc chép nguyên, cas sao lưu kiểu "chỉ nối" (khôi phục = cắt về cỡ gốc).
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

TOC_START = 0x22C
INLINE = 0x40000000
FONT_RES = 0x063994C5
BLOCK = 0x10000
VI_TEST = "ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"


# ------------------------------------------------------------------ DbObject (layout.toc)
def _uleb(b: bytes, p: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[p]
        p += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, p


def _db(b: bytes, p: int, typ: int):
    t = typ & 0x1F
    if t in (1, 2):
        n, p = _uleb(b, p)
        end = p + n
        out: list | dict = [] if t == 1 else {}
        while p < end:
            tt = b[p]
            p += 1
            if tt == 0:
                break
            if t == 2:
                k = b.index(0, p)
                name = b[p:k].decode("utf-8", "replace")
                p = k + 1
                v, p = _db(b, p, tt)
                out[name] = v
            else:
                v, p = _db(b, p, tt)
                out.append(v)
        return out, end
    if t == 6:
        return bool(b[p]), p + 1
    if t == 7:
        n, p = _uleb(b, p)
        return b[p:p + n].rstrip(b"\0").decode("utf-8", "replace"), p + n
    if t == 8:
        return struct.unpack_from("<i", b, p)[0], p + 4
    if t == 9:
        return struct.unpack_from("<q", b, p)[0], p + 8
    if t == 0xB:
        return struct.unpack_from("<f", b, p)[0], p + 4
    if t == 0xC:
        return struct.unpack_from("<d", b, p)[0], p + 8
    if t == 0xF:
        return b[p:p + 16], p + 16
    if t == 0x10:
        return b[p:p + 20], p + 20
    if t == 0x13:
        n, p = _uleb(b, p)
        return b[p:p + n], p + n
    raise ValueError(f"DbObject: kiểu {typ:#x} chưa biết")


def read_dbobject(b: bytes):
    p = TOC_START if is_signed(b) else 0
    return _db(b, p + 1, b[p])[0]


def is_signed(b: bytes) -> bool:
    return len(b) >= TOC_START and b[:3] == b"\x00\xd1\xce"


# ------------------------------------------------------------------ thư mục game
def data_dir(root: Path) -> Path | None:
    d = Path(root) / "Data"
    return d if (d / "layout.toc").is_file() else None


class Layout:
    def __init__(self, root: Path):
        self.root = Path(root)
        d = data_dir(root)
        if not d:
            raise ValueError("không thấy Data/layout.toc")
        lay = read_dbobject((d / "layout.toc").read_bytes())
        if not isinstance(lay, dict):
            raise ValueError("layout.toc không hợp lệ")
        man = lay.get("installManifest") or {}
        self.platform = man.get("platform") or "Win32"
        self.chunks: dict[int, str] = {}
        for i, c in enumerate(man.get("installChunks") or []):
            self.chunks[c.get("persistentIndex", i)] = c.get("name", "")

    def cas_path(self, cid: tuple[int, int, int, int]) -> Path:
        base = self.root / ("Patch" if cid[1] else "Data") / self.platform
        return base / self.chunks[cid[2]] / f"cas_{cid[3]:02d}.cas"

    def tocs(self) -> list[Path]:
        d = self.root / "Data" / self.platform
        return sorted(p for p in d.rglob("*.toc") if is_binary_toc(p))


# ------------------------------------------------------------------ mục lục .toc
def is_binary_toc(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            h = f.read(TOC_START + 64)
    except OSError:
        return False
    if not is_signed(h) or len(h) < TOC_START + 60:
        return False
    v = struct.unpack_from(">15I", h, TOC_START)
    return v[0] == 0x3C and v[1] >= 0x3C and v[13] % 2 == 0


@dataclass
class CasRef:
    cid: tuple[int, int, int, int]
    off: int
    size: int
    pos: int              # vị trí cặp (vị trí, cỡ) trong file toc


@dataclass
class Bundle:
    name: str
    size: int
    off: int
    entries: list[CasRef] = field(default_factory=list)


def decode_name(words, tree, bit: int) -> str:
    out = []
    root = len(tree) // 2 - 1
    while True:
        idx = root
        while True:
            d = (words[bit >> 5] >> (bit & 31)) & 1
            bit += 1
            v = tree[idx * 2 + d]
            if v & 0x80000000:
                break
            idx = v
        c = (~v) & 0xFFFFFFFF
        if c == 0:
            return "".join(out)
        out.append(chr(c))


def read_toc(data: bytes) -> list[Bundle]:
    P = TOC_START
    h = struct.unpack_from(">15I", data, P)
    words = struct.unpack_from(f">{h[12]}I", data, P + h[8]) if h[12] else ()
    tree = struct.unpack_from(f">{h[13]}I", data, P + h[14]) if h[13] else ()
    out = []
    for i in range(h[2]):
        so, sz, off = struct.unpack_from(">IIQ", data, P + h[1] + 16 * i)
        b = Bundle(decode_name(words, tree, so) if tree else "", sz, off)
        if sz & INLINE:
            s = P + off
            fo, n, eo = struct.unpack_from(">III", data, s + 8)
            p = s + eo
            cid = None
            for k in range(n):
                if data[s + fo + k] or cid is None:
                    cid = tuple(data[p:p + 4])
                    p += 4
                o, z = struct.unpack_from(">II", data, p)
                b.entries.append(CasRef(cid, o, z, p))
                p += 8
        out.append(b)
    return out


# ------------------------------------------------------------------ cas
def read_cas(path: Path, off: int, size: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(off)
        return f.read(size)


def decompress(raw: bytes) -> bytes:
    out = bytearray()
    p = 0
    while p < len(raw):
        dsz = struct.unpack_from(">I", raw, p)[0] & 0xFFFFFF
        typ, csz = struct.unpack_from(">HH", raw, p + 4)
        p += 8
        if typ & 0xFF != 0x70:
            raise ValueError(f"kiểu khối {typ:#06x} chưa hỗ trợ")
        kind = typ >> 8
        if kind == 0:
            out += raw[p:p + dsz]
            p += dsz
        elif kind == 0x0F:
            from compression import zstd
            d = zstd.decompress(raw[p:p + csz])
            if len(d) != dsz:
                raise ValueError("giải nén zstd lỗi")
            out += d
            p += csz
        else:
            raise ValueError(f"kiểu nén {typ:#06x} chưa hỗ trợ (Oodle?)")
    return bytes(out)


def compress(data: bytes) -> bytes:
    from compression import zstd
    out = bytearray()
    for i in range(0, len(data), BLOCK):
        raw = data[i:i + BLOCK]
        c = zstd.compress(raw, level=9)
        if len(c) <= 0xFFFF:
            out += struct.pack(">IHH", len(raw), 0x0F70, len(c)) + c
        else:                                         # không nén được: khối thô nhỏ hơn (cỡ vừa u16)
            for j in range(0, len(raw), 0x8000):
                r = raw[j:j + 0x8000]
                out += struct.pack(">IHH", len(r), 0x0070, len(r)) + r
    return bytes(out)


# ------------------------------------------------------------------ bản kê bundle
@dataclass
class Manifest:
    raw: bytearray
    ebx: list[tuple[str, int]]
    res: list[tuple[str, int, int, int]]     # tên, cỡ gốc, kiểu, RID
    nchunks: int
    sha_at: int
    ebx_at: int
    res_at: int

    def res_entry(self, i: int) -> int:
        """Số thứ tự mục trong bundle (0 = bản kê) của res thứ i."""
        return 1 + len(self.ebx) + i

    def set_res(self, i: int, size: int, stored: bytes) -> None:
        struct.pack_into("<I", self.raw, self.res_at + 8 * i + 4, size)
        k = len(self.ebx) + i
        self.raw[self.sha_at + 20 * k:self.sha_at + 20 * k + 20] = hashlib.sha1(stored).digest()


def read_manifest(m: bytes) -> Manifest:
    tot, ne, nr, nc, so = struct.unpack_from("<5I", m, 8)
    if ne + nr + nc != tot:
        raise ValueError("bản kê bundle không hợp lệ")
    sha = 36
    p = sha + 20 * tot

    def s(o: int) -> str:
        a = 4 + so + o
        return m[a:m.index(b"\0", a)].decode("utf-8", "replace")
    ebx_at = p
    ebx = []
    for _ in range(ne):
        a, c = struct.unpack_from("<II", m, p)
        ebx.append((s(a), c))
        p += 8
    res_at = p
    names = []
    for _ in range(nr):
        a, c = struct.unpack_from("<II", m, p)
        names.append((s(a), c))
        p += 8
    types = struct.unpack_from(f"<{nr}I", m, p)
    p += 4 * nr + 16 * nr
    rids = struct.unpack_from(f"<{nr}Q", m, p)
    res = [(n, c, t, r) for (n, c), t, r in zip(names, types, rids)]
    return Manifest(bytearray(m), ebx, res, nc, sha, ebx_at, res_at)


# ------------------------------------------------------------------ bảng chữ
@dataclass
class LocTable:
    head: bytes
    entries: list[tuple[int, int, int]]      # số thứ tự câu, mã câu, u64
    strings: list[str]


def parse_loc(b: bytes) -> LocTable:
    if len(b) < 0x2C:
        raise ValueError("bảng chữ quá ngắn")
    h = struct.unpack_from("<11I", b, 0)
    n, m = h[3], h[6]
    p = 0x2C
    if h[0] != 0 or p + 16 * n > len(b):
        raise ValueError("không phải bảng chữ Frostbite")
    ents = [struct.unpack_from("<IIQ", b, p + 16 * i) for i in range(n)]
    p += 16 * n
    strs = []
    for i in range(m):
        k, ln = struct.unpack_from("<II", b, p)
        if k != i or ln == 0 or b[p + 8 + ln - 1] != 0:
            raise ValueError("bảng chữ hỏng")
        strs.append(b[p + 8:p + 7 + ln].decode("utf-8"))
        p += 8 + ln
    if p != len(b) or any(e[0] >= m for e in ents):
        raise ValueError("bảng chữ hỏng")
    return LocTable(b[:0x2C], ents, strs)


def build_loc(t: LocTable) -> bytes:
    out = bytearray(t.head)
    struct.pack_into("<I", out, 12, len(t.entries))
    struct.pack_into("<I", out, 24, len(t.strings))
    for e in t.entries:
        out += struct.pack("<IIQ", *e)
    for i, s in enumerate(t.strings):
        raw = s.encode("utf-8") + b"\0"
        out += struct.pack("<II", i, len(raw)) + raw
    return bytes(out)


def has_vietnamese(strings: list[str]) -> bool:
    return sum(1 for s in strings[:5000] if any(c in VI_TEST for c in s.lower())) > 50


# ------------------------------------------------------------------ đọc res qua toc
@dataclass
class ResRef:
    toc: Path
    bundle: Bundle
    man: Manifest
    index: int                # số thứ tự res trong bản kê

    @property
    def entry(self) -> CasRef:
        return self.bundle.entries[self.man.res_entry(self.index)]


def bundle_manifest(lay: Layout, b: Bundle) -> Manifest | None:
    if not b.entries:
        return None
    e = b.entries[0]
    try:
        return read_manifest(read_cas(lay.cas_path(e.cid), e.off, e.size))
    except (OSError, KeyError, ValueError, struct.error):
        return None


def read_res(lay: Layout, r: ResRef) -> bytes:
    e = r.entry
    return decompress(read_cas(lay.cas_path(e.cid), e.off, e.size))


def loc_tocs(lay: Layout, lang: str = "en") -> list[Path]:
    d = lay.root / "Data" / lay.platform
    return sorted(p for p in d.rglob(f"{lang}.toc") if "text" in p.parent.name.lower() and is_binary_toc(p))


def loc_tables(lay: Layout, toc: Path) -> list[ResRef]:
    out = []
    for b in read_toc(Path(toc).read_bytes()):
        m = bundle_manifest(lay, b)
        if not m:
            continue
        for i, (name, *_rest) in enumerate(m.res):
            if "locali" in name.lower():
                out.append(ResRef(Path(toc), b, m, i))
    return out


def font_res(lay: Layout) -> list[tuple[ResRef, str]]:
    out = []
    for toc in lay.tocs():
        try:
            bundles = read_toc(toc.read_bytes())
        except (OSError, ValueError, struct.error, IndexError):
            continue
        for b in bundles:
            if "font" not in b.name.lower():
                continue
            m = bundle_manifest(lay, b)
            if not m:
                continue
            for i, (name, _size, typ, _rid) in enumerate(m.res):
                if typ == FONT_RES:
                    out.append((ResRef(toc, b, m, i), name))
    return out


# ------------------------------------------------------------------ ghi
def apply_changes(lay: Layout, changes: list[tuple[ResRef, bytes]], backup, log=lambda m: None) -> int:
    """changes: (res, dữ liệu gốc mới). Nối dữ liệu nén + bản kê mới vào cuối cas đang dùng, sửa toc tại chỗ."""
    if not changes:
        return 0
    tocs: dict[Path, bytearray] = {}
    stored: dict[tuple, tuple[int, int, bytes]] = {}  # cùng nguồn (vd. font dùng chung) → cùng chỗ mới
    manifests: dict[tuple[Path, int], tuple[Bundle, Manifest]] = {}
    tails: set[Path] = set()

    def append(cid, data: bytes) -> int:
        path = lay.cas_path(cid)
        if path not in tails:
            backup.backup_tail(path)
            tails.add(path)
        with open(path, "r+b") as f:
            f.seek(0, 2)
            f.write(b"\0" * ((-f.tell()) % 16))
            pos = f.tell()
            f.write(data)
        return pos

    for r, raw in changes:
        if r.toc not in tocs:
            backup.backup(r.toc)
            tocs[r.toc] = bytearray(r.toc.read_bytes())
        e = r.entry
        key = (e.cid, e.off, e.size)
        if key not in stored:
            blob = compress(raw)
            stored[key] = (append(e.cid, blob), len(raw), blob)
        pos, n, blob = stored[key]
        struct.pack_into(">II", tocs[r.toc], e.pos, pos, len(blob))
        r.man.set_res(r.index, n, blob)
        manifests[(r.toc, r.bundle.off)] = (r.bundle, r.man)
    for (toc, _), (b, m) in manifests.items():
        e = b.entries[0]
        pos = append(e.cid, bytes(m.raw))
        struct.pack_into(">II", tocs[toc], e.pos, pos, len(m.raw))
    for toc, d in tocs.items():
        toc.write_bytes(bytes(d))
        backup.record_written(toc)
    for p in tails:
        backup.record_written(p)
    return len(changes)


class FrostbiteHandler(Handler):
    """Đích là `Data/<nền tảng>/loctext/en.toc`; chữ nằm trong res bảng chữ của bundle trong toc đó."""
    name = "frostbite"
    manages_backup = True

    def __init__(self, root: Path):
        self.root = Path(root)
        self.lay = Layout(root)
        self.pending: list[tuple[ResRef, bytes]] = []

    def tables(self, toc: Path) -> list[tuple[ResRef, LocTable]]:
        out = []
        for r in loc_tables(self.lay, toc):
            try:
                out.append((r, parse_loc(read_res(self.lay, r))))
            except (OSError, KeyError, ValueError, struct.error, UnicodeDecodeError):
                continue
        return out

    def extract(self, path: Path) -> list[TextUnit]:
        units = []
        for r, t in self.tables(path):
            ids: dict[int, int] = {}
            for k, sid, _ in t.entries:
                ids.setdefault(k, sid)
            tab = r.man.res[r.index][0].rsplit("/", 1)[-1]
            for i, s in enumerate(t.strings):
                if s.strip() and is_translatable(s) and not s.startswith("ID_"):
                    units.append(TextUnit(Path(path), f"{tab}:{i}", s, context=f"{tab} #{ids.get(i, i)}"))
        return units

    def write(self, path: Path, units, translations) -> bool:
        changed = False
        for r, t in self.tables(path):
            new = [translations.get(s, s) for s in t.strings]
            if new == t.strings:
                continue
            t.strings = new
            self.pending.append((r, build_loc(t)))
            changed = True
        return changed

    def finalize(self, backup, log=lambda m: None) -> int:
        n = apply_changes(self.lay, self.pending, backup, log)
        if n:
            log(f"Frostbite: đã nối {n} bảng chữ vào cas và sửa toc.")
        self.pending.clear()
        return n + self.patch_fonts(backup, log)

    def patch_fonts(self, backup, log=lambda m: None) -> int:
        from . import ttf_vi
        done: dict[tuple, bytes | None] = {}
        changes = []
        for r, name in font_res(self.lay):
            e = r.entry
            key = (e.cid, e.off, e.size)
            if key not in done:
                done[key] = None
                try:
                    data = read_res(self.lay, r)
                except (OSError, KeyError, ValueError):
                    continue
                if not ttf_vi.is_latin_text_font(data) or not ttf_vi.missing(data):
                    continue
                try:
                    new, added, _failed = ttf_vi.add_vietnamese(data)
                except Exception as ex:                # font lạ: bỏ qua, không làm hỏng cả lượt ghi
                    log(f"Font {name.rsplit('/', 1)[-1]}: không thêm được chữ Việt ({ex})")
                    continue
                if added:
                    done[key] = new
                    log(f"Font {name.rsplit('/', 1)[-1]}: thêm {len(added)} chữ tiếng Việt")
            if done[key]:
                changes.append((r, done[key]))
        return apply_changes(self.lay, changes, backup, log)


def is_frostbite(root: Path) -> bool:
    """Game Frostbite đời mới: có Data/layout.toc và mục lục nhị phân ở Data/<nền tảng>/*.toc."""
    d = data_dir(root)
    return bool(d) and any(is_binary_toc(p) for g in ("*/*.toc", "*/*/*.toc") for p in d.glob(g))
