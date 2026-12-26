"""Bản Việt hóa còn dùng được không: ngày cập nhật của bản dịch so với bản vá lớn / DLC mới nhất của game.

Hai mức:
- "outdated" (chắc chắn): trang của nhóm tự ghi bản dịch đã cũ (Cánh Cụt: "Game đã có bản mới hơn...",
  The Red Team: khung "BẢN VIỆT HÓA HIỆN ĐÃ OUTDATE").
- "maybe" (có thể đã cũ): game ra bản cập nhật lớn hoặc DLC (theo tin chính thức trên Steam) sau ngày bản dịch
  được cập nhật lần cuối. Bản vá nhỏ (hotfix) thường không làm hỏng bản dịch nên không tính.

Ngoài ra theo dõi thay đổi giữa các lần "Làm mới" (bản Việt hóa mới xuất hiện, vừa được cập nhật, vừa bị cũ)
để báo trong chuông thông báo.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from .community import Translation, _get, _load, _save

PAGE_TTL = 24 * 3600
GRACE = 3 * 24 * 3600          # bản dịch cập nhật trong vòng 3 ngày sau bản vá vẫn coi là theo kịp

_DLC = re.compile(r"\b(dlc|expansion|bản mở rộng|season pass|new chapter|chapter \d+|act \d+|"
                  r"out now|available now|now available|launches|major update|content update|"
                  r"free update|update \d+(\.\d+)?|version \d+\.\d+|v\d+\.\d+|patch \d+\.\d+|\d+\.\d+ update)\b", re.I)
_MINOR = re.compile(r"\b(hotfix|hot fix|hot-fix|bug ?fix|small patch|minor|fixes|sale|discount|giảm giá|"
                    r"twitch drops|stream|contest|giveaway|merch|soundtrack|survey|playtest|roadmap|"
                    r"coming soon|teaser|trailer|dev ?diary|showcase|winner)\b", re.I)


@dataclass
class PageInfo:
    updated: float = 0.0        # lần cuối nhóm cập nhật bản dịch (unix)
    outdated: bool = False      # nhóm tự ghi bản dịch đã cũ
    version: str = ""           # phiên bản bản dịch nếu nhóm ghi
    official_vi: bool = False   # trang ghi game đã có tiếng Việt chính thức


@dataclass
class Fresh:
    """Đánh giá cho một bản Việt hóa của một game."""
    title: str                  # tên nhóm / tên mod
    url: str
    status: str                 # ok | maybe | outdated | unknown
    updated: float = 0.0
    reason: str = ""
    version: str = ""


def _date(s: str) -> float:
    s = (s or "").strip()
    for part, fmt in ((s[:19], "%Y-%m-%dT%H:%M:%S"), (s[:10], "%Y-%m-%d"), (s, "%d/%m/%Y")):
        try:
            return time.mktime(time.strptime(part, fmt))
        except (ValueError, TypeError):
            continue
    return 0.0


def fmt_date(ts: float) -> str:
    return time.strftime("%d/%m/%Y", time.localtime(ts)) if ts else "?"


# ---------------------------------------------------------------- đọc trang game của từng nhóm

def parse_page(group: str, page: str) -> PageInfo:
    info = PageInfo()
    m = re.search(r'"dateModified"\s*:\s*"([^"]+)"', page)
    if m:
        info.updated = _date(m.group(1))
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S)))
    if group == "canhcut":
        info.outdated = bool(re.search(r"Game đã có bản mới hơn|bản Việt hóa đang được cập nhật", text, re.I))
        m = re.search(r"Bản Việt Hóa\s+([\w.\-]+)\s+Cập nhật\s+(\d{1,2}/\d{1,2}/\d{4})", text, re.I)
        if m:
            info.version = m.group(1)
            info.updated = info.updated or _date(m.group(2))
    elif group == "tmc":
        m = re.search(r"Bản Việt hóa\s+([\d][\w.\-]*)\s+Cập nhật\s+(\d{1,2}/\d{1,2}/\d{4})", text, re.I)
        if m:
            info.version = m.group(1)
            info.updated = _date(m.group(2)) or info.updated
        info.outdated = bool(re.search(r"bản Việt hóa (?:hiện )?đã cũ|chưa tương thích (?:với )?bản (?:game )?mới|"
                                       r"đang cập nhật theo bản game mới", text, re.I))
    elif group == "redteam":
        m = re.search(r'class="trt-download-freeze-zone([^"]*)"', page)
        cls = m.group(1) if m else ""
        info.official_vi = "is-official-vietnamese" in cls
        info.outdated = "is-frozen" in cls and not info.official_vi
    return info


def page_infos(translations: list[Translation], refresh: bool = False, get=None,
               log=lambda m: None) -> dict[str, PageInfo]:
    """Đọc trang game của các bản Việt hóa (song song, lưu đệm 1 ngày). Mê Việt Hóa lấy ngày từ API, không đọc."""
    cache = _load("pages.json")
    out: dict[str, PageInfo] = {}
    todo = []
    for t in translations:
        if t.group == "mvh":
            out[t.url] = PageInfo(updated=t.updated)
            continue
        hit = cache.get(t.url)
        if hit and not refresh and time.time() - hit.get("t", 0) < PAGE_TTL:
            out[t.url] = PageInfo(**hit["info"])
        else:
            todo.append(t)

    get = get or _get

    def run(t):
        try:
            return t, parse_page(t.group, get(t.url)), None
        except Exception as e:
            return t, None, e

    if todo:
        with ThreadPoolExecutor(4) as ex:
            for t, info, err in ex.map(run, todo):
                if info is None:
                    log(f"Không đọc được trang {t.url}: {err}")
                    if t.url in cache:
                        out[t.url] = PageInfo(**cache[t.url]["info"])
                    continue
                out[t.url] = info
                cache[t.url] = {"t": time.time(), "info": asdict(info)}
        _save("pages.json", cache)
    return out


# ---------------------------------------------------------------- bản vá lớn / DLC của game

_DLC_WORD = re.compile(r"\b(dlc|expansion|bản mở rộng|season pass)\b", re.I)
_SMALL_PATCH = re.compile(r"\b(patch|patch notes|patch version)\b", re.I)


def major_updates(news: list) -> list:
    """Tin chính thức trên Steam về bản cập nhật lớn hoặc DLC (mới nhất trước).
    "Patch Version 1.1.33404 Now Live" (bản vá sửa lỗi) không tính; "Update Notes Version 1.14", "Sea of Sorrow,
    Available Now", "DLC ... out now" thì tính."""
    out = []
    for n in news:
        title = n.title or ""
        if _MINOR.search(title) and not _DLC_WORD.search(title):
            continue
        if _SMALL_PATCH.search(title) and not _DLC_WORD.search(title) and not re.search(r"\bupdate\b", title, re.I):
            continue
        if _DLC.search(title):
            out.append(n)
    return sorted(out, key=lambda n: -n.date)


