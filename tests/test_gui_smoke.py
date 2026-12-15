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
    w.chips[4].click()   # lọc "Chưa có" không lỗi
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
    assert not w.ai_card.isHidden() and w.btn_force_ai.isHidden()      # chưa có: hiện phần dịch
    assert not w.btn_go.isHidden() and w.plan_box.isHidden()          # gọn: chỉ một nút
    assert w.restore_card.isHidden()                                  # chưa dịch bằng app: không có nút khôi phục
    cat["v"] = "steam"
    w._show_ai()
    assert w.ai_card.isHidden() and not w.btn_force_ai.isHidden()     # có sẵn: chỉ ghi chú
    w.btn_force_ai.click()
    assert not w.ai_card.isHidden()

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
    assert (reserved, kind, count) == (0, 1, 7)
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
