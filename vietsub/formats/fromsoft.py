"""Game FromSoftware (Sekiro, Dark Souls 3...): gói chữ .msgbnd.dcx = DCX (nén zlib) > BND4 > nhiều bảng FMG.
Dark Souls (Remastered) dùng BND3 và FMG phiên bản 1 (vị trí chuỗi 32 bit); game đã giải nén dữ liệu (UXM) đọc
thẳng msg/ENGLISH/*.msgbnd.dcx, app sửa các file này tại chỗ (có sao lưu).

Chữ tiếng Anh gốc nằm trong gói Data*.bdt có mục lục mã hóa RSA: bản này CHƯA đọc được. App hỗ trợ trường hợp
game đã có bản Việt hóa cộng đồng dạng Mod Engine (thư mục mods/msg/engus/*.msgbnd.dcx, game đọc file này thay
file gốc): app dịch nốt những câu bản đó còn để tiếng Anh, và dùng tên riêng của bản đó làm thuật ngữ cho AI.

- Bảng FMG mà người dịch gần như không đụng tới (ví dụ chữ thừa của Dark Souls 3 còn sót trong Sekiro, game
  không dùng) thì bỏ qua để khỏi tốn tiền dịch chữ không bao giờ hiện ra.
- Khi ghi, app dựng lại đúng cấu trúc gói (giữ nguyên tên file, mã câu, bảng băm), chỉ thay chữ.
"""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

