"""PHẦN TEST - tính năng: thẻ bản Việt hóa có sẵn, thao tác nhanh ở trang chi tiết game.
Sẽ xóa sau khi người dùng xác nhận tính năng này đã hoàn chỉnh. Không gọi mạng, không mở game thật."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from vietsub import freshness as F
from vietsub.community import Match, Translation, VNStatus
from vietsub.sources import ModSource
from vietsub.steam import Game


@pytest.fixture
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    import gui.app as A
    QApplication.instance() or QApplication([])
    opened = []
    monkeypatch.setattr(A.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    w = A.MainWindow(); w._vn_running = False; w.opened = opened
    (tmp_path / "g").mkdir()
    w.games = [Game(name="G", path=tmp_path / "g", appid="77"), Game(name="H", path=tmp_path / "h", source="manual")]
    w.owned = [Game(name="O", path=tmp_path / "o", appid="88", source="owned", installed=False)]
    w.filter_pop.set_selected({}); w._filter()
    yield w
    w.close()


def _open(w, name):
    w.grid.picked.emit([c.name for c in w.grid.cards].index(name))


def test_versions_sorted_with_link(win):
    w, g = win, win.games[0]
    old = Translation("mvh", "G", "https://meviethoa.com/g", free=True)
    vip = Translation("redteam", "G", "https://theredteam.vn/g", free=False)
    good = Translation("canhcut", "G Remastered", "https://canhcutteam.com/games/g/", free=True)
    w.vn[g.key] = VNStatus(official=False, matches=[Match(old, True), Match(vip, True), Match(good, False)])
    w.mods[g.key] = [ModSource("nexus", "G <b>VN</b>", "https://nexusmods.com/g/1", popularity=9, full_game=True),
                     ModSource("guide", "khác", "https://x/2")]
    w.fresh[g.key] = [F.Fresh("a", old.url, "outdated", 1.0, "đã lâu"), F.Fresh("b", good.url, "ok", 2e9)]
    _open(w, "G")
    assert [r[0] for r in w._vs_shown] == ["Cánh Cụt Team", "G <b>VN</b>", "The Red Team", "Mê Việt Hóa"]
    assert "G Remastered" in w._vs_shown[0][4] and w._vs_shown[2][1][0] == "VIP" and w._vs_shown[3][4] == "Đã lâu."
    assert "Xem 2 bản mod" in w.vn_box.text() and not w.vs_box.isHidden()
    from PySide6.QtWidgets import QLabel
    old_row = w.vs_list.itemAt(3).widget()                # lý do chỉ nằm trong chú thích khi rê chuột
    assert "Đã lâu" in old_row.toolTip() and not any("Đã lâu" in x.text() for x in old_row.findChildren(QLabel))
    w.vs_list.itemAt(0).widget().btn.click()
    w._open_web("file:///C:/x.exe")                       # chỉ mở trang web
    assert w.opened == [good.url]
    w.vn[g.key] = VNStatus(official=True, matches=[Match(old, True)]); w._show_vn(g)
    assert w.vs_box.isHidden()                            # Steam có sẵn tiếng Việt: không cần bản của nhóm


def test_quick_actions(win):
    w = win
    _open(w, "G")
    w.quick["folder"].click(); w.quick["play"].click()
    assert w.opened[0].startswith("file:///") and w.opened[1] == "steam://rungameid/77"
    w._running = True; w.quick["play"].click(); w._running = False
    assert len(w.opened) == 2                             # đang ghi bản dịch: không mở game
    _open(w, "H")
    assert not w.quick["play"].isEnabled() and not w.quick_card.isHidden()
    w.quick["folder"].click(); assert len(w.opened) == 2  # thư mục không còn: chỉ báo, không mở
    _open(w, "O")
    assert w.quick_card.isHidden()


def test_old_version_not_claimed_up_to_date():
    from vietsub.news import NewsItem
    m = [Match(Translation("mvh", "G", "u", free=True, updated=1000.0), True)]
    far, near = NewsItem("1", "a", "Tin nhỏ", "", 5000), NewsItem("1", "b", "Tin nhỏ", "", 500)
    info = {"u": F.PageInfo(updated=1000.0)}
    assert F.assess_game(m, [], info, [far])[0].status == "unknown"        # tin không với tới ngày của bản dịch
    assert F.assess_game(m, [], info, [far, near])[0].status == "ok"


def test_news_side_follows_achievements(win):
    w = win
    _open(w, "G")                                         # không có thành tựu: tin ở cột trái
    assert w.left_col.indexOf(w.news_card) >= 0 and w.right_col.indexOf(w.news_card) < 0


def test_no_gap_above_news_when_switching_games(win, monkeypatch):
    import gui.app as A
    from vietsub.steam import Achievement
    w, has = win, {"v": True}
    monkeypatch.setattr(A, "achievements", lambda *a: [Achievement("a", "A", "", False)] if has["v"] else [])
    w.games += [Game(name=n, path=w.games[0].path, appid=str(i)) for i, n in enumerate(("K1", "K2", "K3"), 100)]
    w._filter()
    for name, v in (("K1", True), ("K2", True), ("K3", True), ("G", False), ("K1", False), ("K2", True)):
        has["v"] = v
        _open(w, name)
        col, other = (w.right_col, w.left_col) if v else (w.left_col, w.right_col)
        assert col.indexOf(w.news_card) == col.count() - 2 and col.itemAt(col.count() - 1).spacerItem()   # ngay trên khoảng co giãn
        assert other.indexOf(w.news_card) < 0


def test_translate_button_beside_status(win):
    import time
    from PySide6.QtWidgets import QApplication
    w, g = win, win.games[0]
    w.vn[g.key] = VNStatus(official=False)
    _open(w, "O"); assert not w.btn_install.isHidden() and w.btn_go.isHidden()
    w._category = lambda _g: "free"; w._show_ai(); assert w.btn_install.text() == "Cài game"
    w._category = lambda _g: "none"; w._show_ai(); assert w.btn_install.text() == "Cài để dịch"
    _open(w, "G")
    assert w.btn_go.text() == "Dịch ngay" and not w.btn_go.isHidden() and w.btn_install.isHidden()
    assert w.vn_row.indexOf(w.btn_go) > w.vn_row.indexOf(w.vn_box) and w.job_box.isHidden()

    def wait():
        end = time.time() + 5
        while w._running and time.time() < end:
            QApplication.processEvents(); time.sleep(0.01)
    # đang dịch: tiến trình và nút Dừng thay chỗ nút Dịch ngay; xong thì trả lại
    w._translating = True; w.job_box.show(); w.btn_cancel.show(); w._show_ai()
    assert w.btn_go.isHidden()
    w._run(lambda wk: wk.progress.emit(1, 2), lambda r: None, "Đang dịch bằng AI...", step=2); wait()
    assert "1/2" in w.bar_text.text() and w.btn_cancel.isHidden() and not w.btn_go.isHidden()
    _open(w, "H"); assert w.job_box.isHidden()            # sang game khác: gọn lại


def test_old_app_translation_hidden_when_game_has_vietnamese(win):
    from vietsub.backup import BackupManager
    w, g = win, win.games[0]
    cat = {"v": "steam"}
    w._category = lambda _g: cat["v"]
    snap = BackupManager(g.key, g.path).translated_dir / "20261224-175821"
    (snap / "files").mkdir(parents=True); (snap / "files" / "a.pak").write_bytes(b"x")
    (snap / "manifest.json").write_text('{"files": {}}', encoding="utf-8")
    assert BackupManager(g.key, g.path).snapshots()
    for v, hidden in (("steam", True), ("free", True), ("none", False), ("mod", False)):
        cat["v"] = v
        _open(w, "H"); _open(w, "G")                       # mở lại từ đầu, không phải bấm lại game đang mở
        assert w.restore_card.isHidden() == hidden, v
        assert ("app" in w._filter_keys(g)["vn"]) != hidden
    assert "24/12/2026" in w.btn_reapply.toolTip() and not w.btn_reapply.isHidden()
    cat["v"] = "steam"; w._show_ai()                       # tình trạng tiếng Việt tra xong sau khi mở trang
    assert w.restore_card.isHidden()
    _open(w, "H"); w._show_ai(); assert w.restore_card.isHidden()
    from unittest import mock
    with mock.patch.object(BackupManager, "has_backup", lambda self: True):     # đang dùng trong game: luôn phải gỡ được
        _open(w, "G"); w._show_ai()
        assert not w.restore_card.isHidden() and not w.btn_restore.isHidden()


def test_app_translated_game_has_one_short_note(win):
    from unittest import mock
    from PySide6.QtWidgets import QLabel
    from vietsub.backup import BackupManager
    w, g = win, win.games[0]
    w.vn[g.key] = VNStatus(official=False)
    on = {"v": True}
    with mock.patch.object(BackupManager, "has_backup", lambda self: on["v"] and self.dir.name == g.key):
        _open(w, "H"); w._app_on.clear(); _open(w, "G")
        assert "Dịch AI bằng app" in w.vn_box.text() and "Chưa có" not in w.vn_box.text()
        assert w.btn_go.text() == "Dịch lại" and not w.restore_card.isHidden()
        assert [x.text() for x in w.restore_card.findChildren(QLabel)] == ["BẢN DỊCH CỦA APP"]
        on["v"] = False; w._refresh_restore(g)             # vừa khôi phục bản gốc: dòng chữ và nút đổi theo ngay
        assert "Chưa có bản Việt hóa" in w.vn_box.text() and w.btn_go.text() == "Dịch ngay"
        on["v"] = True; w._refresh_restore(g)
        assert "Dịch AI bằng app" in w.vn_box.text() and w.btn_go.text() == "Dịch lại"
        w.vn.pop(g.key); w._show_vn(g); assert "Dịch AI bằng app" in w.vn_box.text()
