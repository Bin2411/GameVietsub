"""Chữ nhúng trong file .exe/.dll .NET (manifest resource), vd. Terraria: file JSON ngôn ngữ nằm trong Terraria.exe.

Đọc: PE -> CLR header -> vùng Resources: chuỗi các mục [độ dài int32][dữ liệu]. Lấy mục là JSON tiếng Anh.
Ghi (Terraria 1.4+): không sửa .exe mà tạo gói tài nguyên (Resource Pack) trong thư mục Documents của game,
chứa Content/Localization/en-US.*.json; người chơi bật gói trong menu Workshop > Resource Packs.
"""
from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path

from .base import Handler, TextUnit, is_translatable
from .generic import FORMATS


def _sections(b: bytes):
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    if b[pe:pe + 4] != b"PE\0\0":
        raise ValueError("không phải PE")
    nsec, opt_size = struct.unpack_from("<H", b, pe + 6)[0], struct.unpack_from("<H", b, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", b, opt)[0]
    dirs = opt + (96 if magic == 0x10B else 112)
    secs = []
    s0 = opt + opt_size
    for i in range(nsec):
        o = s0 + i * 40
        vsize, va, rsize, raw = struct.unpack_from("<IIII", b, o + 8)
        secs.append((va, max(vsize, rsize), raw))
    return dirs, secs


def _rva(secs, rva: int) -> int:
    for va, size, raw in secs:
        if va <= rva < va + size:
            return rva - va + raw
    raise ValueError("RVA ngoài vùng")


def manifest_resources(path: Path) -> list[tuple[int, bytes]]:
    """[(vị trí trong file, dữ liệu)] của các manifest resource."""
    b = path.read_bytes()
    dirs, secs = _sections(b)
    clr_rva, clr_size = struct.unpack_from("<II", b, dirs + 14 * 8)
    if not clr_rva:
        return []
    clr = _rva(secs, clr_rva)
    res_rva, res_size = struct.unpack_from("<II", b, clr + 24)
    if not res_rva:
        return []
    start = _rva(secs, res_rva)
    out, o = [], start
    while o + 4 <= start + res_size:
        (n,) = struct.unpack_from("<I", b, o)
        if n == 0 or o + 4 + n > start + res_size:
            break
        out.append((o + 4, b[o + 4:o + 4 + n]))
        o += 4 + n
        o += (-o) % 8 if (o - start) % 8 and b[o:o + 1] == b"\0" else 0
    return out


def english_json_resources(path: Path) -> list[tuple[int, str]]:
    """JSON tiếng Anh nhúng trong file: [(thứ tự resource, nội dung)]."""
    from ..optimize import looks_english
    out = []
    try:
        res = manifest_resources(path)
    except (ValueError, struct.error, OSError):
        return []
    for i, (_, data) in enumerate(res):
        head = data[:8].lstrip(b"\xef\xbb\xbf \t\r\n")
        if not head.startswith(b"{"):
            continue
        try:
            text = _TRAILING.sub(r"\1", data.decode("utf-8-sig"))   # JSON "dễ dãi" có dấu phẩy thừa
            obj = json.loads(text)
        except (UnicodeDecodeError, ValueError):
            continue
        vals = []

        def walk(x):
            if isinstance(x, dict):
                for v in x.values():
                    walk(v)
            elif isinstance(x, str) and len(vals) < 300:
                vals.append(x)
        walk(obj)
        sample = [v for v in vals if " " in v][:120]
        if sample and sum(looks_english(v) for v in sample) >= 0.6 * len(sample):
            out.append((i, text))
    return out


_TRAILING = re.compile(r",(\s*[}\]])")


def terraria_pack_dir() -> Path:
    docs = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Documents"
    return docs / "My Games" / "Terraria" / "ResourcePacks" / "GameVietsub"


class DotnetJsonResourceHandler(Handler):
    """Đọc JSON tiếng Anh nhúng trong .exe .NET; ghi ra gói tài nguyên (file đích là pack.json của gói)."""
    name = "dotnet-resource"

    def __init__(self, exe: Path):
        self.exe = exe

    def extract(self, path: Path) -> list[TextUnit]:
        ex, _ = FORMATS[".json"]
        units = []
        for i, text in english_json_resources(self.exe):
            for k, s, c in ex(text):
                if is_translatable(s):
                    units.append(TextUnit(file=path, key=f"res{i}:{k}", source=s, context=c or k))
        return units

    def write(self, path: Path, units, translations) -> bool:
        _, ap = FORMATS[".json"]
        loc = path.parent / "Content" / "Localization"
        wrote = False
        for i, text in english_json_resources(self.exe):
            new = ap(text, translations)
            if new != text:
                loc.mkdir(parents=True, exist_ok=True)
                (loc / f"en-US.GameVietsub{i}.json").write_text(new, encoding="utf-8")
                wrote = True
        if wrote:
            from .xna_fonts import terraria_fonts
            try:
                terraria_fonts(self.exe.parent / "Content", path.parent)
            except Exception:
                pass                                  # thiếu font có dấu: chữ vẫn hiện, chỉ mất dấu
            path.write_text(json.dumps({"Name": "GameVietsub - Tiếng Việt", "Author": "GameVietsub",
                                        "Description": "Bản dịch tiếng Việt tạo bởi GameVietsub.",
                                        "Version": {"major": 1, "minor": 0}}, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        return wrote
