"""Bản Việt hóa đã cũ: đọc trạng thái trên trang các nhóm, so với bản cập nhật lớn / DLC của game trên Steam."""
import os
import time

from vietsub import freshness as F
from vietsub.community import Match, Translation
from vietsub.news import NewsItem

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DAY = 86400


def news(title, days_ago, tags=()):
    return NewsItem("1", title, title, "u", int(time.time() - days_ago * DAY), tags=list(tags))


def test_parse_group_pages():
    cc = ('<script type="application/ld+json">{"dateModified":"2026-03-27T00:00:00Z"}</script>'
          '<div>Bản Việt Hóa 27.03 Cập nhật 27/03/2026</div><p>Game đã có bản mới hơn, bản Việt hóa đang được cập nhật.</p>')
    i = F.parse_page("canhcut", cc)
    assert i.outdated and i.version == "27.03" and time.localtime(i.updated).tm_mon == 3
    tm = '<div>Bản Việt hóa 1.0.5 Cập nhật 26/11/2026 Độ phủ 39.902 dòng</div>'
    i = F.parse_page("tmc", tm)
    assert not i.outdated and i.version == "1.0.5" and time.localtime(i.updated).tm_mday == 26
    rt_old = '<div class="trt-download-freeze-zone is-frozen">BẢN VIỆT HÓA HIỆN ĐÃ OUTDATE</div>'
    rt_ok = '<div class="trt-download-freeze-zone ">BẢN VIỆT HÓA HIỆN ĐÃ OUTDATE (mẫu ẩn)</div>'
    rt_vi = '<div class="trt-download-freeze-zone is-frozen is-official-vietnamese"></div>'
    assert F.parse_page("redteam", rt_old).outdated and not F.parse_page("redteam", rt_ok).outdated
    v = F.parse_page("redteam", rt_vi)
    assert v.official_vi and not v.outdated


def test_major_updates_skip_small_patches_and_events():
    items = [news("Patch Version 1.1.33404 Now Live", 2, ["patchnotes"]),
             news("Hollow Knight: Silksong - Sea of Sorrow, Available Now!", 5),
             news("Winter Sale - 50% off", 1), news("Hotfix 1.2.1", 3),
             news("Update Notes Version 1.14.0.0", 60, ["patchnotes"]), news("New DLC: The Abyss out now", 30)]
    titles = [n.title for n in F.major_updates(items)]
    assert titles == ["Hollow Knight: Silksong - Sea of Sorrow, Available Now!", "New DLC: The Abyss out now",
                      "Update Notes Version 1.14.0.0"]


def test_assess_outdated_maybe_ok():
    majors = F.major_updates([news("Expansion Pass DLC out now", 10)])
    now = time.time()
    assert F.assess("A", "u", now - 100 * DAY, True, majors).status == "outdated"
    m = F.assess("B", "u", now - 40 * DAY, False, majors)
    assert m.status == "maybe" and "DLC" in m.reason and "Expansion Pass" in m.reason
    assert F.assess("C", "u", now - 9 * DAY, False, majors).status == "ok"         # cập nhật sau DLC
    assert F.assess("D", "u", 0, False, majors).status == "unknown"
    assert F.app_translation_note(int(now), now - 5 * DAY) and not F.app_translation_note(int(now - 6 * DAY), now)


def test_page_infos_cache_and_diff_known():
    calls = []
    t = Translation("canhcut", "G", "https://canhcutteam.com/games/g/")
    page = '{"dateModified":"2026-01-01"}'
    infos = F.page_infos([t], get=lambda u: calls.append(u) or page)
    infos2 = F.page_infos([t], get=lambda u: calls.append(u) or page)          # lần 2: lấy từ bộ nhớ đệm
    assert len(calls) == 1 and infos[t.url].updated == infos2[t.url].updated > 0
    mvh = Translation("mvh", "G", "https://meviethoa.com/1/g/", updated=123.0)
    assert F.page_infos([mvh], get=lambda u: 1 / 0)[mvh.url].updated == 123.0    # MVH: ngày từ API, không đọc trang
    known = {}
    f1 = [F.Fresh("Cánh Cụt Team", "u1", "ok", 1000.0)]
    assert F.diff_known("k", "G", f1, known, deep=False) == []                   # mở app: chỉ ghi nhận
    f1b = f1 + [F.Fresh("Nexus Mods: old mod", "u0", "ok", 1.0)]
    assert F.diff_known("k", "G", f1b, known, deep=True) == []                   # lần tra mod đầu tiên: không báo "mới"
    known["k"]["items"].pop("u0")
    f2 = [F.Fresh("Cánh Cụt Team", "u1", "outdated", 1000.0), F.Fresh("Nexus Mods: G VN", "u2", "ok", 5.0)]
    kinds = sorted(c.kind for c in F.diff_known("k", "G", f2, known))
    assert kinds == ["new", "outdated"]
    f3 = [F.Fresh("Cánh Cụt Team", "u1", "ok", 1000.0 + 2 * DAY), F.Fresh("Nexus Mods: G VN", "u2", "ok", 5.0)]
    assert [c.kind for c in F.diff_known("k", "G", f3, known)] == ["updated"]


def test_app_shows_outdated_notes_and_notifications(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    from vietsub.community import VNStatus
    from vietsub.steam import Game
    QApplication.instance() or QApplication([])
    w = MainWindow()
    w._vn_running = False
    g = Game(name="G", path=tmp_path / "g", appid="77")
    w.games = [g]; w._filter()
    tr = Translation("canhcut", "G", "https://canhcutteam.com/games/g/", free=True)
    w.vn[g.key] = VNStatus(official=False, matches=[Match(tr, True)])
    w.list.selectRow(0)
    change = F.Change(g.key, "G", "outdated", "Cánh Cụt Team", tr.url)
    w._on_fresh({g.key: [F.Fresh("Cánh Cụt Team", tr.url, "outdated", 1.0, "nhóm ghi bản Việt hóa đã cũ")]},
                [change])
    assert "Đã cũ" in str(w._vs_shown) and "Nhóm ghi bản Việt hóa đã cũ" in str(w._vs_shown) and w.list.item(0, 2).text().startswith("⚠")
    n = [i for i in w._all_notifs() if "vietsub" in i.tags]
    assert n and "đã cũ" in n[0].title and w.seen.is_new(n[0])
    w._open_news_item(n[0])
    assert w.current().key == g.key and not w.seen.is_new(n[0])
    w.close()


def test_plan_popup_opens_immediately_and_close_while_scanning(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    QApplication.instance() or QApplication([])
    w = MainWindow()
    w.plan_dlg.begin_scan("G")
    assert w.plan_dlg.isVisible() and not w.plan_dlg.scan_box.isHidden() and w.plan_dlg.plan_scroll.isHidden()
    w.plan_dlg.reject()                                     # đóng khi đang quét
    assert w._scan_dropped and not w.plan_dlg.isVisible()
    w._show_plan((None, None, []))                          # kết quả quét tới sau: bị bỏ, không mở lại popup
    assert not w.plan_dlg.isVisible() and not w._scan_dropped
    w.close()
