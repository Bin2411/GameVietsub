"""Hộp "Kiểm tra file": dán đường dẫn file Việt hóa (hoặc kéo thả file vào) để quét, không phải đi tìm file."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QTextEdit, QVBoxLayout)

from vietsub import safety

from . import theme

LEVEL_COLOR = {safety.SAFE: theme.GREEN, safety.CAUTION: theme.GOLD, safety.DANGER: theme.RED}


def clean_path(text: str) -> str:
    """Đường dẫn người dùng dán vào: bỏ dấu ngoặc kép (Windows "Copy as path" thêm vào), khoảng trắng, file:///."""
    t = text.strip().strip('"').strip("'").strip()
    if t.lower().startswith("file:///"):
        from urllib.parse import unquote
        t = unquote(t[8:])
    return t


def path_problem(text: str) -> str:
    """Lý do đường dẫn chưa dùng được (rỗng nếu dùng được)."""
    t = clean_path(text)
    if not t:
        return "Dán đường dẫn của file cần kiểm tra."
    p = Path(t)
    if not p.exists():
        return "Không tìm thấy file theo đường dẫn này."
    if p.is_dir():
        return "Đây là thư mục, hãy dán đường dẫn của một file."
    return ""


class CheckFileDialog(QDialog):
    finished_scan = Signal(object, str)      # FileReport hoặc None, lỗi

    def __init__(self, vt_key: str = "", parent=None, scan=safety.scan_file):
        super().__init__(parent)
        self.vt_key, self.scan = vt_key, scan
        self.report = None
        self.setWindowTitle("Kiểm tra file Việt hóa")
        self.resize(720, 560)
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 18, 20, 18); lay.setSpacing(10)

        t = QLabel("Kiểm tra file Việt hóa"); t.setStyleSheet("font-size: 14pt; font-weight: 800;")
        hint = QLabel("Dán đường dẫn của file vào ô dưới (chuột phải vào file → “Sao chép đường dẫn”, hoặc "
                      "Ctrl+Shift+C), hoặc kéo thả file vào cửa sổ này.")
        hint.setWordWrap(True); hint.setStyleSheet(f"color: {theme.MUTED};")
        lay.addWidget(t); lay.addWidget(hint)

        row = QHBoxLayout(); row.setSpacing(8)
        self.path = QLineEdit(); self.path.setPlaceholderText(r'Ví dụ: "D:\Downloads\VietHoa_Game.zip"')
        self.path.setClearButtonEnabled(True)
        self.path.setMinimumHeight(36)
        browse = QPushButton("Chọn file…"); browse.setObjectName("ghost"); browse.setCursor(Qt.PointingHandCursor)
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1); row.addWidget(browse)
        lay.addLayout(row)
        self.err = QLabel(""); self.err.setStyleSheet(f"color: {theme.GOLD}; font-size: 9pt;")
        lay.addWidget(self.err)

        self.url = QLineEdit(); self.url.setPlaceholderText("Link trang đã tải file (không bắt buộc, để kiểm tra nguồn)")
        self.url.setClearButtonEnabled(True); self.url.setMinimumHeight(34)
        lay.addWidget(self.url)

        brow = QHBoxLayout()
        self.btn = QPushButton("🛡  Kiểm tra"); self.btn.setObjectName("primary"); self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self.start)
        self.state = QLabel(""); self.state.setStyleSheet(f"color: {theme.MUTED};")
        brow.addWidget(self.btn); brow.addWidget(self.state, 1)
        lay.addLayout(brow)

        self.result_card = QFrame(); self.result_card.setObjectName("card")
        rl = QVBoxLayout(self.result_card); rl.setContentsMargins(14, 12, 14, 12); rl.setSpacing(6)
        self.verdict = QLabel(""); self.verdict.setStyleSheet("font-size: 13pt; font-weight: 800;")
        self.detail = QTextEdit(); self.detail.setReadOnly(True); self.detail.setFrameShape(QFrame.NoFrame)
        self.detail.setStyleSheet("background: transparent;")
        rl.addWidget(self.verdict); rl.addWidget(self.detail, 1)
        self.result_card.hide()
        lay.addWidget(self.result_card, 1)
        lay.addStretch(0)

        self.path.textChanged.connect(self._validate)
        self.path.returnPressed.connect(self.start)
        self.finished_scan.connect(self._done)
        # có sẵn đường dẫn file trong clipboard thì điền luôn
        clip = clean_path(QApplication.clipboard().text() or "")
        if clip and len(clip) < 1000 and not path_problem(clip):
            self.path.setText(clip)
        self._validate()

    # ---------------------------------------------------------------- nhập đường dẫn
    def _validate(self):
        txt = self.path.text()
        prob = path_problem(txt)
        self.err.setText(prob if txt.strip() else "")
        self.btn.setEnabled(not prob and self.state.property("busy") is not True)
        return not prob

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Chọn file Việt hóa đã tải về", "",
                                           "File Việt hóa (*.zip *.rar *.7z *.exe *.msi *.pak *.dll);;Mọi file (*)")
        if p:
            self.path.setText(str(Path(p)))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.path.setText(str(Path(urls[0])))

    # ---------------------------------------------------------------- quét
    def start(self):
        if not self._validate():
            return
        path = Path(clean_path(self.path.text()))
        url = self.url.text().strip()
        self.state.setProperty("busy", True)
        self.btn.setEnabled(False)
        self.state.setText(f"Đang quét {path.name}… (Windows Defender có thể mất vài chục giây)")
        self.result_card.hide()

        def work():
            try:
                rep = self.scan(path, url, self.vt_key)
                self.finished_scan.emit(rep, "")
            except (RuntimeError, TypeError):
                pass
            except Exception as ex:           # file bị khóa, không đọc được...
                try:
                    self.finished_scan.emit(None, str(ex))
                except (RuntimeError, TypeError):
                    pass

        threading.Thread(target=work, daemon=True).start()

    def _done(self, rep, error: str):
        self.state.setProperty("busy", False)
        self.report = rep
        self._validate()
        if rep is None:
            self.state.setText("")
            self.err.setText(f"Không quét được file: {error[:200]}")
            return
        self.state.setText("Đã quét xong.")
        color = LEVEL_COLOR[rep.level]
        icon = {safety.SAFE: "✓", safety.CAUTION: "⚠", safety.DANGER: "✕"}[rep.level]
        self.verdict.setText(f"{icon}  {safety.LEVEL_TEXT[rep.level]}")
        self.verdict.setStyleSheet(f"font-size: 13pt; font-weight: 800; color: {color};")
        self.detail.setPlainText(rep.text().split("\n", 1)[1].strip())
        self.result_card.show()
