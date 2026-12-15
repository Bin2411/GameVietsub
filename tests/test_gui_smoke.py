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
    w.close()
