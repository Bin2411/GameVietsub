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
