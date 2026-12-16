"""Game FromSoftware (Sekiro, Dark Souls 3...): gói chữ .msgbnd.dcx = DCX (nén zlib) > BND4 > nhiều bảng FMG.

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


# ------------------------------------------------------------------ FMG (phiên bản 2, UTF-16)
def fmg_read(b: bytes) -> dict[int, str | None]:
    if b[1] != 0 or b[2] != 2:
        raise ValueError("chỉ hỗ trợ FMG phiên bản 2 little-endian")
    groups_n, strings_n = struct.unpack_from("<ii", b, 0x0C)
    table = struct.unpack_from("<q", b, 0x18)[0]
    offs = struct.unpack_from(f"<{strings_n}q", b, table)
    out: dict[int, str | None] = {}
    for g in range(groups_n):
        idx, first, last = struct.unpack_from("<iii", b, 0x28 + g * 16)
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
    groups_n, strings_n = struct.unpack_from("<ii", orig, 0x0C)
    table = struct.unpack_from("<q", orig, 0x18)[0]
    out = bytearray(orig[:table + strings_n * 8])
    for g in range(groups_n):
        idx, first, last = struct.unpack_from("<iii", orig, 0x28 + g * 16)
        for k, i in enumerate(range(first, last + 1)):
            t = texts.get(i)
            if t is None:
                struct.pack_into("<q", out, table + (idx + k) * 8, 0)
                continue
            struct.pack_into("<q", out, table + (idx + k) * 8, len(out))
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


# ------------------------------------------------------------------ bộ đọc/ghi
class FmgBundleHandler(Handler):
    name = "fromsoft-msgbnd"

    def __init__(self):
        self.notes: list[str] = []
        self.terms: list[str] = []          # tên riêng bản Việt hóa cộng đồng đã dùng
        self._skipped = 0

    def extract(self, path: Path) -> list[TextUnit]:
        _, bnd = dcx_read(Path(path).read_bytes())
        files = bnd4_read(bnd)
        tables = [(i, f, fmg_read(f["data"])) for i, f in enumerate(files)]
        any_vi = any(_VI.search(t) for _, _, m in tables for t in m.values() if t)
        units = []
        for i, f, m in tables:
            texts = [t for t in m.values() if t and t.strip()]
            vi = sum(1 for t in texts if _ACCENT.search(t))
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

    @staticmethod
    def _english(t: str, any_vi: bool) -> bool:
        """Câu còn là tiếng Anh: có ít nhất 2 chữ cái ngoài thẻ <?...?>, và (nếu file đã Việt hóa) không có dấu."""
        bare = _TAG.sub("", t)
        if sum(c.isalpha() for c in bare) < 2:
            return False
        return not (any_vi and _ACCENT.search(bare))

    def write(self, path: Path, units: list[TextUnit], translations: dict[str, str]) -> bool:
        raw = Path(path).read_bytes()
        head, bnd = dcx_read(raw)
        files = bnd4_read(bnd)
        want: dict[int, dict[int, str]] = {}
        for u in units:
            t = translations.get(u.source)
            if t and t != u.source:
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
        Path(path).write_bytes(dcx_write(head, bnd4_write(bnd, datas)))
        return True
