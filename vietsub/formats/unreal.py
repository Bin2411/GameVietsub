"""Unreal Engine: đọc/ghi file .locres (phiên bản 0-3).

File .locres thường nằm trong gói .pak. Gói .pak không mã hóa có thể giải nén/đóng gói lại bằng
công cụ ngoài `repak` (đặt repak.exe vào thư mục tools của app). Gói bị mã hóa AES không xử lý được.
"""
from __future__ import annotations

import io
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .base import Handler, TextUnit, is_translatable

MAGIC = bytes.fromhex("0E147475674A03FC4A15909DC3377F1B")


def _read_fstring(f) -> str:
    (n,) = struct.unpack("<i", f.read(4))
    if n == 0:
        return ""
    if n > 0:
        return f.read(n)[:-1].decode("utf-8", errors="replace")
    return f.read(-n * 2)[:-2].decode("utf-16-le", errors="replace")


def _write_fstring(f, s: str) -> None:
    if s == "":
        f.write(struct.pack("<i", 0))
        return
    try:
        b = s.encode("ascii")
        f.write(struct.pack("<i", len(b) + 1) + b + b"\0")
    except UnicodeEncodeError:
        b = s.encode("utf-16-le")
        f.write(struct.pack("<i", -(len(b) // 2 + 1)) + b + b"\0\0")


@dataclass
class LocEntry:
    key: str
    key_hash: int
    source_hash: int
    text: str


@dataclass
class LocNamespace:
    name: str
    name_hash: int
    entries: list[LocEntry] = field(default_factory=list)


@dataclass
class Locres:
    version: int
    namespaces: list[LocNamespace]

    @classmethod
    def load(cls, data: bytes) -> "Locres":
        f = io.BytesIO(data)
        if data[:16] == MAGIC:
            f.seek(16)
            version = f.read(1)[0]
        else:
            version = 0
        strings: list[str] = []
        if version >= 1:
            (offset,) = struct.unpack("<q", f.read(8))
            if offset != -1:
                pos = f.tell()
                f.seek(offset)
                (count,) = struct.unpack("<i", f.read(4))
                for _ in range(count):
                    strings.append(_read_fstring(f))
                    if version >= 2:
                        f.read(4)  # refcount
                f.seek(pos)
        if version >= 2:
            f.read(4)  # tổng số mục
        (ns_count,) = struct.unpack("<I", f.read(4))
        namespaces = []
        for _ in range(ns_count):
            ns_hash = struct.unpack("<I", f.read(4))[0] if version >= 2 else 0
            ns = LocNamespace(_read_fstring(f), ns_hash)
            (kc,) = struct.unpack("<I", f.read(4))
            for _ in range(kc):
                k_hash = struct.unpack("<I", f.read(4))[0] if version >= 2 else 0
                key = _read_fstring(f)
                (src_hash,) = struct.unpack("<I", f.read(4))
                if version >= 1:
                    (idx,) = struct.unpack("<i", f.read(4))
                    text = strings[idx] if 0 <= idx < len(strings) else ""
                else:
                    text = _read_fstring(f)
                ns.entries.append(LocEntry(key, k_hash, src_hash, text))
            namespaces.append(ns)
        return cls(version, namespaces)

    def dump(self) -> bytes:
        f = io.BytesIO()
        v = self.version
        strings: list[str] = []
        refs: dict[str, int] = {}
        counts: dict[int, int] = {}
        for ns in self.namespaces:
            for e in ns.entries:
                if e.text not in refs:
                    refs[e.text] = len(strings)
                    strings.append(e.text)
                counts[refs[e.text]] = counts.get(refs[e.text], 0) + 1
        if v >= 1:
            f.write(MAGIC + bytes([v]))
            offset_pos = f.tell()
            f.write(struct.pack("<q", 0))
        if v >= 2:
            f.write(struct.pack("<I", sum(len(ns.entries) for ns in self.namespaces)))
        f.write(struct.pack("<I", len(self.namespaces)))
        for ns in self.namespaces:
            if v >= 2:
                f.write(struct.pack("<I", ns.name_hash))
            _write_fstring(f, ns.name)
            f.write(struct.pack("<I", len(ns.entries)))
            for e in ns.entries:
                if v >= 2:
                    f.write(struct.pack("<I", e.key_hash))
                _write_fstring(f, e.key)
                f.write(struct.pack("<I", e.source_hash))
                if v >= 1:
                    f.write(struct.pack("<i", refs[e.text]))
                else:
                    _write_fstring(f, e.text)
        if v >= 1:
            table = f.tell()
            f.write(struct.pack("<i", len(strings)))
            for i, s in enumerate(strings):
                _write_fstring(f, s)
                if v >= 2:
                    f.write(struct.pack("<i", counts[i]))
            f.seek(offset_pos)
            f.write(struct.pack("<q", table))
        return f.getvalue()


class LocresHandler(Handler):
    name = "unreal-locres"

    def extract(self, path: Path) -> list[TextUnit]:
        loc = Locres.load(path.read_bytes())
        return [TextUnit(file=path, key=f"{ns.name}/{e.key}", source=e.text, context=ns.name or "")
                for ns in loc.namespaces for e in ns.entries if is_translatable(e.text)]

    def write(self, path: Path, units, translations) -> bool:
        loc = Locres.load(path.read_bytes())
        changed = False
        for ns in loc.namespaces:
            for e in ns.entries:
                if e.text in translations and translations[e.text] != e.text:
                    e.text = translations[e.text]
                    changed = True
        if changed:
            path.write_bytes(loc.dump())
        return changed


# ------------------------------------------------------------------ hỗ trợ .pak qua repak

def find_repak(tools: Path) -> str | None:
    for name in ("repak.exe", "repak"):
        if (tools / name).exists():
            return str(tools / name)
    return shutil.which("repak")


def repak_unpack(repak: str, pak: Path, out_dir: Path, include: str = "*.locres") -> bool:
    r = subprocess.run([repak, "unpack", "--include", include, "-o", str(out_dir), str(pak)],
                       capture_output=True, text=True)
    return r.returncode == 0


def repak_pack(repak: str, src_dir: Path, out_pak: Path) -> bool:
    r = subprocess.run([repak, "pack", str(src_dir), str(out_pak)], capture_output=True, text=True)
    return r.returncode == 0
