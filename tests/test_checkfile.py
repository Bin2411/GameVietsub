"""Hộp kiểm tra file: dán đường dẫn (có/không dấu ngoặc kép), kiểm tra hợp lệ, quét trên luồng nền."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui.checkfile import CheckFileDialog, clean_path, path_problem
from vietsub import safety


def app():
    return QApplication.instance() or QApplication([])


def test_clean_and_validate(tmp_path):
    f = tmp_path / "Viet Hoa.zip"; f.write_bytes(b"x")
    assert clean_path(f'  "{f}"  ') == str(f)
    assert clean_path("file:///C:/a%20b.zip") == "C:/a b.zip"
    assert path_problem(f'"{f}"') == ""
    assert "Không tìm thấy" in path_problem(str(tmp_path / "khong_co.zip"))
    assert "thư mục" in path_problem(str(tmp_path))
    assert path_problem("  ")


def test_dialog_scans_pasted_path(tmp_path):
    a = app()
    f = tmp_path / "vh.zip"; f.write_bytes(b"PK")
    calls = []

    def fake_scan(path, url, key):
        calls.append((path, url))
        c = safety.Check(); c.add(safety.CAUTION, "Thử nghiệm")
        return safety.FileReport(path, "abc", c)

    d = CheckFileDialog("", None, scan=fake_scan)
    d.path.setText("")
    assert not d.btn.isEnabled()
    d.path.setText(str(tmp_path / "sai.zip"))
    assert not d.btn.isEnabled() and "Không tìm thấy" in d.err.text()
    d.path.setText(f'"{f}"')                         # dán kiểu "Copy as path" của Windows
    d.url.setText("https://viethoagame.com/x")
    assert d.btn.isEnabled() and d.err.text() == ""
    d.btn.click()
    t0 = time.time()
    while d.report is None and time.time() - t0 < 5:
        a.processEvents()
    assert calls == [(f, "https://viethoagame.com/x")]
    assert not d.result_card.isHidden() and "Cần cẩn thận" in d.verdict.text()
    assert "Thử nghiệm" in d.detail.toPlainText()
