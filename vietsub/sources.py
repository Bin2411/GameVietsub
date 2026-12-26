"""Bản Việt hóa dạng mod và của cộng đồng: Nexus Mods, Steam Workshop, hướng dẫn trên Steam Community.

Các nhóm Việt hóa lớn đã có trong community.py; ở đây là những bản do người chơi tự đăng lên các nền tảng mod.
Chỉ tra cho game đang xem (không quét cả thư viện) và lưu kết quả vài ngày để không gửi nhiều yêu cầu.

- Nexus Mods: API GraphQL công khai (không cần key), lọc mod có ngôn ngữ "Vietnamese".
- Steam Workshop: trang tìm kiếm của Steam chứa sẵn dữ liệu JSON (valve-ssr-data).
- Hướng dẫn Steam: trang tìm hướng dẫn của game, chỉ giữ bài có tiêu đề nói về tiếng Việt.
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import asdict, dataclass

from .community import USER_AGENT, _load, _put, norm_name
from .pool import pmap

SOURCES_TTL = 3 * 24 * 3600
NEXUS_GQL = "https://api.nexusmods.com/v2/graphql"

SITES = {"nexus": "Nexus Mods", "workshop": "Steam Workshop", "guide": "Hướng dẫn Steam"}

# Dấu hiệu tiếng Việt trong tiêu đề/mô tả (đã bỏ dấu, viết thường bằng norm_name)
_VI_MARK = re.compile(r"\b(vietnamese|viet hoa|viethoa|tieng viet|viet ngu|vietsub|vietnam|ban viet)\b|\bvh\b|\bvn\b")
# Tiêu đề kiểu bản dịch cả game (đưa lên đầu), so với bản dịch của một mod khác
_FULL = re.compile(r"\b(translation|traslation|translated|ban dich|localization|localisation|viet hoa|tieng viet|language pack|ngon ngu)\b")


@dataclass
class ModSource:
    site: str            # nexus | workshop | guide
    title: str
    url: str
    author: str = ""
    popularity: int = 0  # lượt tải / người theo dõi / lượt đánh giá tùy nền tảng
    updated: float = 0.0
    summary: str = ""
    full_game: bool = False

    @property
    def site_name(self) -> str:
        return SITES.get(self.site, self.site)

    @property
    def popularity_text(self) -> str:
        unit = {"nexus": "lượt tải", "workshop": "người đăng ký", "guide": "lượt đánh giá"}.get(self.site, "")
        return f"{self.popularity:,} {unit}".replace(",", ".") if self.popularity else ""


def _n(s: str) -> str:
    """Như community.norm_name nhưng giữ lại các chữ "viet hoa", "tieng viet" (norm_name bỏ chúng đi để so tên)."""
    s = unicodedata.normalize("NFKD", html.unescape(s or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.]+", " ", s)).strip(" .")


def is_vietnamese(*texts: str) -> bool:
    return any(_VI_MARK.search(_n(t)) for t in texts)


_FILLER = re.compile(r"\b(for|by|boi|ban|mod|of|the|and|v?\d+(\.\d+)*|ai|full|patch|fix|update)\b")


def is_full_game(title: str, game: str) -> bool:
    """Bản dịch cả game ("Stardew Valley - Vietnamese", "DST Vietnamese Localization", "Viet hoa Terraria")
    chứ không phải bản dịch cho một mod khác ("Stardew Valley Expanded Vietnamese", "Frieren ... Translation")."""
    g, t = _n(re.sub(r"[™®©]", "", game)).replace(".", " "), _n(title).replace(".", " ")
    g, t = re.sub(r"\s+", " ", g).strip(), re.sub(r"\s+", " ", t).strip()
    if not g:
        return False
    keep = [w for w in g.split() if len(w) > 1 and w not in ("the", "of", "and")]
    abbr = "".join(w[0] for w in keep) if len(keep) >= 3 else ""
    words = t.split()
    if not (f" {g} " in f" {t} " or (abbr and abbr in words)):
        return False
    rest = f" {t} ".replace(f" {g} ", " ")
    if abbr:
        rest = re.sub(rf"\b{abbr}\b", " ", rest)
    rest = _FILLER.sub(" ", _VI_MARK.sub(" ", rest))
    return not rest.strip() or bool(_FULL.search(t) and len(rest.split()) <= 3)


def _rank(items: list[ModSource], game: str = "") -> list[ModSource]:
    for it in items:
        it.full_game = is_full_game(it.title, game)
    order = {"nexus": 0, "workshop": 1, "guide": 2}
    return sorted(items, key=lambda m: (not m.full_game, order.get(m.site, 9), -m.popularity))


# ---------------------------------------------------------------- mạng

# Steam Community chặn khoảng 5 giây (lỗi 429) nếu gửi dồn dập, nhất là trang Workshop (khoảng 20 yêu cầu liền nhau).
_GAPS = {"workshop": 0.6, "guide": 0.3}      # giây giữa hai yêu cầu cùng loại, tính chung mọi luồng
_BLOCK_WAIT = 5.5
_gate = threading.Lock()
_next: dict[str, float] = {}


def _wait_turn(kind: str) -> None:
    with _gate:
        at = max(time.monotonic(), _next.get(kind, 0.0))
        _next[kind] = at + _GAPS[kind]
    time.sleep(max(0.0, at - time.monotonic()))


def _refused(e: Exception) -> bool:
    """Lỗi tạm thời (mất mạng, bị chặn vì gửi nhiều yêu cầu). Lỗi khác của trang, vd. 500 ở game không có
    Workshop, là cố định: coi như không có kết quả để khỏi tra lại mỗi lần mở app."""
    return e.code in (403, 429) if isinstance(e, urllib.error.HTTPError) else True


def _get(url: str, timeout: float = 20, tries: int = 4) -> str:
    kind = "workshop" if "/workshop/" in url else "guide"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
    while True:
        _wait_turn(kind)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            tries -= 1
            if e.code != 429 or tries <= 0:
                raise
            with _gate:                      # bị chặn: mọi luồng cùng chờ rồi tra tiếp
                _next[kind] = max(_next.get(kind, 0.0), time.monotonic() + _BLOCK_WAIT)


def _post_json(url: str, payload: dict, timeout: float = 20) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------- Nexus Mods

_GAMES_Q = "query($n:String!){ games(filter:{name:[{value:$n,op:WILDCARD}]}){ nodes{ name domainName } } }"
_MODS_Q = """query($d:String!){
  lang: mods(filter:{gameDomainName:[{value:$d}], languageName:[{value:"Vietnamese"}]},
             sort:{endorsements:{direction:DESC}}, count:12){ nodes{ ...f } }
  named: mods(filter:{gameDomainName:[{value:$d}], name:[{value:"vietnamese",op:WILDCARD}]},
              sort:{endorsements:{direction:DESC}}, count:12){ nodes{ ...f } }
}
fragment f on Mod { modId name summary author downloads endorsements updatedAt game{ domainName } }"""


def nexus_domain(name: str, post=_post_json) -> str | None:
    """Tên game trên Steam -> tên miền game trên Nexus (vd. "Stardew Valley" -> "stardewvalley")."""
    q = re.sub(r"[™®©:]", " ", name).split(" - ")[0]
    q = re.sub(r"\s+", " ", q).strip()
    nodes = (post(NEXUS_GQL, {"query": _GAMES_Q, "variables": {"n": q}}).get("data") or {}) \
        .get("games", {}).get("nodes", [])
    want = norm_name(name)
    for n in nodes:                                    # trùng tên (bỏ dấu câu) trước
        if norm_name(n["name"]) == want:
            return n["domainName"]
    want_q = norm_name(q)
    for n in nodes:
        if norm_name(n["name"]) == want_q:
            return n["domainName"]
    return None


def nexus_mods(name: str, post=_post_json) -> list[ModSource]:
    dom = nexus_domain(name, post)
    if not dom:
        return []
    data = post(NEXUS_GQL, {"query": _MODS_Q, "variables": {"d": dom}}).get("data") or {}
    seen, out = set(), []
    for part in ("lang", "named"):
        for m in (data.get(part) or {}).get("nodes", []):
            if m["modId"] in seen:
                continue
            seen.add(m["modId"])
            if part == "named" and not is_vietnamese(m.get("name", ""), m.get("summary", "")):
                continue
            ts = 0.0
            try:
                ts = time.mktime(time.strptime(m.get("updatedAt", "")[:19], "%Y-%m-%dT%H:%M:%S"))
            except (ValueError, TypeError):
                pass
            out.append(ModSource("nexus", m["name"], f"https://www.nexusmods.com/{dom}/mods/{m['modId']}",
                                 m.get("author") or "", int(m.get("downloads") or 0), ts,
                                 (m.get("summary") or "")[:300]))
    return out


# ---------------------------------------------------------------- Steam Workshop

def _walk(o):
    """Duyệt mọi dict trong dữ liệu; chuỗi trông như JSON (Steam lồng JSON trong chuỗi) được giải mã tiếp."""
    if isinstance(o, str):
        if o[:1] in "{[" and len(o) > 20:
            try:
                o = json.loads(o)
            except ValueError:
                return
        else:
            return
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def parse_workshop(page: str) -> list[dict]:
    m = re.search(r'<script[^>]*id="valve-ssr-data"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return []
    try:
        root = json.loads(m.group(1))
    except ValueError:
        return []
    out, seen = [], set()
    for d in _walk(root):
        pid = d.get("publishedfileid")
        if pid and "title" in d and pid not in seen:
            seen.add(pid)
            out.append(d)
    return out


def workshop_items(appid: str, get=_get) -> list[ModSource]:
    if not appid:
        return []
    out, seen, err = [], set(), None
    for q in ("vietnamese", "việt hóa"):
        url = ("https://steamcommunity.com/workshop/browse/?" +
               urllib.parse.urlencode({"appid": appid, "searchtext": q, "browsesort": "textsearch",
                                       "section": "readytouseitems"}))
        try:
            page = get(url)
        except Exception as e:
            if _refused(e):
                err = e
                break
            continue
        for d in parse_workshop(page):
            pid = str(d["publishedfileid"])
            if pid in seen or str(d.get("consumer_appid", appid)) != str(appid):
                continue
            title, desc = d.get("title", ""), d.get("short_description", "") or d.get("file_description", "")
            if not is_vietnamese(title, desc[:400]):
                continue
            seen.add(pid)
            out.append(ModSource("workshop", title, f"https://steamcommunity.com/sharedfiles/filedetails/?id={pid}",
                                 "", int(d.get("lifetime_subscriptions") or d.get("subscriptions") or 0),
                                 float(d.get("time_updated") or 0), desc[:300]))
    if err and not out:          # báo lỗi để không lưu nhầm là "không có"
        raise err
    return out


# ---------------------------------------------------------------- hướng dẫn trên Steam Community

_GUIDE = re.compile(r'filedetails/\?id=(\d+)[^"]*"[^>]*data-publishedfileid="\d+".*?'
                    r'<div class="workshopItemTitle[^"]*">([^<]+)</div>(.*?)(?=filedetails/\?id=|\Z)', re.S)


def parse_guides(page: str) -> list[tuple[str, str, str]]:
    out = []
    for pid, title, rest in _GUIDE.findall(page):
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", rest))[:300]
        out.append((pid, html.unescape(title).strip(), html.unescape(desc).strip()))
    return out


def steam_guides(appid: str, get=_get) -> list[ModSource]:
    if not appid:
        return []
    out, seen, err = [], set(), None
    for q in ("việt hóa", "vietnamese", "tiếng việt"):
        url = (f"https://steamcommunity.com/app/{appid}/guides/?" +
               urllib.parse.urlencode({"searchText": q, "browsefilter": "toprated", "browsesort": "toprated"}))
        try:
            page = get(url)
        except Exception as e:
            if _refused(e):
                err = e
                break
            continue
        for pid, title, desc in parse_guides(page):
            if pid in seen or not is_vietnamese(title):     # chỉ tin tiêu đề: mô tả hay nhắc "Vietnam" vu vơ
                continue
            seen.add(pid)
            out.append(ModSource("guide", title, f"https://steamcommunity.com/sharedfiles/filedetails/?id={pid}",
                                 summary=desc))
    if err and not out:
        raise err
    return out


# ---------------------------------------------------------------- gộp + bộ nhớ đệm

def _is_fresh(key: str, hit: dict) -> bool:
    """Hạn dùng rải từ 3 đến 6 ngày tùy game, để cả thư viện không hết hạn cùng một lúc."""
    return time.time() - hit.get("t", 0) < SOURCES_TTL * (1 + zlib.crc32(key.encode()) % 100 / 100)


def cached_all(games) -> tuple[dict[str, list[ModSource]], set[str]]:
    """Kết quả đã lưu của nhiều game, dù cũ (không gọi mạng): ({khóa game: bản mod}, khóa các game đã hết hạn)."""
    cache, out, stale = _load("sources.json"), {}, set()
    for g in games:
        key = g.appid or norm_name(g.name)
        hit = cache.get(key)
        if hit:
            out[g.key] = [ModSource(**x) for x in hit.get("items", [])]
            if not _is_fresh(key, hit):
                stale.add(g.key)
    return out, stale


def find_sources(name: str, appid: str = "", refresh: bool = False, fetchers=None) -> tuple[list[ModSource], dict]:
    """Trả về (danh sách nguồn đã xếp hạng, lỗi theo từng nền tảng). Kết quả lưu SOURCES_TTL giây."""
    key = appid or norm_name(name)
    cache = _load("sources.json")
    hit = cache.get(key)
    if hit and not refresh and fetchers is None and _is_fresh(key, hit):
        return [ModSource(**x) for x in hit.get("items", [])], {}
    fetchers = fetchers or {"nexus": lambda: nexus_mods(name),
                            "workshop": lambda: workshop_items(appid),
                            "guide": lambda: steam_guides(appid)}
    items, errors = [], {}

    def run(k):
        try:
            return k, fetchers[k](), None
        except Exception as e:
            return k, [], f"{type(e).__name__}: {e}"[:160]

    for _k, (k, got, err) in pmap(run, list(fetchers), workers=3):
        items += got
        if err:
            errors[k] = err
    items = _rank(items, name)
    if not errors or items:                       # lỗi mạng hoàn toàn thì không ghi đè kết quả cũ
        _put("sources.json", key, {"t": time.time(), "items": [asdict(x) for x in items]})
    elif hit:
        return [ModSource(**x) for x in hit.get("items", [])], errors
    return items, errors
