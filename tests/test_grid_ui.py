"""PHẦN TEST - tính năng: giao diện mới (lưới ảnh bìa, thanh menu, chuyển trang) của bản 0.2.0.
Sẽ xóa sau khi người dùng xác nhận giao diện này đã hoàn chỉnh."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


@pytest.fixture
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    from vietsub.steam import Game
    QApplication.instance() or QApplication([])
    w = MainWindow()
    w._vn_running = False
    for n in ("a", "b"):
        (tmp_path / n).mkdir()
    w.games = [Game(name="Alpha", path=tmp_path / "a", source="manual"),
               Game(name="Beta", path=tmp_path / "b", source="manual")]
    w.owned = [Game(name="Delta", path=tmp_path / "d", source="owned", installed=False)]
    w.filter_pop.set_selected({}); w._app_on.clear(); w._app_tr.clear()
    w._category = lambda g: "none"
    w._filter()
    yield w
    w.close()


def test_cards_match_table_and_open_detail(win):
    w = win
    assert [c.name for c in w.grid.cards] == ["Alpha", "Beta", "Delta"]
    assert w.grid.cards[0].status == "Chưa có Việt hóa" and w.grid.cards[2].status.startswith("Chưa cài")
    w.grid.picked.emit(1)
    assert w.left_stack.currentIndex() == 3 and w.stack.currentIndex() == 1 and w.title.text() == "Beta"
    w.btn_back.click()
    assert w.left_stack.currentIndex() == 0 and w.tab_lib.isChecked()
    w.tab_wish.click(); w.tab_lib.click(); w.grid.picked.emit(1)      # qua wishlist rồi mở lại đúng game đó
    assert w.stack.currentIndex() == 1 and w.title.text() == "Beta"


def test_running_job_keeps_its_game(win):
    w = win
    w.grid.picked.emit(0)
    w._running = True
    w.show_library(); w.grid.picked.emit(1)
    assert w.title.text() == "Alpha" and w.current().name == "Alpha" and w.left_stack.currentIndex() == 0
    w.grid.picked.emit(0)
    assert w.left_stack.currentIndex() == 3
    w._running = False


def test_card_updates_search_and_view(win):
    w = win
    g = w.games[0]
    w._app_active = lambda x: x is g
    w._refresh_restore(g)
    assert w.grid.cards[0].footer == "VIỆT HÓA" and w.grid.cards[0].status == "Đã Việt hóa bằng app"
    w.search.setText("bet")
    assert [c.name for c in w.grid.cards] == ["Beta"]
    w.search.setText("khong co")
    assert w.grid.cards == [] and not w.grid.grab().isNull()
    w._toggle_view()
    assert w.view_stack.currentIndex() == 1 and w.s.library_view == "list"


def test_card_footer_by_status(win):
    from vietsub.steam import Game
    w, g = win, win.games[0]
    cat = {}
    w._category = lambda _g: cat["v"]
    look = lambda x: (w._card(x).footer, w._card(x).action)
    for v, want in (("steam", "TIẾNG VIỆT"), ("free", "CÓ BẢN VIỆT HÓA"), ("mod", "CÓ BẢN VIỆT HÓA")):
        cat["v"] = v
        assert look(g) == (want, "")
    for v, rest in (("unknown", ""), ("paid", "CÓ BẢN TRẢ PHÍ"), ("none", "CHƯA VIỆT HÓA")):
        cat["v"] = v
        assert look(g) == (rest, "DỊCH NGAY") and look(w.owned[0]) == (rest, "CÀI ĐỂ DỊCH")
    # chưa tải xong: chưa dịch được nên không đổi chữ
    assert look(Game(name="Dang tai", path=g.path, installed=False)) == ("CHƯA VIỆT HÓA", "")
    cat["v"] = "pending"
    assert look(g) == ("", "")
    w._app_active = lambda _g: True
    assert look(g) == ("VIỆT HÓA", "")
