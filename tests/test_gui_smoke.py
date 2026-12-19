import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


def test_window_builds(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow, SettingsDialog

    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    assert "GameVietsub" in w.windowTitle()
    d = SettingsDialog(w.s, w)
    d.preset.setCurrentIndex(2)
    d.apply()
    assert w.s.model_long == "claude-haiku-5-5"
    w.toast("xin chào", "ok")
    w.steps.set_state(0, 1)
    w.bar.animate_to(3, 10)
    for i in range(w.f_sort.count()):               # mọi cách sắp xếp / ô lọc chạy không lỗi
        w.f_sort.setCurrentIndex(i)
    w._show_filters()
    for cb, _ in w.filter_pop.boxes.values():
        cb.setChecked(True)
    w._reset_filters()
    w.filter_pop.hide()
    w.close()


def test_filter_and_sort(tmp_path):
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    from vietsub.steam import Game

    QApplication.instance() or QApplication([])
    w = MainWindow()
    w._vn_running = False
    w.games = [Game(name="beta", path=tmp_path / "b", playtime_min=30),
               Game(name="Alpha", path=tmp_path / "a", playtime_min=0),
               Game(name="Gamma", path=tmp_path / "c", playtime_min=4000, playtime_2wks_min=60)]
    w.owned = [Game(name="Delta", path=tmp_path / "d", appid="9", source="owned", installed=False)]
    w.filter_pop.set_selected({})
    cats = {"beta": "steam", "Alpha": "none", "Gamma": "free", "Delta": "none"}
    box = lambda g, k: w.filter_pop.boxes[(g, k)][0]
    w._category = lambda g: cats[g.name]
    names = lambda: [x.name for x in w._visible_games()]
    assert names() == ["Alpha", "beta", "Delta", "Gamma"]            # A → Z, không phân biệt hoa thường
    box("inst", "installed").setChecked(True)
    assert names() == ["Alpha", "beta", "Gamma"]                     # chỉ game đã cài
    box("inst", "installed").setChecked(False); box("inst", "owned").setChecked(True)
    assert names() == ["Delta"]                                      # chỉ game chưa cài
    box("inst", "owned").setChecked(False)
    w.f_sort.setCurrentIndex(2)
    assert names()[:3] == ["Gamma", "beta", "Alpha"]                 # chơi nhiều nhất
    box("vn", "steam").setChecked(True); box("vn", "free").setChecked(True)
    assert names() == ["Gamma", "beta"]                              # cùng nhóm: HOẶC
    box("time", "5").setChecked(True)
    assert names() == ["Gamma"]                                      # khác nhóm: VÀ (trên 50 giờ)
    assert w.list.rowCount() == 1 and w.list.item(0, 3).text() == "66,7 giờ"
    assert "Lọc  ·  3" in w.btn_filter.text() and w.s.library_filters["vn"] == ["free", "steam"]
    w._header_sort(0)
    assert w.f_sort.currentIndex() == 0
    w._show_filters()
    assert w.filter_pop.boxes[("inst", "owned")][0].text().endswith("(1)")
    assert not w.list.verticalHeader().isHidden()                    # có số thứ tự
    w._reset_filters()
    assert w.list.rowCount() == 4 and w.s.library_filters == {}
    w.filter_pop.hide()
    w.close()


def test_detail_panel_by_category_and_worker_thread(tmp_path):
    import time
    from pathlib import Path
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication
    from gui.app import MainWindow
    from vietsub.steam import Game

    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w._vn_running = False
    (tmp_path / "g").mkdir()
    w.games = [Game(name="Game Thu", path=tmp_path / "g", source="manual")]
    cat = {"v": "none"}
    w._category = lambda g: cat["v"]
    w._filter()
    w.list.selectRow(0)
    assert w.stack.currentIndex() == 1
    assert not w.ai_card.isHidden()                                   # chưa có: hiện phần dịch
    assert not w.btn_go.isHidden() and w.plan_box.isHidden()          # gọn: chỉ một nút
    assert w.restore_card.isHidden()                                  # chưa dịch bằng app: không có nút khôi phục
    cat["v"] = "steam"
    w._show_ai()
    assert w.ai_card.isHidden()                                       # có sẵn: chỉ ghi chú
    assert w.vn_box.text().count("<br>") == 0                         # một dòng, không link tải

    # kết quả việc nền phải được xử lý trên luồng giao diện (trước đây chạy trên luồng nền -> treo)
    seen = {}
    w._run(lambda wk: 42, lambda r: seen.update(r=r, main=QThread.currentThread() is app.thread()))
    t0 = time.time()
    while "r" not in seen and time.time() - t0 < 10:
        app.processEvents()
    assert seen == {"r": 42, "main": True} and not w._running
    w.close()


def test_desktop_shortcut_and_icon(tmp_path):
    import struct
    from PySide6.QtWidgets import QApplication
    from gui import shortcut

    QApplication.instance() or QApplication([])
    ico = shortcut.write_ico(tmp_path / "a.ico")
    reserved, kind, count = struct.unpack("<HHH", ico.read_bytes()[:6])
    assert (reserved, kind, count) == (0, 1, 10)
    # khung 32x32 là bitmap 32-bit (không phải PNG) để Explorer và mọi phần của Windows đều vẽ được
    data = ico.read_bytes()
    entries = [struct.unpack("<BBBBHHII", data[6 + 16 * i: 22 + 16 * i]) for i in range(count)]
    e32 = next(e for e in entries if e[0] == 32)
    frame = data[e32[7]: e32[7] + e32[6]]
    assert struct.unpack("<IiiHH", frame[:16]) == (40, 32, 64, 1, 32)
    assert len(frame) == 40 + 32 * 32 * 4 + 4 * 32
    alpha = frame[40 + 3: 40 + 32 * 32 * 4: 4]
    assert max(alpha) == 255 and min(alpha) == 0            # có logo và có góc trong suốt
    e256 = next(e for e in entries if e[0] == 0)
    assert data[e256[7]: e256[7] + 8] == b"\x89PNG\r\n\x1a\n"
    target, args, workdir = shortcut.launch_target()
    assert "run_app.py" in args and target.lower().endswith(("pythonw.exe", "python.exe", "python"))
    calls = []

    def fake_run(cmd, **kw):
        calls.append(kw["env"])
        import subprocess
        return subprocess.CompletedProcess(cmd, 0, "", "")
    p = shortcut.create_desktop_shortcut(tmp_path / "Desktop", run=fake_run)
    import sys
    if sys.platform == "win32":
        assert p.name == "GameVietsub.lnk" and calls[0]["GV_LNK"] == str(p)
        assert calls[0]["GV_ICON"].endswith(".ico")
    else:
        assert p.exists()


def test_window_centered_and_crash_log(tmp_path, monkeypatch):
    import sys as _sys
    import threading as _th
    from PySide6.QtWidgets import QApplication
    import gui.app as A
    QApplication.instance() or QApplication([])
    w = A.MainWindow()
    A.place_window(w)
    area = QApplication.primaryScreen().availableGeometry()
    fr = w.frameGeometry()
    assert abs((fr.left() - area.left()) - (area.right() - fr.right())) <= 2
    w.close()
    old = (_sys.excepthook, _th.excepthook)
    try:
        A.install_crash_log()
        _sys.excepthook(ValueError, ValueError("boom-test"), None)
        log = (A.data_dir() / "logs" / "crash.log").read_text(encoding="utf-8")
        assert "boom-test" in log
    finally:
        import faulthandler
        faulthandler.disable()
        _sys.excepthook, _th.excepthook = old
