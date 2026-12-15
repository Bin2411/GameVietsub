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
                games[appid or name] = Game(name=name, path=path, appid=appid,
                                            size_bytes=int(st.get("SizeOnDisk", 0) or 0),
                                            installed=bool(flags & 4) and not flags & 1024)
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


def last_played(steam_root: Path, user: SteamUser) -> dict[str, int]:
    """appid -> thời điểm chơi gần nhất, đọc từ userdata/<id>/config/localconfig.vdf."""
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
        if isinstance(a, dict) and str(a.get("LastPlayed", "0")).isdigit():
            out[appid] = int(a.get("LastPlayed", 0))
    return out


def sync_library(steam_root: Path | None, extra_libs: list[str] | None = None) -> tuple[list[Game], SteamUser | None]:
    """Danh sách game đã cài của người dùng Steam đang đăng nhập trên máy, game chơi gần đây lên đầu."""
    games = list_games(steam_root, extra_libs)
    user = current_user(steam_root)
    if user and steam_root:
        lp = last_played(steam_root, user)
        for g in games:
            g.last_played = lp.get(g.appid, 0)
        games.sort(key=lambda g: (-g.last_played, g.name.lower()))
    return games, user


def watch_paths(steam_root: Path | None, extra_libs: list[str] | None = None) -> list[Path]:
    """Các thư mục/file cần theo dõi để tự làm mới khi người dùng cài hoặc gỡ game."""
    if not steam_root:
        return []
    out = [steam_root / "steamapps" / "libraryfolders.vdf"]
    for lib in library_folders(steam_root) + [Path(e) for e in extra_libs or []]:
        if (lib / "steamapps").is_dir():
            out.append(lib / "steamapps")
    return [p for p in out if p.exists()]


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
