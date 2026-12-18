"""Game đã mua chưa cài: đọc packageinfo.vdf (license của tài khoản), tra tên qua API giả (không gọi mạng)."""
import struct
from pathlib import Path

from vietsub import owned
from vietsub.steam import owned_appids, watch_paths


def kv_pkg(pid, appids):
    def s(t, k, v=b""):
        return bytes([t]) + k.encode() + b"\0" + v
    apps = b"".join(s(2, str(i), struct.pack("<i", a)) for i, a in enumerate(appids)) + b"\x08"
    inner = s(2, "packageid", struct.pack("<i", pid)) + s(0, "appids") + apps + b"\x08"
    return s(0, str(pid)) + inner + b"\x08"


def make_steam(tmp_path, pkgs):
    root = tmp_path / "Steam"
    (root / "appcache").mkdir(parents=True)
    (root / "steamapps").mkdir()
    (root / "steamapps" / "libraryfolders.vdf").write_text('"libraryfolders" {}', encoding="utf-8")
    data = struct.pack("<II", 0x06565528, 1)
    for pid, apps in pkgs:
        data += struct.pack("<I", pid) + b"\0" * 20 + struct.pack("<I", 7) + b"\0" * 8 + kv_pkg(pid, apps)
    data += struct.pack("<I", 0xFFFFFFFF)
    (root / "appcache" / "packageinfo.vdf").write_bytes(data)
    return root


def test_owned_appids_skips_steam_base_package(tmp_path):
    root = make_steam(tmp_path, [(0, [7, 8]), (500, [100, 101]), (501, [200])])
    assert owned_appids(root) == {"100", "101", "200"}
    assert root / "appcache" / "packageinfo.vdf" in watch_paths(root)
    assert owned_appids(tmp_path / "none") == set()


def test_resolve_and_not_installed(tmp_path):
    root = make_steam(tmp_path, [(500, [100, 101, 200, 300, 400])])
    calls = []

    def get(url, timeout):
        calls.append(url)
        return {"response": {"store_items": [
            {"appid": 100, "success": 1, "type": 0, "name": "Hollow Game"},
            {"appid": 101, "success": 1, "type": 4, "name": "Hollow Game - Soundtrack DLC"},
            {"appid": 200, "success": 1, "type": 0, "name": "Some Game Dedicated Server"},
            {"appid": 300, "success": 1, "type": 0, "name": "Installed Game"},
            {"appid": 0, "success": 15}]}}

    cache = {}
    assert owned.resolve(owned_appids(root), cache, get=get) == 5 and len(calls) == 1
    assert cache["400"]["type"] == owned.UNKNOWN
    assert owned.resolve(owned_appids(root), cache, get=get) == 0 and len(calls) == 1   # đã lưu: không tra lại
    games = owned.not_installed(root, {"300"}, cache)
    assert [(g.name, g.appid, g.source, g.installed) for g in games] == [("Hollow Game", "100", "owned", False)]
    p = tmp_path / "c.json"
    owned.save_cache(cache, p)
    assert owned.load_cache(p) == cache
