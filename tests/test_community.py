"""Tra tiếng Việt (Steam + nhóm Việt hóa) và kiểm tra độ an toàn của file/link. Không gọi mạng thật."""
import io
import json
import subprocess
import urllib.error
import zipfile
from pathlib import Path

from vietsub import community, safety
from vietsub.community import Catalog, Translation, VNStatus, Match


def test_norm_name():
    assert community.norm_name("DARK SOULS™: REMASTERED") == "dark souls remastered"
    assert community.norm_name("Baldur’s Gate 3 Việt Hóa") == "baldur s gate 3"
    assert community.loose_name("The Witcher 3: Wild Hunt — Remastered") == "witcher 3 wild hunt"
    assert community.loose_name("Ori and the Blind Forest: Definitive Edition") == "ori and blind forest"


def _catalog():
    return Catalog([
        Translation("mvh", "Hollow Knight: Silksong", "https://meviethoa.com/1/hks/", "1030300", True),
        Translation("canhcut", "Hollow Knight Silksong", "https://canhcutteam.com/games/hollow-knight-silksong/", free=True),
        Translation("canhcut", "The Witcher 3 Wild Hunt", "https://canhcutteam.com/games/the-witcher-3-wild-hunt/", free=True),
        Translation("canhcut", "Doom", "https://canhcutteam.com/games/doom/", free=True),
        Translation("mvh", "Subnautica 2", "https://meviethoa.com/2/sn2/", "1962700", False, "Bản VIP"),
    ])


def test_lookup_by_appid_name_and_verification():
    cat = _catalog()
    pages = {"https://canhcutteam.com/games/hollow-knight-silksong/": "1030300",
             "https://canhcutteam.com/games/the-witcher-3-wild-hunt/": "292030",
             "https://canhcutteam.com/games/doom/": "379720"}
    verify = lambda url: pages[url]
    ms = cat.lookup("Hollow Knight: Silksong", "1030300", verify=verify)
    assert {m.translation.group for m in ms} == {"mvh", "canhcut"} and all(m.exact for m in ms)
    # tên gần đúng (bỏ "Remastered") được nâng thành chắc chắn nhờ mã Steam trên trang của nhóm
    w = cat.lookup("The Witcher 3: Wild Hunt — Remastered", "292030", verify=verify)
    assert len(w) == 1 and w[0].exact
    # trùng tên nhưng khác mã Steam (DOOM 1993 vs DOOM 2016): bỏ
    assert cat.lookup("DOOM", "2280", verify=verify) == []
    # cùng một mã đã xác minh thì không hỏi lại trang web
    assert cat.lookup("Hollow Knight: Silksong", "1030300", verify=lambda u: 1 / 0)


def test_status_categories():
    free = Match(Translation("canhcut", "X", "u1", free=True), True)
    paid = Match(Translation("mvh", "X", "u2", free=False), True)
    assert VNStatus(True, [free]).category == "steam"
    assert VNStatus(False, [paid, free]).category == "free"
    assert VNStatus(False, [paid]).category == "paid"
    assert VNStatus(False, []).category == "none"
    assert VNStatus(None, []).category == "unknown"
    assert "Mê Việt Hóa" in VNStatus(False, [paid]).summary()


def test_steam_languages_and_cache():
    calls = []

    def get_json(url):
        calls.append(url)
        return {"1": {"success": True, "data": {"supported_languages":
                "English<strong>*</strong>, Vietnamese, Japanese<br><strong>*</strong>languages with full audio support"}}}
    assert community.steam_languages("1", get_json) == ["English", "Vietnamese", "Japanese"]
    assert community.official_vietnamese("1", get_json=get_json) is True
    assert community.official_vietnamese("1", get_json=lambda u: 1 / 0) is True  # lấy từ bộ nhớ đệm
    assert community.official_vietnamese("2", get_json=lambda u: {"2": {"success": False}}) is None


