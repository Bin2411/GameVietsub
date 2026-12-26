"""Tin cập nhật của game từ Steam (thông báo chính thức của nhà phát triển: bản vá, sự kiện, nội dung mới).

Dùng API tin tức công khai của Steam (không cần đăng nhập). Tin được lưu đệm vài giờ trên máy;
tin nào người dùng chưa xem được đánh dấu "mới" để hiện thông báo.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .paths import data_dir
from .pool import pmap

API = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
CACHE_HOURS = 3
NEW_DAYS = 14          # lần đầu chạy: tin trong 14 ngày gần nhất coi là "mới"
_PATCH = re.compile(r"\b(patch|hotfix|update|bản vá|cập nhật|v?\d+\.\d+(\.\d+)*)\b", re.I)


@dataclass
class NewsItem:
    appid: str
    gid: str
    title: str
    url: str
    date: int
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    game: str = ""

    @property
    def is_patch(self) -> bool:
        return "patchnotes" in self.tags or bool(_PATCH.search(self.title))


def clean_text(text: str, limit: int = 260) -> str:
    """Bỏ BBCode/HTML của bài đăng Steam, gom khoảng trắng, cắt ngắn."""
    t = re.sub(r"\[/?[a-zA-Z0-9*]+(=[^\]]*)?\]", " ", text or "")
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\{STEAM_CLAN_IMAGE\}\S*", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = html.unescape(t).replace("�", "'")
    # Steam bỏ xuống dòng khi rút gọn nên các câu dính vào nhau ("Patch NotesFixed ..."): chèn lại khoảng trắng
    t = re.sub(r"(?<=[a-z0-9\.\!\?\)\:])(?=[A-Z][a-z])", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"


def _cache_dir() -> Path:
    p = data_dir() / "steamcache" / "news"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _fetch(appid: str, count: int, timeout: float) -> list[NewsItem]:
    q = urllib.parse.urlencode({"appid": appid, "count": count, "maxlength": 600, "format": "json",
                                "feeds": "steam_community_announcements"})
    req = urllib.request.Request(f"{API}?{q}", headers={"User-Agent": "GameVietsub/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    out = []
    for n in data.get("appnews", {}).get("newsitems", []):
        url = n.get("url", "")
        if "steamstore-a.akamaihd.net/news/externalpost/steam_community_announcements/" in url:
            url = f"https://store.steampowered.com/news/app/{appid}/view/{n.get('gid')}"
        out.append(NewsItem(appid=str(appid), gid=str(n.get("gid", "")), title=html.unescape(n.get("title", "")),
                            url=url, date=int(n.get("date", 0) or 0), summary=clean_text(n.get("contents", "")),
                            tags=list(n.get("tags", []) or [])))
    return out


def news_for(appid: str, count: int = 6, timeout: float = 8.0, refresh: bool = False,
             fetch: Callable[[str, int, float], list[NewsItem]] | None = None) -> list[NewsItem]:
    """Tin mới nhất của một game (có lưu đệm). Lỗi mạng thì trả về bản đệm cũ (nếu có)."""
    if not appid:
        return []
    cf = _cache_dir() / f"{appid}.json"
    cached = None
    try:
        cached = json.loads(cf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if cached and not refresh and time.time() - cached.get("fetched", 0) < CACHE_HOURS * 3600:
        return [NewsItem(**d) for d in cached.get("items", [])]
    try:
        items = (fetch or _fetch)(appid, count, timeout)
    except Exception:
        return [NewsItem(**d) for d in (cached or {}).get("items", [])]
    try:
        cf.write_text(json.dumps({"fetched": time.time(), "items": [asdict(i) for i in items]}, ensure_ascii=False),
                      encoding="utf-8")
    except OSError:
        pass
    return items


# ---------------------------------------------------------------- đã xem / chưa xem

class SeenStore:
    """Nhớ tin mới nhất người dùng đã xem của từng game."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "news_seen.json"
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        self.first_run = not d
        self.baseline = int(d.get("_baseline") or time.time() - NEW_DAYS * 86400)
        self.seen: dict[str, int] = {k: int(v) for k, v in d.get("apps", {}).items()}
        if self.first_run:
            self._save()

    def is_new(self, item: NewsItem) -> bool:
        return item.date > self.seen.get(item.appid, self.baseline)

    def mark_seen(self, appid: str, upto: int | None = None) -> None:
        self.seen[appid] = max(self.seen.get(appid, 0), int(upto or time.time()))
        self._save()

    def mark_all(self, items: list[NewsItem]) -> None:
        for i in items:
            self.seen[i.appid] = max(self.seen.get(i.appid, 0), i.date)
        self._save()

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps({"_baseline": self.baseline, "apps": self.seen}), encoding="utf-8")
        except OSError:
            pass


def library_news(games, progress: Callable[[int, int], None] | None = None, max_age_days: int = 30,
                 refresh: bool = False, fetch=None) -> list[NewsItem]:
    """Tin trong `max_age_days` ngày gần nhất của mọi game trong thư viện, mới nhất trước."""
    games = [g for g in games if getattr(g, "appid", "")]
    cutoff = time.time() - max_age_days * 86400
    out: list[NewsItem] = []
    work = pmap(lambda g: news_for(g.appid, refresh=refresh, fetch=fetch), games, workers=8)
    for i, (g, items) in enumerate(work, 1):
        out += _recent(g, items, cutoff)
        if progress:
            progress(i, len(games))
    out.sort(key=lambda n: -n.date)
    return out


def _recent(g, items: list[NewsItem], cutoff: float) -> list[NewsItem]:
    out = [n for n in items if n.date >= cutoff]
    for n in out:
        n.game = g.name
    return out


def cached_library_news(games, max_age_days: int = 30) -> list[NewsItem]:
    """Tin đã lưu trên máy từ lần trước, dù cũ (không gọi mạng): để hiện ngay khi mở app."""
    cutoff, out, d = time.time() - max_age_days * 86400, [], _cache_dir()
    for g in games:
        if not getattr(g, "appid", ""):
            continue
        try:
            items = [NewsItem(**x) for x in json.loads((d / f"{g.appid}.json").read_text(encoding="utf-8"))["items"]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out += _recent(g, items, cutoff)
    return sorted(out, key=lambda n: -n.date)
