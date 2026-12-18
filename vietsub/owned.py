"""Game đã mua trên Steam nhưng chưa cài.

Steam chỉ tạo appmanifest khi bắt đầu cài, nên danh sách game đã mua lấy từ các gói (license) của tài khoản trong
appcache/packageinfo.vdf (steam.owned_appids, không cần mạng). File đó chỉ có số appid, gồm cả DLC, công cụ, máy chủ...:
tên và loại (game / DLC) tra qua IStoreBrowseService/GetItems (API công khai của Steam, không cần đăng nhập), lưu lại
trên máy để lần sau không tra lại.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from .paths import data_dir
from .steam import Game, owned_appids
from .wishlist import ITEMS_API, _get

GAME = 0                     # loại "game" của cửa hàng Steam (4 = DLC, 6 = nhạc, ...)
UNKNOWN = -1                 # Steam không trả thông tin (công cụ ẩn, gói nội bộ)
NON_GAME = re.compile(r"\b(dedicated server|server|sdk|ugc|soundtrack|ost|playtest|demo|test|editor|benchmark|"
                      r"artbook|art book|tools?)\b", re.I)


def cache_path() -> Path:
    return data_dir() / "owned_apps.json"


def load_cache(path: Path | None = None) -> dict[str, dict]:
    try:
        return json.loads((path or cache_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict, path: Path | None = None) -> None:
    p = path or cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def resolve(appids, cache: dict, get=_get, timeout: float = 20.0) -> int:
    """Tra tên + loại của các appid chưa có trong cache (40 appid một lần gọi). Trả về số appid mới tra được."""
    todo = sorted({str(a) for a in appids} - set(cache), key=int)
    for i in range(0, len(todo), 40):
        chunk = todo[i:i + 40]
        j = {"ids": [{"appid": int(a)} for a in chunk], "context": {"language": "english", "country_code": "VN"}}
        d = get(f"{ITEMS_API}?{urllib.parse.urlencode({'input_json': json.dumps(j)})}", timeout)
        got = {}
        for it in (d.get("response") or {}).get("store_items") or []:
            a = str(it.get("appid") or "")
            if a and a != "0" and it.get("success") == 1:
                got[a] = {"name": it.get("name", ""), "type": int(it.get("type", UNKNOWN))}
        for a in chunk:
            cache[a] = got.get(a, {"name": "", "type": UNKNOWN})
    return len(todo)


def not_installed(steam_root: Path | None, installed: set[str], cache: dict | None = None,
                  appids: set[str] | None = None) -> list[Game]:
    """Game (không phải DLC / công cụ) tài khoản đã có nhưng chưa cài; chỉ dùng tên đã lưu (không gọi mạng)."""
    cache = load_cache() if cache is None else cache
    appids = owned_appids(steam_root) if appids is None else appids
    out = []
    for a in appids - set(installed):
        c = cache.get(a)
        if not c or c.get("type") != GAME or not c.get("name") or NON_GAME.search(c["name"]):
            continue
        out.append(Game(name=c["name"], path=Path(), appid=a, source="owned", installed=False))
    return sorted(out, key=lambda g: g.name.lower())
