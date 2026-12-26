"""PHẦN TEST - tính năng: mở app nhanh (hiện ngay thông báo / tình trạng tiếng Việt đã lưu, tra song song ở nền).
Sẽ xóa sau khi người dùng xác nhận tính năng này đã hoàn chỉnh. Không gọi mạng."""
import threading
import time
from types import SimpleNamespace as NS

import pytest

from vietsub import community as C, news as N, sources as S, wishlist as W
from vietsub.pool import pmap

from conftest import REAL_GET      # conftest khóa mạng bằng cách thay hàm này; ở đây cần thử chính nó


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEVIETSUB_HOME", str(tmp_path / "home"))


def test_pmap_parallel_errors_and_stop():
    gate = threading.Barrier(4, timeout=5)               # chỉ qua được khi đủ 4 việc chạy cùng lúc
    assert sorted(r for _, r in pmap(lambda i: gate.wait() * 0 + i, range(4), workers=4)) == [0, 1, 2, 3]
    assert list(pmap(str, [], workers=4)) == []
    with pytest.raises(ZeroDivisionError):
        list(pmap(lambda i: 1 / i, [0], workers=2))
    ran = []
    for _ in pmap(lambda i: ran.append(i) or time.sleep(0.02), range(50), workers=2):
        break
    time.sleep(0.15)
    assert len(ran) < 10                                 # dừng giữa chừng: không chạy nốt phần còn lại


def test_old_news_shown_without_network():
    now = int(time.time())
    N.news_for("1", fetch=lambda *a: [N.NewsItem("1", "g", "Bản vá", "u", now - 50)])
    f = N._cache_dir() / "1.json"
    f.write_text(f.read_text(encoding="utf-8").replace('"fetched": ', '"fetched": 0, "x": '), encoding="utf-8")
    items = N.cached_library_news([NS(name="A", appid="1"), NS(name="B", appid="2"), NS(name="C", appid="")])
    assert [(i.game, i.title) for i in items] == [("A", "Bản vá")]


def test_old_status_and_mods_shown_without_network(monkeypatch):
    monkeypatch.setattr(C, "FETCHERS", {"mvh": lambda: 1 / 0})
    monkeypatch.setattr(C, "_get_json", lambda *a, **k: 1 / 0)
    t = {"group": "mvh", "title": "Game A", "url": "u", "appid": "1"}
    C._save("catalog.json", {"fetched": 0, "groups": {"mvh": [t]}})
    C._save("steam_languages.json", {"1": {"t": 0, "vi": False}})
    games = [NS(key="1", name="Game A", appid="1"), NS(key="2", name="Game B", appid="2")]
    st = C.cached_statuses(games, C.Catalog.load(offline=True))
    assert set(st) == {"1"} and st["1"].matches[0].translation.url == "u"      # game chưa tra: không đoán bừa
    C._save("sources.json", {"1": {"t": 0, "items": []}, "2": {"t": time.time(), "items": []}})
    assert S.cached_all(games) == ({"1": [], "2": []}, {"1"})


def test_blocked_page_not_saved_as_none():
    def blocked(url):
        raise OSError("HTTP Error 429")
    for fn in (S.workshop_items, S.steam_guides):
        with pytest.raises(OSError):
            fn("1", get=blocked)
    items, err = S.find_sources("G", "1", fetchers={"guide": lambda: S.steam_guides("1", get=blocked)})
    assert items == [] and "429" in err["guide"] and C._load("sources.json") == {}


def test_429_waits_and_retries_but_500_is_final(monkeypatch):
    import io
    import urllib.error
    calls, me = [], threading.get_ident()

    def fake(req, timeout=0):
        if threading.get_ident() != me:                  # luồng nền còn sót của test giao diện trước đó
            raise OSError("mạng bị tắt trong test")
        calls.append(req.full_url)
        code = codes.pop(0)
        if code != 200:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return io.BytesIO(b"ok")
    monkeypatch.setattr(S.urllib.request, "urlopen", fake)
    monkeypatch.setattr(S, "_GAPS", {"workshop": 0, "guide": 0}); monkeypatch.setattr(S, "_BLOCK_WAIT", 0.01)
    codes = [429, 429, 200]
    assert REAL_GET("https://steamcommunity.com/workshop/x") == "ok" and len(calls) == 3
    codes = [500, 500]                                   # game không có Workshop: không có kết quả, không phải lỗi mạng
    assert S.workshop_items("1", get=REAL_GET) == []


def test_parallel_cache_writes_keep_everything():
    list(pmap(lambda i: C._put("x.json", str(i), i), range(40), workers=8))
    assert len(C._load("x.json")) == 40


def test_cached_wishlist(tmp_path):
    now = int(time.time())
    p = tmp_path / "w.json"
    W.save_items("u1", [W.WishItem("1", discount=50, final=5, original=10, discount_end=now + 999),
                        W.WishItem("2", discount=50, final=5, original=10, discount_end=now - 9)], p)
    a, b = W.cached_items("u1", p)
    assert a.on_sale and not b.on_sale and b.final == 10 # đợt giảm đã hết hạn thì không báo nữa
    assert W.cached_items("u2", p) == []                 # tài khoản Steam khác