def assess(title: str, url: str, updated: float, outdated: bool, majors: list, version: str = "") -> Fresh:
    if outdated:
        return Fresh(title, url, "outdated", updated, "nhóm ghi bản Việt hóa đã cũ so với bản game mới, đang chờ "
                                                      "cập nhật", version)
    if not updated:
        return Fresh(title, url, "unknown", 0, "", version)
    newer = [n for n in majors if n.date > updated + GRACE]
    if newer:
        n = newer[0]
        kind = "DLC/bản mở rộng" if re.search(r"dlc|expansion|bản mở rộng|season pass", n.title, re.I) else \
            "bản cập nhật"
        return Fresh(title, url, "maybe", updated,
                     f"game có {kind} “{n.title[:70]}” ngày {fmt_date(n.date)}, sau lần cập nhật cuối của bản "
                     f"Việt hóa ({fmt_date(updated)})", version)
    return Fresh(title, url, "ok", updated, "", version)


def assess_game(matches: list, mods: list, infos: dict[str, PageInfo], news: list) -> list[Fresh]:
    """Đánh giá mọi bản Việt hóa của một game: bản của các nhóm và bản mod dịch cả game."""
    majors = major_updates(news)
    out = []
    for m in matches:
        t = m.translation
        info = infos.get(t.url, PageInfo(updated=t.updated))
        out.append(assess(t.group_name, t.url, info.updated or t.updated, info.outdated, majors, info.version))
    full = sorted((s for s in mods if s.full_game), key=lambda s: -s.popularity)[:2]   # 2 bản mod phổ biến nhất
    for s in full:
        out.append(assess(f"{s.site_name}: {s.title}", s.url, s.updated, False, majors))
    # chỉ đọc được vài tin gần nhất: bản dịch cũ hơn tin xa nhất thì không đủ căn cứ để nói "theo kịp bản game"
    oldest = min((n.date for n in news), default=0)
    for f in out:
        if f.status == "ok" and f.updated < oldest:
            f.status = "unknown"
    return out


