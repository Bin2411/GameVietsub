"""Hồ sơ game: dữ liệu (không phải code) cho số ít game cần khác với cách xử lý chung của engine.

Mặc định mọi game đi theo bộ xử lý chung của engine/định dạng (xem docs/QUY_TRINH_DICH_GAME.md). Chỉ thêm hồ sơ khi
cách chung cho kết quả sai hoặc game có hệ mod nên ghi kiểu khác. Mỗi hồ sơ là một file JSON trong
vietsub/data/profiles/:

    id, name      : định danh, tên game
    match         : {"all": [đường dẫn phải có], "any": [có ít nhất một]} (tính từ thư mục game)
    writer        : (tùy chọn) bộ ghi theo hệ mod, vd. "smapi_content_patcher", "relogic_resource_pack"
    why           : vì sao cần hồ sơ (bắt buộc ghi, để người sau biết có thể bỏ khi cách chung đã tốt lên)
    xnb, ...      : ghi đè quy tắc của từng định dạng (vd. XnbRules.from_profile)
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent / "data" / "profiles"


@lru_cache(maxsize=1)
def load_all() -> tuple[dict, ...]:
    out = []
    for f in sorted(DIR.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return tuple(out)


def get(pid: str) -> dict | None:
    return next((p for p in load_all() if p.get("id") == pid), None)


def matches(p: dict, root: Path) -> bool:
    m = p.get("match") or {}
    if not m.get("all") and not m.get("any"):
        return False
    return (all((root / x).exists() for x in m.get("all", ()))
            and (not m.get("any") or any((root / x).exists() for x in m["any"])))


def match(root: Path) -> dict | None:
    """Hồ sơ khớp với thư mục game, hoặc None (dùng cách xử lý chung)."""
    root = Path(root)
    return next((p for p in load_all() if matches(p, root)), None)
