"""Đọc/ghi gói .pak của Unreal Engine (UE4/UE5) ngay trong app, không cần công cụ ngoài.

- Đọc: pak phiên bản 3-12, index không mã hóa (kể cả index kiểu UE5: encoded entries + full directory index).
  Giải nén: không nén, Zlib, Gzip; Oodle khi tìm được thư viện oo2core_*.dll trong thư mục game.
- Ghi: tạo một gói vá riêng `zz_GameVietsub_P.pak` (định dạng v3, không nén) chứa các file .locres đã dịch.
  Game nạp gói có hậu tố _P sau cùng nên bản dịch đè lên bản gốc; gỡ gói này là về như cũ.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MAGIC = 0x5A6F12E1
PATCH_NAME = "zz_GameVietsub_P.pak"


class PakError(Exception):
    pass


def _fstring(f) -> str:
    (n,) = struct.unpack("<i", f.read(4))
    if n == 0:
        return ""
    if n > 0:
        return f.read(n)[:-1].decode("utf-8", "replace")
    return f.read(-n * 2)[:-2].decode("utf-16-le", "replace")


def _fstring_bytes(s: str) -> bytes:
    try:
        b = s.encode("ascii") + b"\0"
        return struct.pack("<i", len(b)) + b
    except UnicodeEncodeError:
        b = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(b) // 2)) + b


@dataclass
class PakFileEntry:
    path: str            # đường dẫn đầy đủ (đã ghép mount point)
    offset: int
    size: int            # kích thước trên đĩa (đã nén)
    uncompressed: int
    method: int          # 0 = không nén, khác 0 = chỉ số vào bảng tên kiểu nén (bắt đầu từ 1)
    blocks: list[tuple[int, int]]
    block_size: int
    encrypted: bool


@dataclass
class PakInfo:
    path: Path
    version: int
    mount: str
    methods: list[str]
    entries: list[PakFileEntry]
    encrypted_index: bool


# ------------------------------------------------------------------ đọc

def _footer(path: Path):
    size = path.stat().st_size
    with path.open("rb") as f:
        f.seek(max(0, size - 400))
        tail = f.read()
    i = tail.rfind(struct.pack("<I", MAGIC))
    if i < 0:
        raise PakError("không phải gói .pak của Unreal")
    version = struct.unpack_from("<I", tail, i + 4)[0]
    index_off, index_size = struct.unpack_from("<qq", tail, i + 8)
    encrypted = version >= 4 and tail[i - 1] == 1
    methods = []
    if version >= 8:
        j = i + 44 + (1 if version == 9 else 0)
        for k in range(5):
            name = tail[j + 32 * k:j + 32 * (k + 1)].split(b"\0", 1)[0]
            if name:
                methods.append(name.decode("ascii", "replace"))
    return version, index_off, index_size, encrypted, methods


def is_unreal_pak(path: Path) -> bool:
    try:
        _footer(path)
        return True
    except (PakError, OSError, struct.error):
        return False


def _read_entry_legacy(f, version: int) -> PakFileEntry:
    off, size, unc = struct.unpack("<qqq", f.read(24))
    if version >= 8:
        method = struct.unpack("<I", f.read(4))[0] if version > 8 else f.read(1)[0]
    else:
        method = struct.unpack("<i", f.read(4))[0]
    if version <= 1:
        f.read(8)  # timestamp
    f.read(20)  # sha1
    blocks = []
    if version >= 3:
        if method != 0:
            (n,) = struct.unpack("<i", f.read(4))
            blocks = [struct.unpack("<qq", f.read(16)) for _ in range(n)]
        enc = f.read(1)[0] & 1
        (bs,) = struct.unpack("<I", f.read(4))
    else:
        enc, bs = 0, 0
    return PakFileEntry("", off, size, unc, method, blocks, bs, bool(enc))


def _decode_entry(data: bytes, pos: int) -> PakFileEntry:
    (v,) = struct.unpack_from("<I", data, pos)
    pos += 4
    method = (v >> 23) & 0x3F
    if (v & 0x3F) == 0x3F:
        (bs,) = struct.unpack_from("<I", data, pos)
        pos += 4
    else:
        bs = (v & 0x3F) << 11

    def num(flag):
        nonlocal pos
        if v & flag:
            (x,) = struct.unpack_from("<I", data, pos); pos += 4
        else:
            (x,) = struct.unpack_from("<Q", data, pos); pos += 8
        return x

    off = num(1 << 31)
    unc = num(1 << 30)
    size = num(1 << 29) if method else unc
    enc = bool(v & (1 << 22))
    nblocks = (v >> 6) & 0xFFFF
    blocks = []
    if nblocks:
        header = 8 + 8 + 8 + 4 + 20 + 4 + 16 * nblocks + 1 + 4
        start = header
        if nblocks == 1 and not enc:
            blocks = [(start, start + size)]
        else:
            for _ in range(nblocks):
                (bsz,) = struct.unpack_from("<I", data, pos); pos += 4
                end = start + bsz
                blocks.append((start, end))
                start = end + ((16 - bsz % 16) % 16 if enc else 0)
    return PakFileEntry("", off, size, unc, method, blocks, bs, enc)


def read_index(path: Path) -> PakInfo:
    version, ioff, isize, encrypted, methods = _footer(path)
    if encrypted:
        return PakInfo(path, version, "", methods, [], True)
    with path.open("rb") as fh:
        fh.seek(ioff)
        f = io.BytesIO(fh.read(isize))
        mount = _fstring(f)
        (count,) = struct.unpack("<i", f.read(4))
        entries: list[PakFileEntry] = []
        if version < 10:
            for _ in range(count):
                name = _fstring(f)
                e = _read_entry_legacy(f, version)
                e.path = mount + name
                entries.append(e)
            return PakInfo(path, version, mount, methods, entries, False)
        f.read(8)  # path hash seed
        if struct.unpack("<i", f.read(4))[0]:
            f.read(8 + 8 + 20)
        if not struct.unpack("<i", f.read(4))[0]:
            raise PakError("gói không có full directory index")
        dir_off, dir_size = struct.unpack("<qq", f.read(16))
        f.read(20)
        (enc_size,) = struct.unpack("<i", f.read(4))
        encoded = f.read(enc_size)
        (nfiles,) = struct.unpack("<i", f.read(4))
        plain = [_read_entry_legacy(f, version) for _ in range(nfiles)]
        fh.seek(dir_off)
        d = io.BytesIO(fh.read(dir_size))
    (ndirs,) = struct.unpack("<i", d.read(4))
    for _ in range(ndirs):
        dname = _fstring(d)
        (nf,) = struct.unpack("<i", d.read(4))
        for _ in range(nf):
            fname = _fstring(d)
            (loc,) = struct.unpack("<i", d.read(4))
            if loc >= 0:
                e = _decode_entry(encoded, loc)
            else:
                src = plain[-loc - 1]
                e = PakFileEntry("", src.offset, src.size, src.uncompressed, src.method, list(src.blocks),
                                 src.block_size, src.encrypted)
            e.path = mount + (dname if dname != "/" else "") + fname
            entries.append(e)
    return PakInfo(path, version, mount, methods, entries, False)


# ------------------------------------------------------------------ giải nén

_oodle = None
oodle_source: Path | None = None   # thư viện Oodle đang dùng (để báo cho người dùng)


def oodle_candidates(game_root: Path | None) -> list[Path]:
    """Thư viện Oodle (oo2core_N_win64.dll) có trong game này hoặc trong các game khác đã cài.
    Oodle tương thích ngược, nên bản mới (số N lớn) giải được dữ liệu của bản cũ."""
    roots: list[Path] = []
    if game_root:
        roots.append(game_root)
    try:
        from ..config import load_settings
        from ..steam import find_steam_root, library_folders
        s = load_settings()
        sr = find_steam_root(s.custom_steam_path)
        libs = library_folders(sr) if sr else []
        libs += [Path(p) for p in s.extra_library_paths]
        for lib in libs:
            common = lib / "steamapps" / "common" if (lib / "steamapps").is_dir() else lib
            if common.is_dir():
                roots += [d for d in common.iterdir() if d.is_dir()]
    except Exception:
        pass
    found = []
    for r in roots:
        try:
            found += list(r.glob("oo2core_*win64.dll")) + list(r.glob("*/oo2core_*win64.dll"))
        except OSError:
            continue
    if game_root:
        try:
            found += list(game_root.rglob("oo2core_*win64.dll"))
        except OSError:
            pass

    def ver(p: Path) -> int:
        try:
            return int(p.stem.split("_")[1])
        except (IndexError, ValueError):
            return 0
    return sorted(set(found), key=ver, reverse=True)


def _find_oodle(game_root: Path | None):
    global _oodle, oodle_source
    if _oodle is not None:
        return _oodle or None
    _oodle = False
    for dll in oodle_candidates(game_root):
        try:
            lib = ctypes.WinDLL(str(dll))
            fn = lib.OodleLZ_Decompress
            fn.restype = ctypes.c_ssize_t
            fn.argtypes = [ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_ssize_t] + \
                          [ctypes.c_int] * 3 + [ctypes.c_void_p] * 2 + [ctypes.c_void_p] * 2 + \
                          [ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int]
            _oodle, oodle_source = fn, dll
            break
        except (OSError, AttributeError):
            continue
    return _oodle or None


def _decompress(name: str, data: bytes, size: int, game_root: Path | None) -> bytes:
    n = name.lower()
    if n == "zlib":
        return zlib.decompress(data)
    if n == "gzip":
        return zlib.decompress(data, 31)
    if n == "oodle":
        fn = _find_oodle(game_root)
        if not fn:
            raise PakError("file nén Oodle: game không kèm thư viện oo2core nên chưa giải nén được")
        out = ctypes.create_string_buffer(size)
        got = fn(data, len(data), out, size, 1, 0, 0, None, 0, None, None, None, 0, 3)
        if got != size:
            raise PakError("giải nén Oodle thất bại")
        return out.raw
    raise PakError(f"kiểu nén {name} chưa hỗ trợ")


def read_file(info: PakInfo, e: PakFileEntry, game_root: Path | None = None) -> bytes:
    if e.encrypted:
        raise PakError("file trong gói bị mã hóa AES")
    with info.path.open("rb") as f:
        if e.method == 0:
            # trước dữ liệu có một bản sao header của mục; đọc nó để biết dài bao nhiêu
            f.seek(e.offset)
            head = io.BytesIO(f.read(256))
            _read_entry_legacy(head, info.version)
            f.seek(e.offset + head.tell())
            return f.read(e.size)
        name = info.methods[e.method - 1] if 0 < e.method <= len(info.methods) else \
            {1: "zlib", 2: "gzip", 4: "oodle"}.get(e.method, str(e.method))
        rel = info.version >= 5
        out = bytearray()
        remaining = e.uncompressed
        for start, end in e.blocks:
            f.seek((e.offset + start) if rel else start)
            chunk = f.read(end - start)
            want = min(e.block_size or remaining, remaining)
            out += _decompress(name, chunk, want, game_root)
            remaining -= want
        return bytes(out)


# ------------------------------------------------------------------ ghi gói vá

def write_patch_pak(out: Path, files: dict[str, bytes], mount: str = "../../../") -> None:
    """Gói .pak v3 không nén. files: đường dẫn đầy đủ (bắt đầu bằng mount point) -> nội dung."""
    body = bytearray()
    index = bytearray(_fstring_bytes(mount) + struct.pack("<i", len(files)))
    for full, data in files.items():
        rel = full[len(mount):] if full.startswith(mount) else full
        sha = hashlib.sha1(data).digest()
        entry = struct.pack("<qqqi", len(body), len(data), len(data), 0) + sha + b"\0" + struct.pack("<I", 0)
        index += _fstring_bytes(rel) + entry
        body += entry + data
    footer = struct.pack("<IIqq", MAGIC, 3, len(body), len(index)) + hashlib.sha1(index).digest()
    out.write_bytes(bytes(body + index + footer))


def write_empty_pak(out: Path, mount: str = "../../../") -> None:
    """Gói .pak v11 rỗng: chỉ để game gắn container IoStore cùng tên (.utoc/.ucas) đi kèm."""
    base = _fstring_bytes(mount) + struct.pack("<iQ", 0, 0)
    path_index, dir_index = b"\0" * 8, b"\0" * 4
    size = len(base) + 4 + 16 + 20 + 4 + 16 + 20 + 4 + 4
    index = base
    index += struct.pack("<Iqq", 1, size, len(path_index)) + hashlib.sha1(path_index).digest()
    index += struct.pack("<Iqq", 1, size + len(path_index), len(dir_index)) + hashlib.sha1(dir_index).digest()
    index += struct.pack("<iI", 0, 0)
    assert len(index) == size
    footer = b"\0" * 17 + struct.pack("<IIqq", MAGIC, 11, 0, len(index)) + hashlib.sha1(index).digest()
    footer += b"\0" * 160
    out.write_bytes(index + path_index + dir_index + footer)


def read_patch_pak(path: Path) -> dict[str, bytes]:
    info = read_index(path)
    return {e.path: read_file(info, e) for e in info.entries}


# ------------------------------------------------------------------ tìm .locres tiếng Anh trong các gói

def _pak_priority(p: Path) -> tuple:
    stem = p.stem.lower()
    return (stem.endswith("_p"), stem)


def is_game_locres(path: str) -> bool:
    """File .locres tiếng Anh của game (bỏ chữ của Engine: chủ yếu là chữ của trình biên tập)."""
    low = path.lower().replace("\\", "/")
    if not low.endswith(".locres") or "/engine/" in low.split("content/localization")[0] + "/":
        return False
    parts = low.split("/")
    return len(parts) >= 2 and parts[-2] in ("en", "en-us", "en_us")


@dataclass
class LocresSource:
    pak: Path
    entry: PakFileEntry
    info: PakInfo


def find_english_locres(paks: list[Path], game_root: Path) -> tuple[dict[str, LocresSource], list[str]]:
    """Trả về (đường dẫn .locres -> nguồn ở gói ưu tiên cao nhất, ghi chú). Bỏ qua gói vá của chính app."""
    found: dict[str, LocresSource] = {}
    notes = []
    encrypted = 0
    for p in sorted(paks, key=_pak_priority):
        if p.name == PATCH_NAME:
            continue
        try:
            info = read_index(p)
        except (PakError, OSError, struct.error, ValueError):
            continue
        if info.encrypted_index:
            encrypted += 1
            continue
        for e in info.entries:
            if is_game_locres(e.path):
                found[e.path] = LocresSource(p, e, info)
    if encrypted:
        notes.append(f"{encrypted} gói .pak bị mã hóa AES (cần khóa của game).")
    return found, notes


def find_text_assets(paks: list[Path]) -> list[LocresSource]:
    """Asset (.uexp) có thể chứa FText: DataTable, StringTable, Blueprint giao diện... (xem ue_assets.py)."""
    from .ue_assets import pick_text_assets
    out: dict[str, LocresSource] = {}
    for p in sorted(paks, key=_pak_priority):
        if p.name == PATCH_NAME:
            continue
        try:
            info = read_index(p)
        except (PakError, OSError, struct.error, ValueError):
            continue
        if info.encrypted_index:
            continue
        for e in pick_text_assets(info.entries):
            out[e.path] = LocresSource(p, e, info)
    return list(out.values())


def _placeholder(text: str) -> bool:
    """Chữ mẫu trong trình thiết kế giao diện (WWWW, XXXX, aaaa) chứ không phải chữ thật."""
    letters = {c for c in text if c.isalpha()}
    return len(letters) <= 1 and len(text.strip()) >= 3


class UnrealPakHandler:
    """Đọc .locres tiếng Anh và FText trong asset từ các gói .pak gốc; ghi bản dịch vào gói vá zz_GameVietsub_P.pak."""
    name = "unreal-pak"

    def __init__(self, sources: dict[str, LocresSource], game_root: Path, assets: list[LocresSource] | None = None):
        self.sources = sources
        self.assets = assets or []
        self.game_root = game_root
        self.notes: list[str] = []
        self._scan = None
        self._io_src: dict = {}                       # đường dẫn package IoStore -> IoAsset (để ghi bảng chữ)

    def _read_asset(self, src) -> bytes:
        if hasattr(src, "read"):                      # package trong IoStore (.ucas)
            return src.read(self.game_root)
        return read_file(src.info, src.entry, self.game_root)

    def _scan_assets(self):
        """FText "Base" (ghi được qua Game.locres) và hàng đa ngôn ngữ trong asset tự làm (chỉ đọc)."""
        if self._scan is not None:
            return self._scan
        from .ue_assets import is_english, plausible_ftext, scan_ftexts, scan_lang_rows
        ftexts: dict[tuple[str, str], str] = {}
        rows: list[tuple[str, int, str, str]] = []
        for src in self.assets:
            try:
                data = self._read_asset(src)
            except Exception:
                continue
            io = hasattr(src, "read")
            for ns, key, text in scan_ftexts(data):
                if is_english(text) and (not io or plausible_ftext(ns, key)) and not _placeholder(text):
                    ftexts[(ns, key)] = text
            if io:
                found = scan_lang_rows(data)
                if found:
                    self._io_src[src.entry.path] = src
                rows += [(src.entry.path, off, key, text) for off, key, text in found]
        self._scan = (ftexts, rows)
        return self._scan

    def _ftexts(self) -> dict[tuple[str, str], str]:
        return self._scan_assets()[0]

    def _load(self, src: LocresSource):
        from .unreal import Locres
        return Locres.load(read_file(src.info, src.entry, self.game_root))

    def extract(self, path: Path):
        from ..lang import VI_NOTE, looks_vietnamese
        from .base import TextUnit, is_translatable
        units = []
        for vpath, src in self.sources.items():
            loc = self._load(src)
            texts = [e.text for ns in loc.namespaces for e in ns.entries]
            if looks_vietnamese("\n".join(texts)) and VI_NOTE not in self.notes:
                self.notes.append(VI_NOTE + f" (gói {src.pak.name})")
            for ns in loc.namespaces:
                for e in ns.entries:
                    if is_translatable(e.text):
                        units.append(TextUnit(file=path, key=f"{vpath}|{ns.name}/{e.key}", source=e.text,
                                              context=ns.name or ""))
        have = {(ns.name, e.key) for vpath, src in self.sources.items() for ns in self._load(src).namespaces
                for e in ns.entries} if self.assets else set()
        n = 0
        for (ns, key), text in self._ftexts().items():
            if (ns, key) not in have and is_translatable(text):
                units.append(TextUnit(file=path, key=f"ftext|{ns}|{key}", source=text, context=f"{ns} / {key}"))
                n += 1
        if n:
            self.notes.append(f"Đọc {n:,} câu nằm trong DataTable/asset của game (FText); bản dịch ghi vào Game.locres.")
        rows = self._scan_assets()[1]
        for pkg, off, key, text in rows:
            if is_translatable(text):
                units.append(TextUnit(file=path, key=f"row|{pkg}|{off}", source=text,
                                      context=key or pkg.rsplit("/", 1)[-1]))
        if rows:
            self.notes.append(f"Đọc {len(rows):,} câu trong bảng chữ đa ngôn ngữ tự làm của game (IoStore); "
                              f"bản dịch thay ô tiếng Anh, ghi vào container vá {Path(PATCH_NAME).stem}.utoc/.ucas.")
        if oodle_source:
            self.notes.append(f"Giải nén Oodle bằng thư viện {oodle_source.name} có sẵn trong {oodle_source.parent.name}.")
        return units

    def write(self, path: Path, units, translations) -> bool:
        files = {}
        for vpath, src in self.sources.items():
            loc = self._load(src)
            changed = False
            for ns in loc.namespaces:
                for e in ns.entries:
                    if e.text in translations and translations[e.text] != e.text:
                        e.text = translations[e.text]
                        changed = True
            if changed:
                files[vpath] = loc.dump()
        if self.assets:
            self._write_ftexts(files, translations)
        packages, headers = self._write_rows(translations)
        mount = "../../../"
        utoc = path.with_suffix(".utoc")
        if packages:
            from .ue_iostore import write_container
            write_container(utoc, packages, headers, mount)
        else:
            for x in self.extra_outputs(path):         # container cũ của lần ghi trước: bỏ
                x.unlink(missing_ok=True)
        if not files and not packages:
            return False
        if files:
            write_patch_pak(path, files, mount)
        else:
            write_empty_pak(path, mount)               # game gắn .utoc/.ucas cùng tên qua gói .pak này
        return True

    def extra_outputs(self, path: Path) -> list[Path]:
        return [path.with_suffix(".utoc"), path.with_suffix(".ucas")] if self.assets else []

    def _write_rows(self, translations) -> tuple[list, list]:
        """Bảng chữ đa ngôn ngữ trong package IoStore: thay ô tiếng Anh bằng bản dịch, giữ nguyên mã chunk."""
        from .ue_iostore import container_header, patch_zen_strings, pick_filler, read_chunk
        edits: dict[str, dict[int, str]] = {}
        for pkg, off, _key, text in self._scan_assets()[1]:
            t = translations.get(text)
            if t and t != text:
                edits.setdefault(pkg, {})[off] = t
        packages, headers, seen = [], [], set()
        for pkg, ed in edits.items():
            src = self._io_src[pkg]
            data = patch_zen_strings(src.read(self.game_root), ed)
            packages.append((pkg, src.toc.ids[src.entry.index], data))
            if id(src.toc) not in seen:
                seen.add(id(src.toc))
                hdr = container_header(src.toc, self.game_root)
                if hdr is not None:
                    headers.append(hdr)
        if packages and not headers:
            raise PakError("container gốc không có container header")
        if packages:
            src = self._io_src[packages[0][0]]
            extra = pick_filler(src.toc, [p for p, _, _ in packages])
            if extra is not None:                      # gói một thư mục bị game bỏ qua (xem pick_filler)
                packages.append((extra.path, src.toc.ids[extra.index],
                                 read_chunk(src.toc, extra.index, self.game_root)))
        return packages, headers

    def _write_ftexts(self, files: dict[str, bytes], translations) -> None:
        """FText không sửa trong asset mà thêm vào Game.locres (văn hóa en): Unreal tra theo namespace + key
        và chỉ dùng bản dịch khi mã băm câu gốc khớp, nên câu game đổi sau này tự quay về tiếng Anh."""
        from .unreal import LocEntry, Locres, LocNamespace
        from .ue_assets import locres_path, source_hash
        src_of = self._ftexts()
        todo = {k: translations[t] for k, t in src_of.items() if t in translations and translations[t] != t}
        if not todo:
            return
        target = locres_path(self.assets[0].entry.path)
        if target in files:
            loc = Locres.load(files[target])
        elif target in self.sources:
            loc = self._load(self.sources[target])
        else:
            loc = Locres(1, [])
        loc.version = 1                       # bản 1 không cần mã băm key; game tự tính lại khi nạp
        spaces = {ns.name: ns for ns in loc.namespaces}
        for (ns, key), text in todo.items():
            space = spaces.get(ns)
            if space is None:
                space = spaces[ns] = LocNamespace(ns, 0)
                loc.namespaces.append(space)
            space.entries = [e for e in space.entries if e.key != key]
            space.entries.append(LocEntry(key, 0, source_hash(src_of[(ns, key)]), text))
        files[target] = loc.dump()