def app_translation_note(game_updated: int, backup_time: float) -> str:
    """Game được Steam cập nhật sau khi app ghi bản Việt hóa: file có thể bị trả về tiếng Anh hoặc có chữ mới."""
    if game_updated and backup_time and game_updated > backup_time + 600:
        return (f"Game được Steam cập nhật ngày {fmt_date(game_updated)}, sau khi app Việt hóa "
                f"({fmt_date(backup_time)}): chữ mới (nếu có) còn tiếng Anh hoặc game đã trả về file gốc. Bấm "
                "\"Dịch lại\": phần đã dịch lấy từ bộ nhớ dịch (miễn phí), chỉ tốn tiền cho chữ mới.")
    return ""


# ---------------------------------------------------------------- thay đổi giữa các lần làm mới

@dataclass
class Change:
    key: str
    game: str
    kind: str          # new | updated | outdated
    title: str
    url: str
    date: float = field(default_factory=time.time)


def diff_known(key: str, game: str, fresh: list[Fresh], known: dict, deep: bool = True) -> list[Change]:
    """So với lần làm mới trước (known[key]); cập nhật known tại chỗ.
    deep: lần này đã tìm đầy đủ (có tra bản mod qua mạng). Chỉ báo "bản mới" khi lần trước cũng tra đầy đủ,
    tránh báo nhầm bản mod lần đầu được tìm thấy là bản vừa ra."""
    rec = known.get(key) or {}
    before = rec.get("items") if "items" in rec else (rec or None)
    was_deep = rec.get("deep", False) if "items" in rec else False
    now = {f.url: {"updated": f.updated, "status": f.status} for f in fresh}
    known[key] = {"items": {**(before or {}), **now} if not deep else now, "deep": deep or was_deep}
    if before is None:                      # lần đầu theo dõi game này: chỉ ghi nhận, không báo
        return []
    out = []
    for f in fresh:
        b = before.get(f.url)
        if b is None:
            if was_deep and deep:
                out.append(Change(key, game, "new", f.title, f.url))
        elif f.updated and f.updated > (b.get("updated") or 0) + 3600:
            out.append(Change(key, game, "updated", f.title, f.url, f.updated))
        elif f.status == "outdated" and b.get("status") != "outdated":
            out.append(Change(key, game, "outdated", f.title, f.url))
    return out


def load_known() -> dict:
    return _load("known.json")


def save_known(known: dict) -> None:
    _save("known.json", known)


def change_text(c: Change) -> tuple[str, str]:
    """(tiêu đề, mô tả) cho thông báo."""
    if c.kind == "new":
        return f"Có bản Việt hóa mới: {c.title}", "Vừa xuất hiện bản Việt hóa cho game này."
    if c.kind == "updated":
        return f"Bản Việt hóa vừa cập nhật: {c.title}", f"Cập nhật ngày {fmt_date(c.date)}, nên tải lại bản mới."
    return f"Bản Việt hóa đã cũ: {c.title}", "Nhóm ghi bản dịch chưa theo kịp bản game mới."
