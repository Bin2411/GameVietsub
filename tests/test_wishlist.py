"""Wishlist Steam: đọc giá VN, theo dõi giá thấp nhất, báo đợt giảm giá; bảng wishlist và tiêu đề STT."""
import json
import os
import time
import urllib.parse

import pytest

from vietsub.wishlist import PriceHistory, WishItem, fmt_vnd, load_wishlist, parse_store_item


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEVIETSUB_HOME", str(tmp_path / "home"))


SALE = {"appid": 10, "name": "Game Giảm", "assets": {"asset_url_format": "steam/apps/10/${FILENAME}?t=1",
                                                      "library_hero": "h/library_hero.jpg"},
        "best_purchase_option": {"final_price_in_cents": "73900000", "original_price_in_cents": "92400000",
                                 "formatted_final_price": "739.000₫", "formatted_original_price": "924.000₫",
                                 "discount_pct": 20, "active_discounts": [{"discount_end_date": 1797530400}]}}
FULL = {"appid": 20, "name": "Game Thường",
        "best_purchase_option": {"final_price_in_cents": "99000000", "formatted_final_price": "990.000₫"}}
SOON = {"appid": 30, "name": "Sắp Ra", "release": {"is_coming_soon": True}}


def fake_get(sale=SALE):
    def get(url, timeout):
        if "GetWishlist" in url:
            return {"response": {"items": [{"appid": 20, "date_added": 5}, {"appid": 10, "date_added": 6},
                                           {"appid": 30, "date_added": 7}]}}
        q = json.loads(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["input_json"][0])
        assert q["context"]["country_code"] == "VN"
        return {"response": {"store_items": [sale, FULL, SOON]}}
    return get


def test_parse_and_format():
    w = parse_store_item(SALE)
    assert (w.final, w.original, w.discount, w.discount_end) == (73900000, 92400000, 20, 1797530400)
    assert w.on_sale and w.hero.endswith("steam/apps/10/h/library_hero.jpg?t=1")
    assert fmt_vnd(129900000) == "1.299.000₫"
    assert w.steamdb_url == "https://steamdb.info/app/10/"


def test_load_wishlist_alerts_once_and_tracks_low(tmp_path):
    hist = PriceHistory(tmp_path / "p.json")
    items, alerts = load_wishlist("1", get=fake_get(), history=hist)
    assert [w.name for w in items] == ["Game Giảm", "Game Thường", "Sắp Ra"]       # đang giảm lên đầu
    assert [a.appid for a in alerts] == ["10"] and items[0].at_lowest and items[0].sale_since
    # lần kiểm tra sau, cùng đợt giảm: không báo lại
    _, again = load_wishlist("1", get=fake_get(), history=PriceHistory(tmp_path / "p.json"))
    assert again == []
    # hết giảm: giá về gốc nhưng vẫn nhớ giá thấp nhất từng thấy
    full = json.loads(json.dumps(SALE)); full["best_purchase_option"] = {"final_price_in_cents": "92400000",
                                                                          "formatted_final_price": "924.000₫"}
    items, alerts = load_wishlist("1", get=fake_get(full), history=PriceHistory(tmp_path / "p.json"))
    g = next(w for w in items if w.appid == "10")
    assert alerts == [] and not g.at_lowest and g.low_fmt == "739.000₫" and g.low_pct == 20
    # đợt giảm mới sâu hơn: báo lại
    deeper = json.loads(json.dumps(SALE)); deeper["best_purchase_option"].update(
        discount_pct=50, final_price_in_cents="46200000", formatted_final_price="462.000₫",
        active_discounts=[{"discount_end_date": 1799000000}])
    _, alerts = load_wishlist("1", get=fake_get(deeper), history=PriceHistory(tmp_path / "p.json"))
    assert [a.discount for a in alerts] == [50]


def test_private_wishlist_is_empty(tmp_path):
    items, alerts = load_wishlist("1", get=lambda u, t: {"response": {}}, history=PriceHistory(tmp_path / "p.json"))
    assert items == [] and alerts == []


def test_icon_url_fallbacks():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from gui.details import ImageLoader
    from vietsub.steam import ICON_URL
    url = ICON_URL.format(appid="4150720", file="abc.jpg")
    c = ImageLoader._candidates(url)
    assert c[0] == url and len(c) == 3 and any("cdn.akamai" in u for u in c)
    assert ImageLoader._candidates("https://x.com/a.png") == ["https://x.com/a.png"]


def test_wishlist_tab_and_sale_notification(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.app import MainWindow
    from vietsub.news import SeenStore
    w = MainWindow()
    assert w.list._corner_label.text() == "STT" and w.wlist._corner_label.text() == "STT"
    items, alerts = load_wishlist("1", get=fake_get(), history=PriceHistory(tmp_path / "p.json"))
    w.seen = SeenStore(tmp_path / "s.json"); w.lib_news = []
    w._on_wishlist(items, alerts, "")
    assert w.wlist.rowCount() == 3 and w.wish_info.isHidden()          # không còn dòng ghi chú
    assert w.wlist.item(0, 1).text() == "-20%" and w.wlist.item(0, 2).text() == "739.000₫"
    assert "1" in w.btn_bell.text()                                   # đợt giảm giá thành thông báo
    sale = w._all_notifs()[0]
    assert "sale" in sale.tags and "Đang giảm 20%" in sale.title
    w._open_news_item(sale)                                           # bấm thông báo: mở tab wishlist, chọn game
    assert w.left_stack.currentIndex() == 1 and w.stack.currentIndex() == 2
    assert w.wish_detail.verdict.text().startswith("Giảm 20% so với giá gốc") and w.btn_bell.text() == "🔔  Thông báo"
    assert [t.value.text() for t in w.wish_detail.tiles] == ["924.000₫", "739.000₫", "739.000₫"]
    assert w.wish_detail.tiles[2].pct.text() == "-20%"
    w.tab_lib.click()
    assert w.left_stack.currentIndex() == 0
    w.close()
