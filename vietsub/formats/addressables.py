"""Unity Addressables: tìm bundle chứa chữ qua mục lục catalog.json (tên bundle là mã băm, không đoán được).

Mục lục ghi đường dẫn gốc của từng asset trong project (vd. Assets/Excel/Auto/Texts/UIText.asset) và bundle chứa nó.
App chọn các asset có tên giống bảng chữ rồi lấy bundle tương ứng, thay vì mở hàng nghìn bundle.
Bundle có kiểm tra CRC (m_Crc khác 0) thì bỏ qua: sửa vào game sẽ không nạp được.
"""
from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path

_TEXT_ASSET = re.compile(r"(text|loc|lang|string|dialog|subtitle|script|talk|message|i2)[^/]*\.(asset|json|txt|csv|bytes)$",
                         re.I)
_SKIP = re.compile(r"(font|shader|texture|material|\.png|\.jpg|\.tga|\.psd|sprite|atlas|anim)", re.I)


def _catalog(aa: Path) -> dict | None:
    p = aa / "catalog.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _crc(extra: bytes, i: int) -> int:
    if i < 0 or i >= len(extra):
        return 0
    chunk = extra[i:i + 4000]
    for enc in ("utf-16-le", "utf-8"):
        m = re.search(r'"m_Crc"\s*:\s*(\d+)', chunk.decode(enc, errors="ignore"))
        if m:
            return int(m.group(1))
    return 0


def text_bundles(aa: Path, limit: int = 40) -> tuple[list[Path], int]:
    """(bundle chứa bảng chữ, số bundle bỏ qua vì có CRC)."""
    c = _catalog(aa)
    if not c or "m_EntryDataString" not in c:
        return [], 0
    try:
        ids = c["m_InternalIds"]
        ed = base64.b64decode(c["m_EntryDataString"])
        bd = base64.b64decode(c["m_BucketDataString"])
        xd = base64.b64decode(c.get("m_ExtraDataString", ""))
        n = struct.unpack_from("<i", ed, 0)[0]
        entries = [struct.unpack_from("<7i", ed, 4 + i * 28) for i in range(n)]
        nb = struct.unpack_from("<i", bd, 0)[0]
        o, buckets = 4, []
        for _ in range(nb):
            _, cnt = struct.unpack_from("<ii", bd, o)
            o += 8
            buckets.append(struct.unpack_from(f"<{cnt}i", bd, o))
            o += 4 * cnt
    except (KeyError, ValueError, struct.error, IndexError):
        return [], 0
    out: dict[Path, None] = {}
    crc_skipped = 0
    for iid, _prov, dep, _h, _data, _pk, _rt in entries:
        name = ids[iid] if 0 <= iid < len(ids) else ""
        if not _TEXT_ASSET.search(name) or _SKIP.search(name) or dep < 0 or dep >= len(buckets):
            continue
        for b in buckets[dep][:1]:                       # bundle đầu tiên là bundle chứa chính asset đó
            bid, bdata = entries[b][0], entries[b][4]
            path = ids[bid] if 0 <= bid < len(ids) else ""
            if not path.endswith(".bundle"):
                continue
            rel = re.sub(r"^\{[^}]*\}[\\/]?", "", path).replace("\\", "/")
            p = aa / rel
            if not p.exists():
                continue
            if _crc(xd, bdata):
                crc_skipped += 1
                continue
            out[p] = None
        if len(out) >= limit:
            break
    return list(out), crc_skipped
