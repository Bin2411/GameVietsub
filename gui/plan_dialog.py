"""Popup kết quả quét (trước khi dịch bằng AI) và danh sách bản Việt hóa dạng mod / của cộng đồng."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme
from .widgets import SmoothProgress, StepBar, pill

SITE_COLORS = {"nexus": theme.ORANGE, "workshop": theme.BLUE, "guide": theme.GRAY}
SAFETY = ("Mod do người chơi tự đăng: đọc hướng dẫn cài và bình luận trước khi tải. File tải ngoài Steam nên "
          "kiểm tra bằng nút \"Kiểm tra file\" trước khi chạy.")


class SourceRow(QFrame):
    """Một bản mod: nền tảng, tên (bấm để mở), độ phổ biến, ngày cập nhật, mô tả ngắn."""

    def __init__(self, src, parent=None):
        super().__init__(parent)
        self.src = src
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(src.url)
        lay = QVBoxLayout(self); lay.setContentsMargins(14, 10, 14, 10); lay.setSpacing(4)
        top = QHBoxLayout(); top.setSpacing(8)
        top.addWidget(pill(src.site_name, SITE_COLORS.get(src.site, theme.GRAY)))
        if src.full_game:
            top.addWidget(pill("Bản dịch cả game", theme.GREEN))
        title = QLabel(src.title); title.setStyleSheet("font-weight: 700; font-size: 10.5pt;")
        title.setWordWrap(True)
        top.addWidget(title, 1)
        lay.addLayout(top)
        meta = [m for m in (src.popularity_text,
                            time.strftime("cập nhật %d/%m/%Y", time.localtime(src.updated)) if src.updated else "",
                            f"tác giả {src.author}" if src.author else "") if m]
        if meta:
            ml = QLabel("  ·  ".join(meta)); ml.setObjectName("muted")
            lay.addWidget(ml)
        if src.summary:
            sm = QLabel(src.summary[:220] + ("…" if len(src.summary) > 220 else ""))
            sm.setObjectName("muted"); sm.setWordWrap(True)
            lay.addWidget(sm)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            QDesktopServices.openUrl(QUrl(self.src.url))
        super().mouseReleaseEvent(e)


class SourcesList(QWidget):
    def __init__(self, items: list, limit: int = 0, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        self.rows = [SourceRow(s) for s in (items[:limit] if limit else items)]
        for r in self.rows:
            lay.addWidget(r)


class SourcesDialog(QDialog):
    def __init__(self, game: str, items: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Bản Việt hóa dạng mod: {game}")
        self.resize(780, 640)
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 16, 18, 16); lay.setSpacing(10)
        t = QLabel(f"Bản Việt hóa dạng mod cho {game}"); t.setStyleSheet("font-size: 14pt; font-weight: 800;")
        full = sum(1 for s in items if s.full_game)
        sub = QLabel(f"{len(items)} bản tìm thấy trên Nexus Mods, Steam Workshop và hướng dẫn Steam"
                     + (f", trong đó {full} bản dịch cả game." if full else ".") + " Bấm vào một bản để mở trang tải.")
        sub.setObjectName("muted"); sub.setWordWrap(True)
        lay.addWidget(t); lay.addWidget(sub)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.NoFrame)
        self.list = SourcesList(items)
        box = QWidget(); bl = QVBoxLayout(box); bl.setContentsMargins(0, 0, 6, 0)
        bl.addWidget(self.list); bl.addStretch(1)
        sc.setWidget(box)
        lay.addWidget(sc, 1)
        warn = QLabel("⚠  " + SAFETY); warn.setWordWrap(True); warn.setStyleSheet(f"color: {theme.GOLD};")
        lay.addWidget(warn)
        row = QHBoxLayout(); row.addStretch(1)
        close = QPushButton("Đóng"); close.clicked.connect(self.reject); close.setCursor(Qt.PointingHandCursor)
        row.addWidget(close)
        lay.addLayout(row)


class PlanDialog(QDialog):
    """Popup chi tiết sau khi quét: số dòng, chi phí, font, các bản mod có sẵn. Dịch hoặc đóng (Đóng / X)."""

    def __init__(self, plan_box: QWidget, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Dịch Việt hóa bằng AI")
        self.setModal(True)
        self.resize(980, 760)
        lay = QVBoxLayout(self); lay.setContentsMargins(22, 18, 22, 18); lay.setSpacing(12)
        self.title = QLabel(""); self.title.setStyleSheet("font-size: 15pt; font-weight: 800;")
        self.title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.sub = QLabel(""); self.sub.setObjectName("muted"); self.sub.setWordWrap(True)
        self.sub.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(self.title); lay.addWidget(self.sub)
        # --- đang quét: hiện ngay khi bấm "Dịch Việt hóa"
        self.scan_box = QFrame(); self.scan_box.setObjectName("card")
        sl = QVBoxLayout(self.scan_box); sl.setContentsMargins(16, 14, 16, 14); sl.setSpacing(10)
        self.steps = StepBar()
        self.bar = SmoothProgress()
        self.scan_text = QLabel(""); self.scan_text.setObjectName("muted"); self.scan_text.setWordWrap(True)
        sl.addWidget(self.steps); sl.addWidget(self.bar); sl.addWidget(self.scan_text)
        lay.addWidget(self.scan_box)
        # --- không tìm được chữ / lỗi
        self.empty = QLabel(""); self.empty.setWordWrap(True); self.empty.setObjectName("muted")
        self.empty.setStyleSheet(f"color: {theme.GOLD}; font-size: 10.5pt;")
        lay.addWidget(self.empty); self.empty.hide()
        # bản Việt hóa có sẵn (mod): gợi ý thử trước khi tốn tiền dịch
        self.mods = QFrame(); self.mods.setObjectName("card")
        ml = QVBoxLayout(self.mods); ml.setContentsMargins(16, 12, 16, 12); ml.setSpacing(8)
        self.mods_head = QLabel(""); self.mods_head.setWordWrap(True)
        self.mods_head.setStyleSheet(f"color: {theme.GREEN}; font-weight: 700; font-size: 11pt;")
        self.mods_body = QVBoxLayout(); self.mods_body.setSpacing(8)
        self.btn_all_mods = QPushButton("Xem tất cả"); self.btn_all_mods.setCursor(Qt.PointingHandCursor)
        hr = QHBoxLayout(); hr.addWidget(self.mods_head, 1); hr.addWidget(self.btn_all_mods)
        ml.addLayout(hr); ml.addLayout(self.mods_body)
        lay.addWidget(self.mods)
        self.mods.hide()
        self.plan_scroll = sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.NoFrame)
        holder = QWidget(); hl = QVBoxLayout(holder); hl.setContentsMargins(0, 0, 6, 0)
        hl.addWidget(plan_box); hl.addStretch(1)
        sc.setWidget(holder)
        lay.addWidget(sc, 1)
        lay.addStretch(0)                   # khi chưa có kết quả: dồn nội dung lên trên, không giãn chữ
        # nút Đóng luôn thấy (lúc đang quét hoặc khi không tìm được chữ)
        self.foot = QHBoxLayout(); self.foot.addStretch(1)
        self.btn_live = QPushButton("🎮  Dịch khi đang chơi"); self.btn_live.setObjectName("primary")
        self.btn_live.setCursor(Qt.PointingHandCursor); self.btn_live.hide()
        self.btn_live.setToolTip("Cài plugin dịch (không sửa file game): chữ hiện trong game được gửi về app để dịch")
        self.foot.addWidget(self.btn_live)
        self.btn_close = QPushButton("Đóng"); self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self.reject)
        self.foot.addWidget(self.btn_close)
        lay.addLayout(self.foot)
        self.scanning = False
        self._items: list = []
        self._game = ""
        self.btn_all_mods.clicked.connect(lambda: SourcesDialog(self._game, self._items, self).exec())

    def begin_scan(self, game: str):
        """Mở popup ngay khi bấm "Dịch Việt hóa": quét file chữ, tính chi phí (chưa tốn tiền)."""
        self.scanning = True
        self._game = game
        self.title.setText(f"Dịch Việt hóa: {game}")
        self.sub.show()
        self.sub.setText("Đang quét file chữ tiếng Anh của game và tính chi phí. Chưa tốn tiền cho tới khi bạn bấm "
                         "\"Bắt đầu dịch\". Game lớn có thể mất vài phút.")
        self.steps.set_state(-1, 0)
        self.bar.busy(True)
        self.scan_text.setText("Đang quét game…")
        self.scan_box.show(); self.empty.hide(); self.plan_scroll.hide(); self.btn_close.show(); self.btn_live.hide()
        self._stretch(True)
        self.show(); self.raise_(); self.activateWindow()

    def set_progress(self, done: int, total: int, text: str = ""):
        if self.bar.maximum() == 0:
            self.bar.busy(False)
        self.bar.animate_to(done, total)
        if text:
            self.scan_text.setText(text)

    def _stretch(self, on: bool):
        """Lúc quét / báo lỗi: khoảng trống dồn xuống dưới; lúc có kết quả: vùng kết quả chiếm chỗ."""
        lay = self.layout()
        lay.setStretch(lay.indexOf(self.plan_scroll), 0 if on else 1)
        lay.setStretch(lay.count() - 2, 1 if on else 0)

    def show_empty(self, text: str):
        """Quét xong nhưng không có chữ dịch được (hoặc lỗi): ghi rõ lý do, vẫn gợi ý bản mod nếu có."""
        self.scanning = False
        self.scan_box.hide(); self.plan_scroll.hide()
        self.empty.setText(text); self.empty.show(); self.btn_close.show()
        self._stretch(True)

    def show_plan(self):
        self.scanning = False
        self.scan_box.hide(); self.empty.hide(); self.plan_scroll.show(); self.btn_close.hide(); self.btn_live.hide()
        self._stretch(False)

    def set_game(self, game: str, summary: str):
        self._game = game
        self.title.setText(f"Kết quả quét: {game}")
        self.sub.setText(summary); self.sub.setVisible(bool(summary))

    def set_sources(self, items: list):
        """Hiện tối đa 2 bản mod tốt nhất (ưu tiên bản dịch cả game)."""
        self._items = items or []
        while self.mods_body.count():
            it = self.mods_body.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self._items:
            self.mods.hide()
            return
        full = [s for s in self._items if s.full_game]
        self.mods_head.setText(
            (f"✓ Đã có {len(full)} bản Việt hóa dạng mod cho game này: nên thử trước khi dịch bằng AI (miễn phí)."
             if full else f"Có {len(self._items)} mod tiếng Việt liên quan (chưa chắc là bản dịch cả game)."))
        self.mods_head.setStyleSheet(f"color: {theme.GREEN if full else theme.GOLD}; font-weight: 700; "
                                     "font-size: 11pt;")
        self.mods_body.addWidget(SourcesList(full or self._items, limit=2))
        self.btn_all_mods.setText(f"Xem tất cả ({len(self._items)})")
        self.mods.show()
