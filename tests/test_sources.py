"""Tìm bản Việt hóa dạng mod: Nexus Mods (GraphQL), Steam Workshop (valve-ssr-data), hướng dẫn Steam."""
import json
import os

from types import SimpleNamespace

from vietsub import sources as S

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def fake_nexus(url, payload, timeout=20):
    if "games(" in payload["query"]:
        return {"data": {"games": {"nodes": [{"name": "Stardew Valley Expanded", "domainName": "sve"},
                                              {"name": "Stardew Valley", "domainName": "stardewvalley"}]}}}
    assert payload["variables"]["d"] == "stardewvalley"
    mod = lambda i, n, d, s="": {"modId": i, "name": n, "summary": s, "author": "A", "downloads": d,
                                 "endorsements": 1, "updatedAt": "2026-03-01T10:00:00Z"}
    return {"data": {"lang": {"nodes": [mod(1, "UI Info Suite 2 Vietnamese", 20000),
                                        mod(2, "Stardew Valley - Vietnamese Translation", 75000)]},
                     "named": {"nodes": [mod(2, "Stardew Valley - Vietnamese Translation", 75000),
                                         mod(3, "Vietnamese War Flags", 50, "flags from the Vietnam war"),
                                         mod(4, "Better Crafting", 9000, "English only")]}}}


def test_nexus_picks_right_game_and_ranks_full_translation_first():
    items = S._rank(S.nexus_mods("Stardew Valley", post=fake_nexus), "Stardew Valley")
    assert [i.title for i in items][:2] == ["Stardew Valley - Vietnamese Translation", "UI Info Suite 2 Vietnamese"]
    assert items[0].full_game and not items[1].full_game
    assert items[0].url == "https://www.nexusmods.com/stardewvalley/mods/2"
    assert "Better Crafting" not in [i.title for i in items]          # không có dấu hiệu tiếng Việt


def test_workshop_parses_embedded_json_and_filters_app():
    data = {"loaderData": [json.dumps({"queries": [{"state": {"data": {"results": [
        {"publishedfileid": "11", "consumer_appid": 322330, "title": "DST Vietnamese Localization",
         "short_description": "Bản Việt hóa", "lifetime_subscriptions": 900, "time_updated": 1777000000},
        {"publishedfileid": "12", "consumer_appid": 322330, "title": "Bigger Backpack",
         "short_description": "more slots", "lifetime_subscriptions": 99999},
        {"publishedfileid": "13", "consumer_appid": 999, "title": "Other game Vietnamese"}]}}}]})]}
    page = f'<html><script type="application/json" id="valve-ssr-data">{json.dumps(data)}</script></html>'
    items = S.workshop_items("322330", get=lambda url: page)
    assert [i.title for i in items] == ["DST Vietnamese Localization"] and items[0].popularity == 900
    assert S.is_full_game(items[0].title, "Don't Starve Together")


def test_guides_keep_only_vietnamese_titles():
    row = ('<a href="https://steamcommunity.com/sharedfiles/filedetails/?id={i}&searchtext=x" '
           'data-appid="1" data-publishedfileid="{i}"><div class="workshopItemTitle">{t}</div>'
           '<div class="workshopItemShortDesc">{d}</div></a>')
    page = (row.format(i=1, t="Hướng dẫn cài Việt hóa", d="cách cài") +
            row.format(i=2, t="How to beat the boss", d="like the Viet-Cong in the Vietnam war"))
    items = S.steam_guides("1", get=lambda url: page)
    assert [i.title for i in items] == ["Hướng dẫn cài Việt hóa"]


def test_full_game_detection():
    yes = [("Stardew Valley  - Vietnamese", "Stardew Valley"), ("Việt hóa Hollow Knight", "Hollow Knight"),
           ("VIETNAMESE TRASLATION FOR BALDUR'S GATE 3", "Baldur's Gate 3"),
           ("Terraria 1.4.5.6 Vietnamese Translation", "Terraria")]
    no = [("Stardew Valley Expanded Vietnamese", "Stardew Valley"), ("Psychic Armory VN", "Baldur's Gate 3"),
          ("Frieren at the Funeral - Vietnamese & English Translation", "Don't Starve Together")]
    assert all(S.is_full_game(t, g) for t, g in yes) and not any(S.is_full_game(t, g) for t, g in no)


def test_find_sources_caches_and_survives_errors():
    calls = []
    f = {"nexus": lambda: calls.append(1) or [S.ModSource("nexus", "G Vietnamese", "u1", popularity=5)],
         "workshop": lambda: (_ for _ in ()).throw(OSError("down"))}
    items, err = S.find_sources("G", "7", fetchers=f)
    assert [i.title for i in items] == ["G Vietnamese"] and "workshop" in err and items[0].full_game
    assert [i.title for i in S.cached_all([SimpleNamespace(key="k", name="G", appid="7")])[0]["k"]] == ["G Vietnamese"]
    items2, _ = S.find_sources("G", "7")                   # lần sau đọc từ bộ nhớ đệm, không gọi lại
    assert len(calls) == 1 and items2[0].url == "u1"


def test_mod_category_and_plan_popup(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    from vietsub.community import VNStatus
    from vietsub.steam import Game

    QApplication.instance() or QApplication([])
    w = MainWindow()
    w._vn_running = False
    g = Game(name="G", path=tmp_path / "g", appid="7")
    w.games = [g]
    w.vn[g.key] = VNStatus(official=False)
    assert w._category(g) == "none"
    w._on_mods(g.key, [S.ModSource("nexus", "G Vietnamese", "u", full_game=True)])
    assert w._category(g) == "mod"
    w.plan_dlg.set_sources(w.mods[g.key])
    assert not w.plan_dlg.mods.isHidden() and "nên thử" in w.plan_dlg.mods_head.text()
    w.plan_dlg.show()
    w._filter(); w.list.selectRow(0)
    w._plan = object()
    w.plan_dlg.reject()                                  # bấm Đóng / X: bỏ kết quả quét
    assert w._plan is None and not w.plan_dlg.isVisible() and not w.btn_go.isHidden()
    w.close()
