"""Hộp "So sánh model": dịch thử vài câu của game bằng 3 model, đặt cạnh nhau cùng chi phí cả game."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from vietsub import compare

from . import theme

USD_VND = 26000


def money(usd: float) -> str:
    vnd = usd * USD_VND
    return f"${usd:.2f} (≈ {vnd:,.0f}₫)".replace(",", ".") if usd >= 0.01 else f"≈ {vnd:,.0f}₫".replace(",", ".")


class CompareDialog(QDialog):
    done_signal = Signal(object, str)

    def __init__(self, pipeline, plan, parent=None, models=compare.MODELS):
        super().__init__(parent)
        self.pl, self.plan, self.models = pipeline, plan, models
        self.samples = compare.pick_samples([it for _, b in plan.batches for it in b])
        self.results: list[compare.ModelResult] = []
        self.chosen: compare.ModelResult | None = None
        self.setWindowTitle("So sánh model dịch")
        self.resize(1180, 720)
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 16, 18, 16); lay.setSpacing(10)
        t = QLabel("So sánh model trên chữ thật của game"); t.setStyleSheet("font-size: 14pt; font-weight: 800;")
        est = compare.sample_estimate(pipeline, plan, self.samples, models)
        self.intro = QLabel(f"Dịch thử {len(self.samples)} câu (cả câu ngắn lẫn lời thoại) bằng {len(models)} model để "
                            f"bạn tự so chất lượng. Chi phí dịch thử khoảng {money(est)}; bản dịch thử của model bạn "
                            "chọn được giữ lại, không trả tiền lại.")
        self.intro.setWordWrap(True); self.intro.setStyleSheet(f"color: {theme.MUTED};")
        lay.addWidget(t); lay.addWidget(self.intro)

        self.table = QTableWidget(len(self.samples) + 2, 1 + len(models))
        self.table.setHorizontalHeaderLabels(["Câu gốc"] + [lbl for _, lbl in models])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)          # hiện đủ câu để so sánh
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        for c in range(1 + len(models)):
            hh.setSectionResizeMode(c, QHeaderView.Stretch)
        for r, it in enumerate(self.samples):
            cell = QTableWidgetItem(it.core); cell.setToolTip(it.core)
            cell.setForeground(Qt.gray if it.kind == "short" else Qt.white)
            self.table.setItem(r, 0, cell)
        n = len(self.samples)
        for r, label in ((n, "Chi phí dịch thử"), (n + 1, "Dự kiến dịch cả game")):
            c = QTableWidgetItem(label); f = c.font(); f.setBold(True); c.setFont(f)
            self.table.setItem(r, 0, c)
        for k, (m, _) in enumerate(models):            # chi phí cả game: biết ngay, chưa cần gọi AI
            self._set(n + 1, 1 + k, money(compare.projected(pipeline, plan, m)), bold=True)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout(); row.setSpacing(8)
        self.state = QLabel(""); self.state.setStyleSheet(f"color: {theme.MUTED};")
        self.btn_run = QPushButton("▶  Dịch thử"); self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run)
        row.addWidget(self.btn_run); row.addWidget(self.state, 1)
        self.pick_btns = []
        for k, (m, lbl) in enumerate(models):
            b = QPushButton(f"Dùng {lbl}"); b.setEnabled(False)
            b.clicked.connect(lambda _=False, i=k: self._pick(i))
            self.pick_btns.append(b); row.addWidget(b)
        close = QPushButton("Đóng"); close.clicked.connect(self.reject); row.addWidget(close)
        lay.addLayout(row)
        self.done_signal.connect(self._done)
        for b in (self.btn_run, close, *self.pick_btns):
            b.setCursor(Qt.PointingHandCursor)

    def _set(self, r, c, text, bold=False, color=None):
        it = QTableWidgetItem(text); it.setToolTip(text)
        if bold:
            f = it.font(); f.setBold(True); it.setFont(f)
        if color:
            from PySide6.QtGui import QBrush, QColor
            it.setForeground(QBrush(QColor(color)))
        self.table.setItem(r, c, it)

    def run(self):
        self.btn_run.setEnabled(False)
        self.state.setText("Đang dịch thử…")

        def work():
            try:
                res = compare.run_compare(self.pl, self.plan, self.samples, self.models,
                                          progress=lambda d, t: None)
                self.done_signal.emit(res, "")
            except (RuntimeError, TypeError):
                pass
            except Exception as e:
                try:
                    self.done_signal.emit([], str(e)[:200])
                except (RuntimeError, TypeError):
                    pass

        threading.Thread(target=work, daemon=True).start()

    def _done(self, results, error: str):
        self.results = results
        if error:
            self.state.setText(f"Lỗi: {error}"); self.btn_run.setEnabled(True)
            return
        n = len(self.samples)
        for k, r in enumerate(results):
            for i, t in enumerate(r.translations):
                self._set(i, 1 + k, t if t is not None else ("⚠ " + r.error if r.error else "⚠ lỗi ký hiệu"),
                          color=None if t is not None else theme.GOLD)
            self._set(n, 1 + k, money(r.sample_usd))
            self.pick_btns[k].setEnabled(not r.error)
        self.table.resizeRowsToContents()
        total = sum(r.sample_usd for r in results)
        self.state.setText(f"Xong, đã tốn {money(total)}. Chọn model dịch tự nhiên nhất mà giá hợp lý.")

    def _pick(self, k: int):
        self.chosen = self.results[k]
        compare.choose_model(self.pl, self.plan, self.samples, self.chosen)
        self.accept()
