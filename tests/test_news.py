"""Tin cập nhật từ Steam: làm sạch nội dung, lưu đệm, tin mới / đã xem, gom tin cả thư viện."""
import os
import time
from pathlib import Path

import pytest

from vietsub import news
from vietsub.news import NewsItem, SeenStore, clean_text, library_news, news_for


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEVIETSUB_HOME", str(tmp_path / "home"))
    return tmp_path


def test_clean_text():
    raw = "[h1]Patch Notes[/h1]Fixed bosses.[img]{STEAM_CLAN_IMAGE}/a.png[/img] See https://x.y &amp; more<br>"
    assert clean_text(raw) == "Patch Notes Fixed bosses. See & more"
    assert clean_text("Patch NotesFixed issues") == "Patch Notes Fixed issues"
    assert clean_text("a " * 400, limit=20).endswith("…")


def test_cache_and_offline_fallback():
    now = int(time.time())
    calls = []

    def fake(appid, count, timeout):
        calls.append(appid)
        return [NewsItem(appid, "1", "Patch 1.2 Now Live", "u", now - 100, tags=["patchnotes"])]

    a = news_for("10", fetch=fake)
    b = news_for("10", fetch=fake)                       # lấy từ bộ đệm, không gọi mạng lần 2
    assert calls == ["10"] and a[0].title == b[0].title and b[0].is_patch

    def broken(appid, count, timeout):
        raise OSError("mất mạng")
    assert news_for("10", refresh=True, fetch=broken)[0].gid == "1"   # lỗi mạng: dùng bản đệm cũ
    assert news_for("", fetch=fake) == []


def test_seen_store_and_library_news(tmp_path):
    now = int(time.time())
    seen = SeenStore(tmp_path / "seen.json")
    fresh = NewsItem("10", "a", "Sự kiện mới", "u", now - 3600)
    old = NewsItem("10", "b", "Tin cũ", "u", now - 40 * 86400)
    assert seen.is_new(fresh) and not seen.is_new(old)      # lần đầu: chỉ tin trong 14 ngày là mới
    seen.mark_seen("10", fresh.date)
    assert not SeenStore(tmp_path / "seen.json").is_new(fresh)   # nhớ sau khi mở lại app

    class G:
        def __init__(self, name, appid):
            self.name, self.appid = name, appid

    feeds = {"1": [NewsItem("1", "x", "A", "u", now - 10)], "2": [NewsItem("2", "y", "B", "u", now - 5),
                                                                 NewsItem("2", "z", "C", "u", now - 60 * 86400)]}
    steps = []
    items = library_news([G("Game 1", "1"), G("Game 2", "2"), G("Thêm tay", "")],
                         progress=lambda d, t: steps.append((d, t)), fetch=lambda a, c, t: feeds[a])
    assert [(i.game, i.title) for i in items] == [("Game 2", "B"), ("Game 1", "A")]   # mới nhất trước, bỏ tin > 30 ngày
    assert steps == [(1, 2), (2, 2)]


def test_manifest_update_fields(tmp_path):
    from vietsub.steam import list_games
    lib = tmp_path / "lib" / "steamapps"
    (lib / "common" / "G").mkdir(parents=True)
    (lib / "appmanifest_7.acf").write_text('"AppState" { "appid" "7" "name" "G" "installdir" "G" "StateFlags" "6" '
                                           '"LastUpdated" "1790000000" "buildid" "1" "TargetBuildID" "2" }',
                                           encoding="utf-8")
    g = list_games(None, [str(tmp_path / "lib")])[0]
    assert g.last_updated == 1790000000 and g.update_pending


def test_header_progress_and_bell(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.app import MainWindow
    w = MainWindow()
    w.tasks.clear()                     # bỏ các việc nền thật lúc khởi động (tra tiếng Việt, tải tin)
    w.task_start("t1", "Việc thử", 4)
    w.task_set("t1", 2, 4)
    assert not w.progress.isHidden() and w.progress.label.text() == "Việc thử"
    w.task_start("t2", "Việc khác", 0)
    assert "+1 việc" in w.progress.label.text()
    w.task_end("t1"); w.task_end("t2")
    assert w.progress.label.text().startswith("Xong")
    now = int(time.time())
    w.lib_news = [NewsItem("1", "g", "Bản vá 2.0", "u", now, game="Game A")]
    w.seen = SeenStore(tmp_path / "s.json")
    w._update_bell()
    assert "1" in w.btn_bell.text()
    w.show_notifications()
    assert "1 tin mới" in w.notif.sub.text()
    w._mark_all_news()
    assert w.btn_bell.text() == "🔔  Thông báo"
    w.notif.hide(); w.close()
