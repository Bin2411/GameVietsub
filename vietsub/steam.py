"""Tìm thư mục Steam, các thư viện (libraryfolders.vdf) và game đã cài (appmanifest_*.acf)."""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- VDF (KeyValues dạng text)

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|(//[^\n]*)')


def parse_vdf(text: str) -> dict:
    """Parser tối giản cho định dạng KeyValues text của Valve."""
    stack: list[dict] = [{}]
    key: str | None = None
    for m in _TOKEN.finditer(text):
        s, brace, comment = m.group(1), m.group(2), m.group(3)
        if comment:
            continue
        if brace == "{":
            new: dict = {}
            stack[-1][key if key is not None else ""] = new
            stack.append(new)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            s = s.replace('\\\\', '\\').replace('\\"', '"')
            if key is None:
                key = s
            else:
                stack[-1][key] = s
                key = None
    return stack[0]


# ---------------------------------------------------------------- Tìm Steam

def find_steam_root(custom: str = "") -> Path | None:
    candidates: list[Path] = []
    if custom:
        candidates.append(Path(custom))
    if sys.platform == "win32":
        try:
            import winreg  # type: ignore

            for hive, sub, name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        candidates.append(Path(winreg.QueryValueEx(k, name)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                candidates.append(Path(os.environ[env]) / "Steam")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library/Application Support/Steam")
    else:
        candidates += [Path.home() / ".steam/steam", Path.home() / ".local/share/Steam",
                       Path.home() / ".var/app/com.valvesoftware.Steam/data/Steam"]
    for c in candidates:
        if (c / "steamapps").is_dir():
            return c
    return None


def library_folders(steam_root: Path) -> list[Path]:
    libs = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        data = parse_vdf(vdf.read_text(encoding="utf-8", errors="replace"))
        root = data.get("libraryfolders") or data.get("LibraryFolders") or {}
        for k, v in root.items():
            path = v.get("path") if isinstance(v, dict) else (v if k.isdigit() else None)
            if path:
                p = Path(path)
                if p not in libs:
                    libs.append(p)
    return libs


@dataclass
class Game:
    name: str
    path: Path
    appid: str = ""
    size_bytes: int = 0
    source: str = "steam"
    genres: list[str] = field(default_factory=list)
    installed: bool = True       # False khi Steam đang tải/cập nhật dở
    last_played: int = 0         # thời điểm chơi gần nhất (unix), lấy từ cấu hình Steam của tài khoản
    playtime_min: int = 0        # tổng số phút đã chơi
    playtime_2wks_min: int = 0   # số phút chơi trong 2 tuần qua
    last_updated: int = 0        # lần cuối Steam cập nhật bản cài trên máy (unix)
    update_pending: bool = False # Steam đã có bản mới nhưng máy chưa tải/cài xong

    @property
    def key(self) -> str:
        return self.appid or re.sub(r"[^\w]+", "_", self.name).strip("_").lower()


def list_games(steam_root: Path | None, extra_libs: list[str] | None = None) -> list[Game]:
    games: dict[str, Game] = {}
    libs = library_folders(steam_root) if steam_root else []
    for e in extra_libs or []:
        p = Path(e)
        if p not in libs:
            libs.append(p)
    for lib in libs:
        apps = lib / "steamapps"
        if not apps.is_dir():
            continue
        for acf in apps.glob("appmanifest_*.acf"):
            try:
                st = parse_vdf(acf.read_text(encoding="utf-8", errors="replace")).get("AppState", {})
            except OSError:
                continue
            name, installdir, appid = st.get("name"), st.get("installdir"), st.get("appid", "")
            if not name or not installdir:
                continue
            # Bỏ qua các gói runtime không phải game
            if re.search(r"Steamworks Common|Proton|Steam Linux Runtime|Redistributables", name):
                continue
            path = apps / "common" / installdir
            if path.is_dir():
                flags = int(st.get("StateFlags", 4) or 4)
                target, build = str(st.get("TargetBuildID", "") or ""), str(st.get("buildid", "") or "")
                games[appid or name] = Game(name=name, path=path, appid=appid,
                                            size_bytes=int(st.get("SizeOnDisk", 0) or 0),
                                            installed=bool(flags & 4) and not flags & 1024,
                                            last_updated=_int(st.get("LastUpdated", 0)),
                                            update_pending=bool(flags & 2) or bool(target and target != "0"
                                                                                   and target != build))
    return sorted(games.values(), key=lambda g: g.name.lower())


# ---------------------------------------------------------------- tài khoản Steam trên máy người dùng

@dataclass
class SteamUser:
    steamid64: str
    account: str
    persona: str
    most_recent: bool

    @property
    def account_id(self) -> str:
        """ID 32-bit, là tên thư mục trong Steam/userdata."""
        return str(int(self.steamid64) - 76561197960265728)


def steam_users(steam_root: Path) -> list[SteamUser]:
    vdf = steam_root / "config" / "loginusers.vdf"
    if not vdf.exists():
        return []
    users = parse_vdf(vdf.read_text(encoding="utf-8", errors="replace")).get("users", {})
    out = [SteamUser(sid, u.get("AccountName", ""), u.get("PersonaName", ""), u.get("MostRecent") == "1")
           for sid, u in users.items() if isinstance(u, dict) and sid.isdigit()]
    return sorted(out, key=lambda u: not u.most_recent)


def current_user(steam_root: Path | None) -> SteamUser | None:
    if not steam_root:
        return None
    users = steam_users(steam_root)
    return users[0] if users else None


def _int(v) -> int:
    return int(v) if str(v or "").isdigit() else 0


def app_activity(steam_root: Path, user: SteamUser) -> dict[str, dict[str, int]]:
    """appid -> {last_played, playtime, playtime_2wks} (phút), đọc từ userdata/<id>/config/localconfig.vdf."""
    vdf = steam_root / "userdata" / user.account_id / "config" / "localconfig.vdf"
    if not vdf.exists():
        return {}
    data = parse_vdf(vdf.read_text(encoding="utf-8", errors="replace"))
    node = data.get("UserLocalConfigStore", {})
    for k in ("Software", "Valve", "Steam"):
        node = next((v for kk, v in node.items() if kk.lower() == k.lower() and isinstance(v, dict)), {})
    apps = next((v for kk, v in node.items() if kk.lower() == "apps" and isinstance(v, dict)), {})
    out = {}
    for appid, a in apps.items():
        if isinstance(a, dict):
            out[appid] = {"last_played": _int(a.get("LastPlayed")), "playtime": _int(a.get("Playtime")),
                          "playtime_2wks": _int(a.get("Playtime2wks"))}
    return out


def last_played(steam_root: Path, user: SteamUser) -> dict[str, int]:
    """appid -> thời điểm chơi gần nhất."""
    return {k: v["last_played"] for k, v in app_activity(steam_root, user).items() if v["last_played"]}


def sync_library(steam_root: Path | None, extra_libs: list[str] | None = None) -> tuple[list[Game], SteamUser | None]:
    """Danh sách game đã cài của người dùng Steam đang đăng nhập trên máy, game chơi gần đây lên đầu."""
    games = list_games(steam_root, extra_libs)
    user = current_user(steam_root)
    if user and steam_root:
        act = app_activity(steam_root, user)
        for g in games:
            a = act.get(g.appid, {})
            g.last_played = a.get("last_played", 0)
            g.playtime_min = a.get("playtime", 0)
            g.playtime_2wks_min = a.get("playtime_2wks", 0)
        games.sort(key=lambda g: (-g.last_played, g.name.lower()))
    return games, user


# ---------------------------------------------------------------- thành tựu và ảnh của game (dữ liệu Steam lưu trên máy)

def parse_binary_kv(data: bytes, i: int = 0) -> tuple[dict, int]:
    """KeyValues dạng nhị phân của Steam (appcache/stats/*.bin)."""
    out: dict = {}
    while i < len(data):
        t = data[i]
        i += 1
        if t in (0x08, 0x0B):
            return out, i
        j = data.index(b"\0", i)
        name = data[i:j].decode("utf-8", "replace")
        i = j + 1
        if t == 0x00:
            out[name], i = parse_binary_kv(data, i)
        elif t == 0x01:
            j = data.index(b"\0", i)
            out[name] = data[i:j].decode("utf-8", "replace")
            i = j + 1
        elif t in (0x02, 0x04, 0x06):
            out[name] = int.from_bytes(data[i:i + 4], "little", signed=True)
            i += 4
        elif t == 0x03:
            import struct
            out[name] = struct.unpack_from("<f", data, i)[0]
            i += 4
        elif t in (0x07, 0x0A):
            out[name] = int.from_bytes(data[i:i + 8], "little", signed=t == 0x0A)
            i += 8
        else:
            raise ValueError(f"Kiểu dữ liệu lạ {t:#x} tại vị trí {i}")
    return out, i


@dataclass
class Achievement:
    api: str
    name: str
    desc: str
    unlocked: bool
    time: int = 0
    hidden: bool = False
    icon: str = ""          # URL ảnh màu
    icon_gray: str = ""     # URL ảnh xám (chưa đạt)


# Steam đã chuyển ảnh thành tựu sang đường dẫn mới; đường cũ (cdn.akamai.../steamcommunity) trả 404 với game mới
ICON_URL = "https://shared.akamai.steamstatic.com/community_assets/images/apps/{appid}/{file}"
ICON_URL_FALLBACKS = ("https://shared.fastly.steamstatic.com/community_assets/images/apps/{appid}/{file}",
                      "https://cdn.akamai.steamstatic.com/steamcommunity/public/images/apps/{appid}/{file}")


def _loc(d, lang: str) -> str:
    if isinstance(d, dict):
        return str(d.get(lang) or d.get("english") or next((v for k, v in d.items() if k != "token"), ""))
    return str(d or "")


def achievements(steam_root: Path | None, user: SteamUser | None, appid: str,
                 lang: str = "vietnamese") -> list[Achievement] | None:
    """Danh sách thành tựu (đã đạt trước, mới nhất lên đầu). None nếu game không có thành tựu/không có dữ liệu."""
    if not steam_root or not appid:
        return None
    stats = steam_root / "appcache" / "stats"
    schema_f = stats / f"UserGameStatsSchema_{appid}.bin"
    if not schema_f.exists():
        return None
    try:
        schema, _ = parse_binary_kv(schema_f.read_bytes())
        user_stats = {}
        if user:
            uf = stats / f"UserGameStats_{user.account_id}_{appid}.bin"
            if uf.exists():
                user_stats = parse_binary_kv(uf.read_bytes())[0].get("cache", {})
    except (OSError, ValueError, IndexError):
        return None
    root = schema.get(str(appid)) or next(iter(schema.values()), {})
    out: list[Achievement] = []
    for sid, st in (root.get("stats") or {}).items():
        if not isinstance(st, dict) or not isinstance(st.get("bits"), dict):
            continue
        u = user_stats.get(sid, {}) if isinstance(user_stats, dict) else {}
        mask = u.get("data", 0) if isinstance(u, dict) else 0
        times = u.get("AchievementTimes", {}) if isinstance(u, dict) else {}
        for bit, a in st["bits"].items():
            if not isinstance(a, dict) or not str(bit).isdigit():
                continue
            disp = a.get("display", {})
            b = int(bit)
            unlocked = bool((mask >> b) & 1)
            out.append(Achievement(
                a.get("name", ""), _loc(disp.get("name"), lang), _loc(disp.get("desc"), lang), unlocked,
                int(times.get(bit, 0) or 0) if unlocked else 0, bool(_int(disp.get("hidden"))),
                ICON_URL.format(appid=appid, file=disp["icon"]) if disp.get("icon") else "",
                ICON_URL.format(appid=appid, file=disp["icon_gray"]) if disp.get("icon_gray") else ""))
    if not out:
        return None
    out.sort(key=lambda a: (not a.unlocked, -a.time, a.name.lower()))
    return out


def library_images(steam_root: Path | None, appid: str) -> dict[str, Path]:
    """Ảnh Steam đã tải sẵn cho thư viện: hero (ảnh nền lớn), logo, header, capsule."""
    out: dict[str, Path] = {}
    if not steam_root or not appid:
        return out
    cache = steam_root / "appcache" / "librarycache"
    names = {"hero": ("library_hero.jpg",), "logo": ("logo.png",), "header": ("library_header.jpg", "header.jpg"),
             "capsule": ("library_capsule.jpg", "library_600x900.jpg")}
    d = cache / str(appid)
    if d.is_dir():
        for key, files in names.items():
            for f in files:
                hit = next(iter(d.rglob(f)), None)
                if hit:
                    out[key] = hit
                    break
    for key, suffix in (("hero", "_library_hero.jpg"), ("logo", "_logo.png"), ("header", "_header.jpg"),
                        ("capsule", "_library_600x900.jpg")):
        old = cache / f"{appid}{suffix}"          # bố cục cũ của Steam
        if key not in out and old.exists():
            out[key] = old
    return out


def watch_paths(steam_root: Path | None, extra_libs: list[str] | None = None) -> list[Path]:
    """Các thư mục/file cần theo dõi để tự làm mới khi người dùng cài hoặc gỡ game."""
    if not steam_root:
        return []
    out = [steam_root / "steamapps" / "libraryfolders.vdf",
           steam_root / "appcache" / "packageinfo.vdf"]      # đổi khi tài khoản có thêm game (mua, nhận miễn phí)
    for lib in library_folders(steam_root) + [Path(e) for e in extra_libs or []]:
        if (lib / "steamapps").is_dir():
            out.append(lib / "steamapps")
    return [p for p in out if p.exists()]


def owned_appids(steam_root: Path | None) -> set[str]:
    """Appid trong các gói (license) tài khoản đang đăng nhập sở hữu, đọc từ appcache/packageinfo.vdf trên máy.
    Gồm cả DLC, công cụ, bản thử...: lọc thành game bằng owned.py. Rỗng nếu không đọc được."""
    if not steam_root:
        return set()
    try:
        data = (steam_root / "appcache" / "packageinfo.vdf").read_bytes()
    except OSError:
        return set()
    magic = int.from_bytes(data[:4], "little")
    if magic >> 8 != 0x065655:                        # "(UV\x06": packageinfo của Steam
        return set()
    token = (magic & 0xFF) >= 0x28                    # bản 40 trở lên có thêm 8 byte token mỗi gói
    out: set[str] = set()
    i = 8
    try:
        while i + 4 <= len(data):
            pid = int.from_bytes(data[i:i + 4], "little")
            if pid == 0xFFFFFFFF:
                break
            i += 4 + 20 + 4 + (8 if token else 0)    # id, sha1, changenumber, [token]
            kv, i = parse_binary_kv(data, i)
            if pid == 0:                              # gói chung của Steam (công cụ, máy chủ): không phải game đã mua
                continue
            for v in kv.values():
                if isinstance(v, dict):
                    out.update(str(a) for a in (v.get("appids") or {}).values())
    except (ValueError, IndexError):
        pass
    return out


def fetch_store_info(appid: str, timeout: float = 8.0) -> dict:
    """Lấy thể loại và mô tả ngắn từ cửa hàng Steam (API công khai, không cần đăng nhập)."""
    if not appid:
        return {}
    url = f"https://store.steampowered.com/api/appdetails?appids={appid}&l=english"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "GameVietsub/0.1"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        d = data.get(str(appid), {}).get("data", {})
        return {
            "genres": [g.get("description", "") for g in d.get("genres", [])],
            "short_description": d.get("short_description", "")[:500],
        }
    except Exception:
        return {}
