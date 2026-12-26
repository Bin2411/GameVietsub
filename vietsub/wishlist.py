"""Danh sách ước (wishlist) Steam của người dùng: giá hiện tại ở Việt Nam, đợt giảm giá, giá thấp nhất app từng ghi nhận.

- Danh sách game: IWishlistService/GetWishlist (API công khai của Steam; wishlist phải để công khai).
- Giá, % giảm, ngày hết giảm, ảnh: IStoreBrowseService/GetItems với khu vực VN (giá VND).
- SteamDB không có API và không cho phép lấy dữ liệu tự động, nên app không đọc giá từ SteamDB: app tự ghi lại
  giá mỗi lần kiểm tra để biết "giá thấp nhất từng thấy", và mở trang lịch sử giá SteamDB khi người dùng bấm.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from .paths import data_dir

WISHLIST_API = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
ITEMS_API = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
ASSET_BASE = "https://shared.akamai.steamstatic.com/store_item_assets/"
UA = {"User-Agent": "GameVietsub/0.1"}


@dataclass
class WishItem:
    appid: str
    name: str = ""
    date_added: int = 0
    priority: int = 0
    final: int = 0               # giá hiện tại (đơn vị nhỏ nhất của Steam: VND x 100)
    original: int = 0            # giá gốc khi đang giảm (0 nếu không giảm)
    discount: int = 0            # % giảm
    final_fmt: str = ""
    original_fmt: str = ""
    discount_end: int = 0
    coming_soon: bool = False
    release: int = 0
    is_free: bool = False
    header: str = ""
    hero: str = ""
    # giá thấp nhất app từng ghi nhận (điền từ PriceHistory)
    low: int = 0
    low_fmt: str = ""
    low_date: int = 0
    base: int = 0                # giá gốc (không giảm) lớn nhất từng thấy, để tính % của mức thấp nhất
    sale_since: int = 0          # app phát hiện đợt giảm này từ lúc nào (để làm thông báo)

    @property
    def on_sale(self) -> bool:
        return self.discount > 0

    @property
    def at_lowest(self) -> bool:
        """Giá hiện tại bằng (hoặc thấp hơn) giá thấp nhất từng ghi nhận."""
        return bool(self.final) and (not self.low or self.final <= self.low)

    @property
    def low_pct(self) -> int:
        """Mức giảm thấp nhất bằng bao nhiêu % so với giá gốc."""
        base = self.base or self.original or self.final
        return round(100 - self.low * 100 / base) if self.low and base and self.low < base else 0

    @property
    def store_url(self) -> str:
        return f"https://store.steampowered.com/app/{self.appid}/"

    @property
    def steamdb_url(self) -> str:
        return f"https://steamdb.info/app/{self.appid}/"


def fmt_vnd(cents: int) -> str:
    if not cents:
        return ""
    return f"{cents // 100:,}".replace(",", ".") + "₫"


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_wishlist(steamid64: str, timeout: float = 15.0, get=_get) -> list[dict]:
    """[{appid, priority, date_added}] - rỗng nếu wishlist để riêng tư."""
    d = get(f"{WISHLIST_API}?{urllib.parse.urlencode({'steamid': steamid64})}", timeout)
    return list((d.get("response") or {}).get("items") or [])


def parse_store_item(it: dict) -> WishItem:
    b = it.get("best_purchase_option") or {}
    rel = it.get("release") or {}
    assets = it.get("assets") or {}
    fmt = assets.get("asset_url_format", "")

    def asset(key: str) -> str:
        name = assets.get(key)
        return ASSET_BASE + fmt.replace("${FILENAME}", name) if name and fmt else ""

    return WishItem(
        appid=str(it.get("appid") or it.get("id") or ""), name=it.get("name", ""),
        final=int(b.get("final_price_in_cents") or 0), original=int(b.get("original_price_in_cents") or 0),
        discount=int(b.get("discount_pct") or 0), final_fmt=b.get("formatted_final_price", ""),
        original_fmt=b.get("formatted_original_price", ""),
        discount_end=max([int(a.get("discount_end_date") or 0) for a in b.get("active_discounts") or []] or [0]),
        coming_soon=bool(rel.get("is_coming_soon")), release=int(rel.get("steam_release_date") or 0),
        is_free=bool(it.get("is_free")), header=asset("header"), hero=asset("library_hero") or asset("header"))


def fetch_items(appids: list[str], country: str = "VN", timeout: float = 20.0, get=_get,
                progress: Callable[[int, int], None] | None = None) -> dict[str, WishItem]:
    out: dict[str, WishItem] = {}
    for i in range(0, len(appids), 40):
        chunk = appids[i:i + 40]
        j = {"ids": [{"appid": int(a)} for a in chunk],
             "context": {"language": "vietnamese", "country_code": country},
             "data_request": {"include_assets": True, "include_release": True}}
        d = get(f"{ITEMS_API}?{urllib.parse.urlencode({'input_json': json.dumps(j)})}", timeout)
        for it in (d.get("response") or {}).get("store_items") or []:
            w = parse_store_item(it)
            if w.appid:
                out[w.appid] = w
        if progress:
            progress(min(i + 40, len(appids)), len(appids))
    return out


# ---------------------------------------------------------------- lịch sử giá app tự ghi lại

class PriceHistory:
    """Giá thấp nhất từng thấy và đợt giảm đã báo của từng game (lưu trên máy)."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "wishlist_prices.json"
        try:
            self.d: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}

    def update(self, items: list[WishItem], now: int | None = None) -> list[WishItem]:
        """Ghi giá mới, điền giá thấp nhất vào từng mục; trả về các game vừa bắt đầu (hoặc giảm sâu hơn) đợt giảm."""
        now = int(now or time.time())
        alerts = []
        for w in items:
            if not w.final or not w.appid:
                continue
            h = self.d.setdefault(w.appid, {})
            prev_low = int(h.get("low") or 0)
            # giá trước khi giảm cũng là một mức giá đã thấy (để lần đầu đã có mốc so sánh)
            if w.final and (not prev_low or w.final < prev_low):
                h["low"], h["low_fmt"], h["low_date"] = w.final, w.final_fmt or fmt_vnd(w.final), now
            key = f"{w.discount_end}:{w.discount}"
            if w.on_sale and h.get("alerted") != key:
                if not h.get("alerted") or w.discount > int(h.get("alerted_pct") or 0) or \
                        w.discount_end != int(h.get("alerted_end") or 0):
                    alerts.append(w)
                h["alerted"], h["alerted_pct"], h["alerted_end"] = key, w.discount, w.discount_end
                h["sale_since"] = now
            if not w.on_sale:
                for k in ("alerted", "alerted_pct", "alerted_end", "sale_since"):
                    h.pop(k, None)
            h["base"] = max(int(h.get("base") or 0), w.original or w.final)
            h["last"], h["seen"] = w.final, now
            w.low, w.low_fmt, w.low_date = int(h["low"]), h.get("low_fmt", ""), int(h.get("low_date") or 0)
            w.sale_since = int(h.get("sale_since") or 0) if w.on_sale else 0
            w.base = int(h["base"])
        self._save()
        return alerts

    def first_seen(self) -> int:
        """Lần đầu app ghi giá (để nói rõ "giá thấp nhất" tính từ khi nào)."""
        return int(self.d.get("_since") or 0)

    def _save(self):
        self.d.setdefault("_since", int(time.time()))
        try:
            self.path.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def save_items(steamid64: str, items: list[WishItem], path: Path | None = None) -> None:
    """Lưu wishlist kèm giá để lần mở app sau hiện ngay trong lúc kiểm tra giá mới."""
    try:
        (path or data_dir() / "wishlist_items.json").write_text(
            json.dumps({"user": steamid64, "items": [asdict(w) for w in items]}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def cached_items(steamid64: str, path: Path | None = None) -> list[WishItem]:
    """Wishlist lưu từ lần trước của đúng tài khoản này; bỏ đợt giảm giá đã hết hạn."""
    try:
        d = json.loads((path or data_dir() / "wishlist_items.json").read_text(encoding="utf-8"))
        items = [WishItem(**x) for x in d["items"]] if d.get("user") == steamid64 else []
    except (OSError, ValueError, KeyError, TypeError):
        return []
    for w in items:
        if w.on_sale and w.discount_end and w.discount_end < time.time():
            w.final, w.final_fmt, w.discount, w.sale_since = w.original, w.original_fmt, 0, 0
    return items


def load_wishlist(steamid64: str, progress: Callable[[int, int], None] | None = None, get=_get,
                  history: PriceHistory | None = None) -> tuple[list[WishItem], list[WishItem]]:
    """(danh sách ước kèm giá, các game vừa có đợt giảm giá mới để báo cho người dùng)."""
    raw = fetch_wishlist(steamid64, get=get)
    if progress:
        progress(1, len(raw) + 1)
    info = fetch_items([str(r["appid"]) for r in raw], get=get,
                       progress=(lambda d, t: progress(d + 1, t + 1)) if progress else None) if raw else {}
    items = []
    for r in raw:
        w = info.get(str(r["appid"])) or WishItem(appid=str(r["appid"]))
        w.date_added, w.priority = int(r.get("date_added") or 0), int(r.get("priority") or 0)
        items.append(w)
    alerts = (history or PriceHistory()).update(items)
    items.sort(key=lambda w: (not w.on_sale, -w.discount, w.name.casefold()))
    return items, alerts
