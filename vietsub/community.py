"""Tra tình trạng tiếng Việt của game:
- Steam có sẵn tiếng Việt chính thức không (API công khai của cửa hàng Steam).
- Các nhóm Việt hóa cộng đồng đã có bản dịch chưa, của nhóm nào, miễn phí hay trả phí.

App chỉ đọc danh sách công khai của các nhóm và mở trang của họ: không tải hộ, không phát tán lại bản dịch.
Danh sách được lưu đệm trong <data_dir>/community/ để không gọi mạng mỗi lần mở app.
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import __version__
from .paths import data_dir

USER_AGENT = f"GameVietsub/{__version__} (+https://github.com/Bin2411/GameVietsub)"
CATALOG_TTL = 24 * 3600          # làm mới danh sách các nhóm mỗi ngày
STEAM_TTL = 14 * 24 * 3600       # ngôn ngữ trên Steam ít thay đổi


@dataclass(frozen=True)
class Group:
    key: str
    name: str
    site: str
    domains: tuple[str, ...]
    trusted: bool
    note: str


# Các nhóm được app tra cứu. "trusted": nhóm có trang chính thức, chỉ phát hành bản dịch (không phát tán game).
GROUPS: dict[str, Group] = {g.key: g for g in (
    Group("canhcut", "Cánh Cụt Team", "https://canhcutteam.com/", ("canhcutteam.com",), True,
          "Cài qua launcher của nhóm; cần sở hữu game gốc."),
    Group("redteam", "The Red Team", "https://theredteam.vn/viet-hoa", ("theredteam.vn",), True,
          "Mọi bản Việt hóa đều miễn phí; chỉ tải từ trang/Discord/Facebook chính thức của nhóm."),
    Group("mvh", "Mê Việt Hóa", "https://meviethoa.com/", ("meviethoa.com",), True,
          "Có bản miễn phí và bản VIP."),
    Group("tmc", "Tổ Mèo Cam", "https://tomeocam.vn/game/", ("tomeocam.vn",), True,
          "Cài qua launcher của nhóm, miễn phí."),
)}


@dataclass
class Translation:
    group: str                 # khóa trong GROUPS
    title: str
    url: str
    appid: str = ""            # mã game Steam nếu nhóm ghi rõ
    free: bool | None = None   # None: không rõ
    note: str = ""
    updated: float = 0.0       # lần cuối nhóm sửa bài / bản dịch (unix), nếu danh sách có ghi

    @property
    def group_name(self) -> str:
        return GROUPS[self.group].name if self.group in GROUPS else self.group


@dataclass
class Match:
    translation: Translation
    exact: bool                # True: trùng mã game Steam hoặc trùng tên; False: trùng tên khi bỏ hậu tố phiên bản


@dataclass
class VNStatus:
    official: bool | None = None          # Steam có tiếng Việt chính thức; None: chưa tra được
    matches: list[Match] = field(default_factory=list)

    @property
    def category(self) -> str:
        """steam | free | paid | none | unknown"""
        if self.official:
            return "steam"
        if any(m.translation.free is not False for m in self.matches):
            return "free"
        if self.matches:
            return "paid"
        return "none" if self.official is False else "unknown"

    def summary(self) -> str:
        cat = self.category
        groups = ", ".join(dict.fromkeys(m.translation.group_name for m in self.matches))
        if cat == "steam":
            return "Steam có sẵn tiếng Việt" + (f" (còn có bản của {groups})" if groups else "")
        if cat == "free":
            return f"Có bản Việt hóa miễn phí: {groups}"
        if cat == "paid":
            return f"Có bản Việt hóa trả phí: {groups}"
        if cat == "none":
            return "Chưa có bản Việt hóa nào"
        return "Chưa tra được"


# ---------------------------------------------------------------- chuẩn hóa tên để so khớp

_EDITIONS = re.compile(
    r"\b(remastered|remaster|definitive|ultimate|complete|enhanced|deluxe|anniversary|goty|game of the year|"
    r"directors cut|director s cut|special|gold|premium|standard|redux|hd|edition|collection|the)\b")
_VI_WORDS = re.compile(r"\b(viet hoa|viet ngu|tieng viet|vietsub)\b")
_CONSOLE = re.compile(r"[- ](switch|ps4|ps5|wii|wiiu|3ds|nds|psp|psvita|vita|xbox|android|ios|gba|nes|snes)$")


def norm_name(s: str) -> str:
    s = re.sub(r"[™®©℠]", "", html.unescape(s)).replace("&", " and ")
    s = unicodedata.normalize("NFKD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = _VI_WORDS.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def loose_name(s: str) -> str:
    n = _EDITIONS.sub(" ", norm_name(s))
    return re.sub(r"\s+", " ", n).strip()


def slug_to_name(slug: str) -> str:
    return slug.strip("/").rsplit("/", 1)[-1].replace("-", " ")


# ---------------------------------------------------------------- mạng

def _get(url: str, timeout: float = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "vi,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _get_json(url: str, timeout: float = 20):
    return json.loads(_get(url, timeout))


# ---------------------------------------------------------------- đọc danh sách từng nhóm

def _wp_time(s: str) -> float:
    try:
        return time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError):
        return 0.0


def fetch_mvh(get_json=_get_json) -> list[Translation]:
    """Mê Việt Hóa: WordPress REST API công khai, mỗi bài có mã game Steam (_mvh_steam_appid)."""
    free_ids = {c["id"] for c in get_json("https://meviethoa.com/wp-json/wp/v2/categories?per_page=100"
                                          "&_fields=id,slug") if "free" in c.get("slug", "")}
    out: list[Translation] = []
    for page in range(1, 40):
        try:
            posts = get_json("https://meviethoa.com/wp-json/wp/v2/posts?per_page=100&page=%d"
                             "&_fields=id,link,title,categories,meta,modified" % page)
        except Exception:
            break  # hết trang: WordPress trả lỗi 400
        if not posts:
            break
        for p in posts:
            meta = p.get("meta") or {}
            title = html.unescape(re.sub(r"<[^>]+>", "", (p.get("title") or {}).get("rendered", "")))
            title = re.split(r"\s+[–-]\s+", title)[0]
            title = re.sub(r"\s*vi[ệe]t\s*h[oó][áa]\s*$", "", title, flags=re.I).strip() or title
            cats = set(p.get("categories") or [])
            out.append(Translation("mvh", title, p.get("link", ""), str(meta.get("_mvh_steam_appid") or ""),
                                   free=bool(cats & free_ids) if free_ids else None,
                                   note="" if cats & free_ids else "Bản VIP",
                                   updated=_wp_time(p.get("modified", ""))))
        if len(posts) < 100:
            break
    return out


def fetch_canhcut(get=_get) -> list[Translation]:
    """Cánh Cụt Team: sitemap công khai, trang game dạng /games/<slug>/ (mã Steam xác minh khi khớp tên)."""
    xml = get("https://canhcutteam.com/sitemap.xml")
    urls = re.findall(r"<loc>(https://canhcutteam\.com/games/[^/<]+/)</loc>", xml)
    return [Translation("canhcut", slug_to_name(u).title(), u, free=True) for u in dict.fromkeys(urls)]


def canhcut_appid(url: str, get=_get) -> str:
    m = re.search(r"store\.steampowered\.com/app/(\d+)", get(url))
    return m.group(1) if m else ""


def fetch_tmc(get=_get) -> list[Translation]:
    """Tổ Mèo Cam: sitemap công khai, trang game dạng /game/<slug>/ (bỏ các bản cho máy console)."""
    xml = get("https://tomeocam.vn/sitemap.xml")
    out = []
    for u in dict.fromkeys(re.findall(r"<loc>(https://tomeocam\.vn/game/[^/<]+/)</loc>", xml)):
        name = slug_to_name(u)
        if _CONSOLE.search(name):
            continue
        out.append(Translation("tmc", re.sub(r" pc$", "", name).title(), u, free=True))
    return out


_RT_ITEM = re.compile(r'\{\s*name:\s*"((?:[^"\\]|\\.)*)",\s*link:\s*"([^"]+)"[^}]*?platform:\s*\[([^\]]*)\]')


def fetch_redteam(get=_get) -> list[Translation]:
    """The Red Team: danh sách game nhúng trong trang Kho Việt Hóa (mảng `games`)."""
    page = get("https://theredteam.vn/viet-hoa-page-1")
    out = []
    for name, link, plats in _RT_ITEM.findall(page):
        plats = plats.upper()
        if plats and not any(p in plats for p in ("PC", "STEAM", "EPIC")):
            continue
        name = json.loads(f'"{name}"')
        out.append(Translation("redteam", name, "https://theredteam.vn/" + link.lstrip("/"), free=True))
    return out


FETCHERS = {"mvh": fetch_mvh, "canhcut": fetch_canhcut, "tmc": fetch_tmc, "redteam": fetch_redteam}


# ---------------------------------------------------------------- bộ nhớ đệm

def cache_dir() -> Path:
    p = data_dir() / "community"
    p.mkdir(parents=True, exist_ok=True)
    return p


_LOCK = threading.RLock()        # nhiều luồng cùng tra: mỗi lúc chỉ một luồng đọc / ghi file đệm


def _load(name: str) -> dict:
    p = cache_dir() / name
    try:
        with _LOCK:
            return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(name: str, data: dict) -> None:
    p = cache_dir() / name
    tmp = p.with_suffix(".tmp")
    with _LOCK:                  # ghi ra file tạm rồi đổi tên: đóng app giữa chừng không làm hỏng file đệm
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)


def _put(name: str, key: str, value) -> None:
    """Ghi một mục vào file đệm, giữ nguyên các mục luồng khác vừa ghi."""
    with _LOCK:
        data = _load(name)
        data[key] = value
        _save(name, data)


class Catalog:
    """Danh sách bản Việt hóa của mọi nhóm, kèm chỉ mục theo mã Steam và theo tên."""

    def __init__(self, items: list[Translation], errors: dict[str, str] | None = None, fetched: float = 0):
        self.items, self.errors, self.fetched = items, errors or {}, fetched
        self.by_appid: dict[str, list[Translation]] = {}
        self.by_name: dict[str, list[Translation]] = {}
        self.by_loose: dict[str, list[Translation]] = {}
        for t in items:
            if t.appid:
                self.by_appid.setdefault(t.appid, []).append(t)
            self.by_name.setdefault(norm_name(t.title), []).append(t)
            self.by_loose.setdefault(loose_name(t.title), []).append(t)

    @classmethod
    def load(cls, refresh: bool = False, log=lambda m: None, offline: bool = False) -> "Catalog":
        """offline: chỉ dùng danh sách đã lưu trên máy, dù đã cũ."""
        data = _load("catalog.json")
        old = {k: [Translation(**t) for t in v] for k, v in (data.get("groups") or {}).items()}
        fresh = time.time() - data.get("fetched", 0) < CATALOG_TTL
        errors: dict[str, str] = {}
        if not offline and (refresh or not fresh or set(old) != set(FETCHERS)):
            def run(key):
                try:
                    return key, FETCHERS[key](), None
                except Exception as e:  # một nhóm lỗi mạng thì giữ danh sách cũ của nhóm đó
                    return key, None, f"{type(e).__name__}: {e}"[:200]
            with ThreadPoolExecutor(4) as ex:
                for key, items, err in ex.map(run, FETCHERS):
                    if items:
                        old[key] = items
                    else:
                        errors[key] = err or "danh sách trống"
                        log(f"Không đọc được danh sách của {GROUPS[key].name}: {errors[key]}")
            data = {"fetched": time.time(), "groups": {k: [asdict(t) for t in v] for k, v in old.items()},
                    "verified": data.get("verified", {})}
            _save("catalog.json", data)
        cat = cls([t for v in old.values() for t in v], errors, data.get("fetched", 0))
        cat.verified = data.get("verified", {})
        return cat

    def lookup(self, name: str, appid: str = "", verify=canhcut_appid) -> list[Match]:
        found: dict[str, Match] = {}

        def add(t: Translation, exact: bool):
            if t.url not in found or (exact and not found[t.url].exact):
                found[t.url] = Match(t, exact)

        for t in self.by_appid.get(appid, []) if appid else []:
            add(t, True)
        for t in self.by_name.get(norm_name(name), []):
            if not (appid and t.appid and t.appid != appid):
                add(t, True)
        loose = loose_name(name)
        for t in self.by_loose.get(loose, []) if loose else []:
            if not (appid and t.appid and t.appid != appid):
                add(t, False)
        # Cánh Cụt ghi mã Steam trên trang game: xác minh để không nhầm hai game trùng tên
        if appid and verify:
            for url, m in list(found.items()):
                if m.translation.group == "canhcut" and not m.translation.appid:
                    vid = getattr(self, "verified", {}).get(url)
                    if vid is None:
                        try:
                            vid = verify(url)
                        except Exception:
                            continue
                        self.verified = {**getattr(self, "verified", {}), url: vid}
                        with _LOCK:
                            data = _load("catalog.json")
                            data.setdefault("verified", {})[url] = vid
                            _save("catalog.json", data)
                    if vid and vid != appid:
                        del found[url]
                    elif vid == appid:
                        m.exact = True
        return sorted(found.values(), key=lambda m: (not m.exact, m.translation.free is False,
                                                     m.translation.group_name))


# ---------------------------------------------------------------- tiếng Việt chính thức trên Steam

def steam_languages(appid: str, get_json=_get_json) -> list[str] | None:
    data = get_json(f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic&l=english")
    entry = data.get(str(appid)) or {}
    if not entry.get("success"):
        return None
    raw = entry.get("data", {}).get("supported_languages", "") or ""
    raw = re.sub(r"<[^>]+>|\*|languages with full audio support", "", raw)
    return [x.strip() for x in raw.split(",") if x.strip()]


def official_vietnamese(appid: str, refresh: bool = False, get_json=_get_json) -> bool | None:
    if not appid:
        return None
    cache = _load("steam_languages.json")
    hit = cache.get(appid)
    if hit and not refresh and time.time() - hit.get("t", 0) < STEAM_TTL:
        return hit.get("vi")
    try:
        langs = steam_languages(appid, get_json)
    except Exception:
        return hit.get("vi") if hit else None
    vi = None if langs is None else any(l.lower().startswith("vietnamese") for l in langs)
    _put("steam_languages.json", appid, {"t": time.time(), "vi": vi})
    return vi


def _offline(_url: str) -> str:
    raise OSError("chỉ dùng dữ liệu đã lưu")


def cached_statuses(games, catalog: Catalog) -> dict[str, "VNStatus"]:
    """Tình trạng tiếng Việt theo dữ liệu đã lưu trên máy, dù cũ (không gọi mạng): để hiện ngay khi mở app.
    Game chưa tra lần nào thì không có trong kết quả."""
    langs, out = _load("steam_languages.json"), {}
    for g in games:
        if g.appid and g.appid not in langs:
            continue
        out[g.key] = VNStatus(official=langs[g.appid].get("vi") if g.appid else None,
                              matches=catalog.lookup(g.name, g.appid, verify=_offline))
    return out


def status_for(name: str, appid: str, catalog: Catalog | None) -> VNStatus:
    st = VNStatus(official=official_vietnamese(appid) if appid else None)
    if catalog:
        st.matches = catalog.lookup(name, appid)
    return st