_VI = re.compile("[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
_ACCENT = re.compile("[À-ÿĀ-ſƠ-ưẠ-ỹ]")    # chữ Latin có dấu bất kỳ: trong file đã Việt hóa thì là tiếng Việt
# bản Việt hóa thay chữ có dấu bằng ký tự sẵn có trong font gốc (≡ ∵ Я 㜁 ① ...) rồi vẽ lại hình ký tự đó:
# ký tự ngoài bảng Latin kẹp giữa hai chữ Latin trong cùng một từ ("Qu≡ c∵u m∑t") là dấu hiệu
_REMAPPED = re.compile(r"[A-Za-z][^\x00-\x7f\u00a0-\u024f\u2010-\u2027\s]|[^\x00-\x7f\u00a0-\u024f\u2010-\u2027\s][A-Za-z]")
_TAG = re.compile(r"<\?[^>]*\?>")
_NAME_TABLES = ("名",)              # bảng tên: アイテム名, 武器名, NPC名, 地名...
MIN_VI_RATIO = 0.3                  # bảng có ít nhất 30% câu đã dịch thì mới coi là bảng game thật sự dùng


# ------------------------------------------------------------------ DCX (DFLT)
def dcx_read(b: bytes) -> tuple[bytes, bytes]:
    """Trả về (đầu file DCX để ghi lại, dữ liệu đã giải nén)."""
    if b[:4] != b"DCX\0" or b[0x28:0x2C] != b"DFLT":
        raise ValueError("chỉ hỗ trợ DCX nén DFLT (zlib)")
    return b[:0x4C], zlib.decompress(b[0x4C:])


def dcx_write(head: bytes, data: bytes) -> bytes:
    comp = zlib.compress(data, 9)
    h = bytearray(head)
    struct.pack_into(">I", h, 0x1C, len(data))
    struct.pack_into(">I", h, 0x20, len(comp))
    return bytes(h) + comp


# ------------------------------------------------------------------ BND4
_ENTRY = 0x24       # flags(1) pad(3) -1(4) csize(8) usize(8) offset(4) id(4) nameOffset(4)


def bnd4_read(b: bytes) -> list[dict]:
    if b[:4] != b"BND4" or b[8] != 0:
        raise ValueError("không phải BND4 little-endian")
    count = struct.unpack_from("<i", b, 0x0C)[0]
    if struct.unpack_from("<q", b, 0x20)[0] != _ENTRY:
        raise ValueError("kiểu BND4 chưa hỗ trợ")
    out = []
    for i in range(count):
        o = 0x40 + i * _ENTRY
        csize, usize = struct.unpack_from("<qq", b, o + 8)
        doff, fid, noff = struct.unpack_from("<IiI", b, o + 0x18)
        if b[o] & 1 or csize != usize:
            raise ValueError("file nén bên trong BND4 chưa hỗ trợ")
        end = noff
        while b[end:end + 2] != b"\0\0":
            end += 2
        out.append({"id": fid, "name": b[noff:end].decode("utf-16le"), "data": b[doff:doff + csize]})
    return out


# ------------------------------------------------------------------ BND3 (Dark Souls)
def _bnd3_layout(b: bytes) -> tuple[int, int]:
    """-> (cỡ mục, cờ định dạng đã đảo bit). Cờ: 0x02 mã file, 0x04|0x08 tên, 0x10 vị trí 64 bit, 0x20 cỡ gốc."""
    fmt = b[0x0C]
    if not b[0x0E]:                                   # bit big-endian = 0: cờ lưu đảo bit
        fmt = int(f"{fmt:08b}"[::-1], 2)
    if fmt & 0x01 or b[0x0D]:
        raise ValueError("BND3 big-endian chưa hỗ trợ")
    size = 4 + 4 + (8 if fmt & 0x10 else 4) + (4 if fmt & 0x02 else 0) + (4 if fmt & 0x0C else 0) \
        + (4 if fmt & 0x20 else 0)
    return size, fmt


def bnd3_read(b: bytes) -> list[dict]:
    if b[:4] != b"BND3":
        raise ValueError("không phải BND3")
    size, fmt = _bnd3_layout(b)
    out = []
    for i in range(struct.unpack_from("<i", b, 0x10)[0]):
        o = 0x20 + i * size
        flags, csize = b[o], struct.unpack_from("<i", b, o + 4)[0]
        p = o + 8
        doff = struct.unpack_from("<q" if fmt & 0x10 else "<I", b, p)[0]
        p += 8 if fmt & 0x10 else 4
        fid = name = None
        if fmt & 0x02:
            fid = struct.unpack_from("<i", b, p)[0]
            p += 4
        if fmt & 0x0C:
            noff = struct.unpack_from("<I", b, p)[0]
            name = b[noff:b.index(b"\0", noff)].decode("shift_jis", "replace")
            p += 4
        usize = struct.unpack_from("<i", b, p)[0] if fmt & 0x20 else csize
        if flags & 0x01 or csize != usize:
            raise ValueError("file nén bên trong BND3 chưa hỗ trợ")
        out.append({"id": fid, "name": name or "", "data": b[doff:doff + csize]})
    return out


def bnd3_write(orig: bytes, datas: list[bytes]) -> bytes:
    size, fmt = _bnd3_layout(orig)
    count = struct.unpack_from("<i", orig, 0x10)[0]
    assert count == len(datas)
    loc = "<q" if fmt & 0x10 else "<I"
    offs = [struct.unpack_from(loc, orig, 0x20 + i * size + 8)[0] for i in range(count)]
    start = min(offs) if offs else len(orig)
    out = bytearray(orig[:start])
    for i, d in enumerate(datas):
        while len(out) % 16:
            out.append(0)
        o = 0x20 + i * size
        struct.pack_into("<i", out, o + 4, len(d))
        struct.pack_into(loc, out, o + 8, len(out))
        if fmt & 0x20:
            struct.pack_into("<i", out, o + size - 4, len(d))
        out += d
    return bytes(out)


def bnd_read(b: bytes) -> list[dict]:
    return bnd3_read(b) if b[:4] == b"BND3" else bnd4_read(b)


def bnd_write(orig: bytes, datas: list[bytes]) -> bytes:
    return bnd3_write(orig, datas) if orig[:4] == b"BND3" else bnd4_write(orig, datas)


def bnd4_write(orig: bytes, datas: list[bytes]) -> bytes:
    """Giữ nguyên phần đầu (header, tên file, bảng băm), viết lại phần dữ liệu."""
    count = struct.unpack_from("<i", orig, 0x0C)[0]
    assert count == len(datas)
    offs = [struct.unpack_from("<I", orig, 0x40 + i * _ENTRY + 0x18)[0] for i in range(count)]
    start = min(offs) if offs else len(orig)
    out = bytearray(orig[:start])
    for i, d in enumerate(datas):
        while len(out) % 16:
            out.append(0)
        o = 0x40 + i * _ENTRY
        struct.pack_into("<qq", out, o + 8, len(d), len(d))
        struct.pack_into("<I", out, o + 0x18, len(out))
        out += d
    return bytes(out)


# ------------------------------------------------------------------ FMG (UTF-16; bản 1: Dark Souls, bản 2: DS3+)
def _fmg_layout(b: bytes) -> tuple[int, str, int, int]:
    """-> (vị trí bảng vị trí chuỗi, kiểu số của vị trí, vị trí nhóm đầu, cỡ một nhóm)."""
    if b[1] != 0 or b[2] not in (1, 2):
        raise ValueError("chỉ hỗ trợ FMG phiên bản 1/2 little-endian")
    if b[2] == 1:
        return struct.unpack_from("<i", b, 0x14)[0], "i", 0x1C, 12
    return struct.unpack_from("<q", b, 0x18)[0], "q", 0x28, 16


def fmg_read(b: bytes) -> dict[int, str | None]:
    table, kind, g0, gsize = _fmg_layout(b)
    groups_n, strings_n = struct.unpack_from("<ii", b, 0x0C)
    offs = struct.unpack_from(f"<{strings_n}{kind}", b, table)
    out: dict[int, str | None] = {}
    for g in range(groups_n):
        idx, first, last = struct.unpack_from("<iii", b, g0 + g * gsize)
        for k, i in enumerate(range(first, last + 1)):
            o = offs[idx + k]
            if o <= 0:
                out[i] = None
                continue
            e = o
            while b[e:e + 2] != b"\0\0":
                e += 2
            out[i] = b[o:e].decode("utf-16le")
    return out


def fmg_write(orig: bytes, texts: dict[int, str | None]) -> bytes:
    """Giữ nguyên nhóm mã câu; viết lại vùng chữ."""
    table, kind, g0, gsize = _fmg_layout(orig)
    w = 4 if kind == "i" else 8
    groups_n, strings_n = struct.unpack_from("<ii", orig, 0x0C)
    out = bytearray(orig[:table + strings_n * w])
    for g in range(groups_n):
        idx, first, last = struct.unpack_from("<iii", orig, g0 + g * gsize)
        for k, i in enumerate(range(first, last + 1)):
            t = texts.get(i)
            if t is None:
                struct.pack_into("<" + kind, out, table + (idx + k) * w, 0)
                continue
            struct.pack_into("<" + kind, out, table + (idx + k) * w, len(out))
            out += t.encode("utf-16le") + b"\0\0"
    while len(out) % 4:
        out.append(0)
    struct.pack_into("<i", out, 4, len(out))
    return bytes(out)


# ------------------------------------------------------------------ nhận diện
FROMSOFT_EXES = {"sekiro.exe": "Sekiro", "darksoulsiii.exe": "Dark Souls III",
                 "darksoulsremastered.exe": "Dark Souls Remastered", "eldenring.exe": "Elden Ring",
                 "armoredcore6.exe": "Armored Core VI"}


def fromsoft_game(root: Path) -> str | None:
    root = Path(root)
    for exe, name in FROMSOFT_EXES.items():
        if (root / exe).exists() or (root / "Game" / exe).exists():
            return name
    return None


def modengine_msg_files(root: Path) -> list[Path]:
    """Gói chữ tiếng Anh do bản Việt hóa Mod Engine đặt trong mods/msg/engus (hoặc mod/msg/...)."""
    out = []
    for mods in ("mods", "mod", "Game/mods", "Game/mod"):
        d = Path(root) / mods / "msg"
        if d.is_dir():
            for sub in d.iterdir():
                if sub.is_dir() and sub.name.lower() in ("engus", "english"):
                    out += sorted(sub.glob("*.msgbnd.dcx"))
    return out


def loose_msg_files(root: Path) -> list[Path]:
    """Gói chữ tiếng Anh nằm rời khi dữ liệu game đã được giải nén (UXM): msg/ENGLISH (Dark Souls), msg/engus."""
    out = []
    for base in (Path(root), Path(root) / "Game"):
        d = base / "msg"
        if d.is_dir():
            for sub in sorted(d.iterdir()):
                if sub.is_dir() and sub.name.lower() in ("english", "engus"):
                    out += sorted(sub.glob("*.msgbnd.dcx"))
    return out


def all_msg_files(root: Path) -> list[Path]:
    """Gói chữ rời của mọi ngôn ngữ (msg/<ngôn ngữ>/*.msgbnd.dcx)."""
    out = []
    for base in (Path(root), Path(root) / "Game"):
        d = base / "msg"
        if d.is_dir():
            for sub in sorted(d.iterdir()):
                if sub.is_dir():
                    out += sorted(sub.glob("*.msgbnd.dcx"))
    return out


# ------------------------------------------------------------------ bộ đọc/ghi
class FmgBundleHandler(Handler):
    name = "fromsoft-msgbnd"

    def __init__(self, font_root: Path | None = None):
        self.font_root = font_root          # game đã giải nén: thêm chữ có dấu vào font/english/*.ccm+tpf sau khi ghi
        self.notes: list[str] = []
        self.terms: list[str] = []          # tên riêng bản Việt hóa cộng đồng đã dùng
        self._skipped = 0
        self._map: dict[str, str] | None = None

    def extract(self, path: Path) -> list[TextUnit]:
        _, bnd = dcx_read(Path(path).read_bytes())
        files = bnd_read(bnd)
        tables = [(i, f, fmg_read(f["data"])) for i, f in enumerate(files)]
        any_vi = any(_VI.search(t) or _REMAPPED.search(_TAG.sub("", t)) for _, _, m in tables for t in m.values() if t)
        units = []
        for i, f, m in tables:
            texts = [t for t in m.values() if t and t.strip()]
            vi = sum(1 for t in texts if _ACCENT.search(t) or _REMAPPED.search(_TAG.sub("", t)))
            todo = [(k, t) for k, t in m.items() if t and is_translatable(t) and self._english(t, any_vi)]
            if any_vi and (not texts or vi / len(texts) < MIN_VI_RATIO):
                self._skipped += len(todo)        # bảng người dịch bỏ qua: nhiều khả năng game không dùng
                continue
            short = f["name"].replace("\\", "/").rsplit("/", 1)[-1]
            if any(n in short for n in _NAME_TABLES):
                self.terms += [t.strip() for t in texts if _ACCENT.search(t) and len(t) <= 40 and "\n" not in t]
            for k, t in todo:
                units.append(TextUnit(Path(path), f"{i}/{k}", t, context=short.rsplit(".", 1)[0]))
        if any_vi:
            self.terms = list(dict.fromkeys(self.terms))
            msg = (f"Dùng bản Việt hóa cộng đồng (Mod Engine) trong {Path(path).name}: chỉ dịch các câu còn sót "
                   "tiếng Anh")
            if self._skipped:
                msg += f"; bỏ qua {self._skipped:,} câu ở các bảng chữ game không dùng"
            self.notes.append(msg + ".")
        return units

    def finalize(self, backup, log=lambda m: None) -> int:
        if not self.font_root:
            return 0
        from .fs_font import patch_fonts
        return patch_fonts(self.font_root, backup, log, remap=self._remap())

    def _remap(self) -> dict[str, str]:
        """Bảng chữ Việt -> mã thay trong font (game chỉ vẽ mã có sẵn trong font gốc). Lập một lần, trước khi ghi
        file chữ nào, từ mọi chữ đang có trong các gói chữ của game."""
        if self.font_root is None:
            return {}
        if getattr(self, "_map", None) is None:
            from .fs_font import load_remap

            def texts():
                for p in all_msg_files(self.font_root):
                    for f in bnd_read(dcx_read(p.read_bytes())[1]):
                        yield from (t for t in fmg_read(f["data"]).values() if t)
            try:
                self._map = load_remap(self.font_root, texts())
            except Exception:              # font lạ: ghi chữ Việt nguyên dạng
                self._map = {}
        return self._map

    @staticmethod
    def _english(t: str, any_vi: bool) -> bool:
        """Câu còn là tiếng Anh: có ít nhất 2 chữ cái ngoài thẻ <?...?>, và (nếu file đã Việt hóa) không có dấu."""
        bare = _TAG.sub("", t)
        if sum(c.isalpha() for c in bare) < 2:
            return False
        return not (any_vi and (_ACCENT.search(bare) or _REMAPPED.search(bare)))

    def write(self, path: Path, units: list[TextUnit], translations: dict[str, str]) -> bool:
        raw = Path(path).read_bytes()
        head, bnd = dcx_read(raw)
        files = bnd_read(bnd)
        want: dict[int, dict[int, str]] = {}
        for u in units:
            t = translations.get(u.source)
            if t and t != u.source:
                if self.font_root is not None:
                    table = self._remap()
                    t = "".join(table.get(c, c) for c in t)
                i, k = u.key.split("/")
                want.setdefault(int(i), {})[int(k)] = t
        if not want:
            return False
        datas = []
        for i, f in enumerate(files):
            if i in want:
                m = fmg_read(f["data"])
                m.update(want[i])
                datas.append(fmg_write(f["data"], m))
            else:
                datas.append(f["data"])
        Path(path).write_bytes(dcx_write(head, bnd_write(bnd, datas)))
        return True