def test_fetch_redteam_and_mvh():
    page = '''const games = [
  { name: "Like a Dragon: Infinite Wealth", link: "like-a-dragon-infinite-wealth-viet-hoa", image: "a.jpg", platform: ["PC","PS4"], team: "x" },
  { name: "Pokémon \\"Legends\\"", link: "pokemon-viet-hoa", image: "b.jpg", platform: ["SWITCH"], team: "y" },
];'''
    items = community.fetch_redteam(get=lambda u: page)
    assert [(t.title, t.url) for t in items] == [
        ("Like a Dragon: Infinite Wealth", "https://theredteam.vn/like-a-dragon-infinite-wealth-viet-hoa")]

    def get_json(url):
        if "/categories?" in url:
            return [{"id": 5, "slug": "viet-hoa-free"}, {"id": 7, "slug": "vip"}]
        if "&page=1&" in url:
            return [{"link": "https://meviethoa.com/1/a/", "title": {"rendered": "TROLLHEIM: GNOMES Việt Hóa &#8211; Sinh tồn"},
                     "categories": [5], "meta": {"_mvh_steam_appid": "4139890"}},
                    {"link": "https://meviethoa.com/2/b/", "title": {"rendered": "Subnautica 2 Việt Hoá"},
                     "categories": [7], "meta": {}}]
        raise urllib.error.HTTPError(url, 400, "", None, None)
    m = community.fetch_mvh(get_json)
    assert [(t.title, t.appid, t.free) for t in m] == [("TROLLHEIM: GNOMES", "4139890", True), ("Subnautica 2", "", False)]


def test_catalog_keeps_old_group_list_on_network_error(monkeypatch):
    monkeypatch.setattr(community, "FETCHERS", {"tmc": lambda: [Translation("tmc", "Hades", "https://tomeocam.vn/game/hades/", free=True)]})
    assert len(Catalog.load(refresh=True).items) == 1
    monkeypatch.setattr(community, "FETCHERS", {"tmc": lambda: 1 / 0})
    logs = []
    cat = Catalog.load(refresh=True, log=logs.append)
    assert [t.title for t in cat.items] == ["Hades"] and "tmc" in cat.errors and logs


# ------------------------------------------------------------------ an toàn

def test_check_link():
    assert safety.check_link("https://canhcutteam.com/games/lies-of-p/").level == safety.SAFE
    assert safety.check_link("https://drive.google.com/file/d/abc").level == safety.CAUTION
    assert safety.check_link("https://bit.ly/xyz").level == safety.CAUTION
    assert safety.check_link("https://tamhongame.com/game-viet-hoa").level == safety.DANGER
    assert safety.check_link("http://45.12.3.9/vh.zip").level == safety.DANGER
    assert safety.check_link("https://site.example/elden-ring-full-pc-crack.zip").level == safety.DANGER


def _zip(tmp_path, files, name="vh.zip"):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return p


def _defender(code, out=""):
    return lambda *a, **k: subprocess.CompletedProcess(a, code, out, "")


def test_scan_clean_data_patch(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "defender_exe", lambda: Path("MpCmdRun.exe"))
    p = _zip(tmp_path, {"Localization/English.json": "{}", "readme.txt": "hi"})
    rep = safety.scan_file(p, "https://theredteam.vn/x", run=_defender(0))
    assert rep.level == safety.SAFE and rep.defender == "sạch" and len(rep.sha256) == 64
    assert "Localization/English.json" in rep.contents and "The Red Team" in rep.text()


def test_scan_flags_disguised_and_detected(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "defender_exe", lambda: Path("MpCmdRun.exe"))
    p = _zip(tmp_path, {"HuongDan.pdf.exe": "MZ", "data.pak": "x"})
    assert safety.scan_file(p, run=_defender(0)).level == safety.DANGER
    p2 = _zip(tmp_path, {"BepInEx/plugins/vh.dll": "MZ"}, "mod.zip")
    assert safety.scan_file(p2, run=_defender(0)).level == safety.CAUTION
    out = "Scan starting...\nThreat                  : Trojan:Win32/Wacatac.B!ml\n"
    rep = safety.scan_file(_zip(tmp_path, {"a.json": "{}"}, "c.zip"), run=_defender(2, out))
    assert rep.level == safety.DANGER and "Wacatac" in rep.text()


def test_zip_slip_and_virustotal(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "defender_exe", lambda: None)
    p = _zip(tmp_path, {"../../Windows/evil.txt": "x"})
    assert safety.scan_file(p).level == safety.DANGER

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    body = json.dumps({"data": {"attributes": {"last_analysis_stats": {"malicious": 12, "suspicious": 1, "undetected": 50}}}})
    c = safety.Check()
    assert safety.virustotal("ab" * 32, "key", c, opener=lambda req, timeout: Resp(body.encode())) == "12/63"
    assert c.level == safety.DANGER

    def nf(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "", None, None)
    c = safety.Check()
    assert safety.virustotal("ab" * 32, "key", c, opener=nf) == "chưa có" and c.level == safety.SAFE
