"""Các widget có hiệu ứng: thông báo trượt (toast), vòng quay chờ, thanh tiến trình mượt,
thanh các bước làm việc, huy hiệu trong bảng, hiệu ứng hiện dần và biểu tượng app."""
from __future__ import annotations

import math

from PySide6.QtCore import (QAbstractAnimation, QEvent, QEasingCurve, QParallelAnimationGroup, QPoint, QPointF,
                            QPropertyAnimation, QRect, QRectF, QSequentialAnimationGroup, QSize, Qt, QTimer,
                            QVariantAnimation, Property, QPauseAnimation)
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QHBoxLayout, QLabel, QProgressBar, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QWidget,
                               QAbstractButton)

from . import theme


# ---------------------------------------------------------------- hiện dần

def fade_in(w: QWidget, ms: int = 260, slide: int = 0) -> None:
    """Cho widget hiện dần (và trượt lên `slide` px nếu có)."""
    eff = QGraphicsOpacityEffect(w)
    w.setGraphicsEffect(eff)
    group = QParallelAnimationGroup(w)
    a = QPropertyAnimation(eff, b"opacity", w)
    a.setDuration(ms); a.setStartValue(0.0); a.setEndValue(1.0); a.setEasingCurve(QEasingCurve.OutCubic)
    group.addAnimation(a)
    if slide and w.parentWidget() is not None and w.parentWidget().layout() is None:
        p = w.pos()
        m = QPropertyAnimation(w, b"pos", w)
        m.setDuration(ms); m.setStartValue(p + QPoint(0, slide)); m.setEndValue(p)
        m.setEasingCurve(QEasingCurve.OutCubic)
        group.addAnimation(m)
    # gỡ hiệu ứng khi xong để chữ không bị mờ khi cuộn
    group.finished.connect(lambda: w.setGraphicsEffect(None))
    group.start(QAbstractAnimation.DeleteWhenStopped)


# ---------------------------------------------------------------- toast

class Toast(QLabel):
    """Thông báo nhỏ trượt vào từ góc trên bên phải rồi tự biến mất."""
    COLORS = {"info": theme.BLUE, "ok": theme.GREEN, "warn": theme.GOLD, "error": theme.RED}
    _active: list["Toast"] = []

    def __init__(self, parent: QWidget, text: str, kind: str = "info", ms: int = 3800):
        super().__init__(text, parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setMaximumWidth(380)
        self.setStyleSheet(f"QLabel#toast {{ border-left-color: {self.COLORS.get(kind, theme.BLUE)}; }}")
        self.adjustSize()
        self.setFixedWidth(min(380, max(240, self.sizeHint().width())))
        self.adjustSize()
        self._eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._eff)
        Toast._active = [t for t in Toast._active if t.isVisible()]
        offset = sum(t.height() + 10 for t in Toast._active)
        Toast._active.append(self)
        pw = parent.width()
        end = QPoint(pw - self.width() - 20, 76 + offset)
        start = end + QPoint(40, 0)
        self.move(start)
        self.show(); self.raise_()

        enter = QParallelAnimationGroup(self)
        for prop, a, b in ((b"pos", start, end), (b"opacity", 0.0, 1.0)):
            an = QPropertyAnimation(self if prop == b"pos" else self._eff, prop, self)
            an.setDuration(280); an.setStartValue(a); an.setEndValue(b); an.setEasingCurve(QEasingCurve.OutCubic)
            enter.addAnimation(an)
        leave = QPropertyAnimation(self._eff, b"opacity", self)
        leave.setDuration(400); leave.setStartValue(1.0); leave.setEndValue(0.0)
        seq = QSequentialAnimationGroup(self)
        seq.addAnimation(enter); seq.addAnimation(QPauseAnimation(ms, self)); seq.addAnimation(leave)
        seq.finished.connect(self._gone)
        seq.start()

    def _gone(self):
        if self in Toast._active:
            Toast._active.remove(self)
        self.deleteLater()

    def mousePressEvent(self, _e):
        self._gone()


# ---------------------------------------------------------------- vòng quay chờ

class Spinner(QWidget):
    def __init__(self, parent=None, size: int = 18, color: str = theme.ACCENT_2):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._color = QColor(color)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def _tick(self):
        self._angle = (self._angle + 6) % 360
        self.update()

    def start(self):
        self.show(); self._timer.start()

    def stop(self):
        self._timer.stop(); self.hide()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        pen = QPen(QColor(255, 255, 255, 30), 2.4); p.setPen(pen); p.drawEllipse(r)
        pen.setColor(self._color); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
        p.drawArc(r, -self._angle * 16, 100 * 16)


# ---------------------------------------------------------------- thanh tiến trình mượt

class SmoothProgress(QProgressBar):
    """Giá trị trượt mượt tới số mới; khi chưa biết tổng thì chạy hiệu ứng qua lại."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTextVisible(False)
        self.setFixedHeight(8)
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(350)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setRange(0, 1000)
        self.setValue(0)

    def animate_to(self, done: int, total: int):
        if self.maximum() == 0:
            self.setRange(0, 1000)
        target = int(1000 * done / max(total, 1))
        self._anim.stop()
        self._anim.setStartValue(self.value()); self._anim.setEndValue(target)
        self._anim.start()

    def busy(self, on: bool):
        if on:
            self.setRange(0, 0)       # Qt tự chạy hiệu ứng "đang làm"
        else:
            self.setRange(0, 1000)


# ---------------------------------------------------------------- tiến trình chung ở thanh trên cùng

class TaskProgress(QWidget):
    """Tên việc đang chạy + thanh chạy từ 0 đến 100% + số phần trăm. Tự ẩn khi mọi việc xong."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(10)
        self.label = QLabel(""); self.label.setStyleSheet(f"color: {theme.TEXT}; font-size: 9.5pt;")
        self.bar = SmoothProgress(); self.bar.setFixedWidth(240)
        self.bar._anim.setDuration(600)
        self.pct = QLabel("0%"); self.pct.setFixedWidth(44)
        self.pct.setStyleSheet(f"color: {theme.ACCENT_2}; font-weight: 700; font-size: 10pt;")
        self.pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.label); lay.addWidget(self.bar); lay.addWidget(self.pct)
        self.bar.valueChanged.connect(lambda v: self.pct.setText(f"{v // 10}%"))
        self._hide_timer = QTimer(self); self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self.hide()

    def update_state(self, label: str, frac: float):
        self._hide_timer.stop()
        if not self.isVisible():
            self.bar._anim.stop(); self.bar.setValue(0); self.show()
        self.label.setText(label)
        target = int(1000 * max(0.0, min(1.0, frac)))
        if target < self.bar.value():          # việc mới bắt đầu sau khi việc cũ xong: chạy lại từ 0
            self.bar._anim.stop(); self.bar.setValue(0)
        self.bar.animate_to(target, 1000)

    def finish(self, label: str = "Xong"):
        self.label.setText(label)
        self.bar.animate_to(1000, 1000)
        self._hide_timer.start(1600)


# ---------------------------------------------------------------- các bước làm việc

class StepBar(QWidget):
    """1 Quét → 2 Ước tính → 3 Dịch → 4 Ghi vào game. Bước đang chạy có chấm nhấp nháy."""
    STEPS = ["Quét game", "Ước tính chi phí", "Dịch bằng AI", "Ghi vào game"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(54)
        self.active = -1        # bước đang chạy
        self.done = -1          # các bước <= done đã xong
        self._pulse = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0); self._anim.setEndValue(1.0); self._anim.setDuration(1100)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_pulse)
        self._fill = 0.0        # đoạn nối giữa các bước chạy dần tới tiến độ mới
        self._fill_anim = QVariantAnimation(self)
        self._fill_anim.setDuration(450); self._fill_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fill_anim.valueChanged.connect(self._on_fill)

    def _on_pulse(self, v):
        self._pulse = float(v); self.update()

    def _on_fill(self, v):
        self._fill = float(v); self.update()

    def set_state(self, done: int, active: int = -1):
        self.done, self.active = done, active
        target = max(done, active - 0.5 if active >= 0 else done)
        self._fill_anim.stop()
        self._fill_anim.setStartValue(self._fill); self._fill_anim.setEndValue(float(max(target, 0)))
        self._fill_anim.start()
        if active >= 0:
            self._anim.start()
        else:
            self._anim.stop(); self._pulse = 0.0
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self.STEPS)
        w = self.width()
        xs = [int(w * (i + 0.5) / n) for i in range(n)]
        cy = 16
        # đường nối
        p.setPen(QPen(QColor(theme.BORDER), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(xs[0], cy, xs[-1], cy)
        if self._fill > 0:
            frac = min(self._fill, n - 1)
            x_end = xs[0] + (xs[-1] - xs[0]) * frac / (n - 1)
            g = QLinearGradient(xs[0], 0, xs[-1], 0)
            g.setColorAt(0, QColor(theme.ACCENT)); g.setColorAt(1, QColor(theme.ACCENT_2))
            p.setPen(QPen(QBrush(g), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(xs[0], cy, int(x_end), cy)
        f = QFont(self.font()); f.setPointSizeF(8.5)
        for i, (x, label) in enumerate(zip(xs, self.STEPS)):
            is_done, is_active = i <= self.done, i == self.active
            if is_active:
                halo = QColor(theme.ACCENT_2); halo.setAlphaF(0.35 * (1 - self._pulse))
                rr = 9 + 9 * self._pulse
                p.setPen(Qt.NoPen); p.setBrush(halo); p.drawEllipse(QPointF(x, cy), rr, rr)
            color = QColor(theme.GREEN if is_done and not is_active else theme.ACCENT if is_active else theme.SURFACE_2)
            p.setPen(QPen(QColor(theme.BORDER) if not (is_done or is_active) else color, 2))
            p.setBrush(color)
            p.drawEllipse(QPointF(x, cy), 9, 9)
            p.setPen(QColor("#0f1115") if (is_done or is_active) else QColor(theme.MUTED))
            f.setBold(True); p.setFont(f)
            mark = "✓" if is_done and not is_active else str(i + 1)
            p.drawText(QRectF(x - 9, cy - 9, 18, 18), Qt.AlignCenter, mark)
            f.setBold(is_active); p.setFont(f)
            p.setPen(QColor(theme.TEXT if (is_done or is_active) else theme.MUTED))
            p.drawText(QRectF(x - 70, cy + 13, 140, 18), Qt.AlignHCenter | Qt.AlignTop, label)


# ---------------------------------------------------------------- bảng game

class GameTable(QTableWidget):
    """Bảng chọn game: cả hàng sáng lên khi rê chuột, con trỏ bàn tay, hàng đang chọn có vạch đỏ bên trái."""

    def __init__(self, rows: int, cols: int, parent=None):
        super().__init__(rows, cols, parent)
        self.hover_row = -1
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setCursor(Qt.PointingHandCursor)
        self._corner_label = None

    def set_corner_text(self, text: str):
        """Chữ ở ô góc trên bên trái (tiêu đề của cột số thứ tự)."""
        btn = self.findChild(QAbstractButton)
        if btn is None:
            return
        if self._corner_label is None:
            self._corner_label = QLabel(btn)
            self._corner_label.setAlignment(Qt.AlignCenter)
            self._corner_label.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._corner_label.setStyleSheet(f"color: {theme.TEXT}; font-weight: 700; font-size: 9.5pt;"
                                             " background: transparent;")
            btn.installEventFilter(self)
        self._corner_label.setText(text)
        self._corner_label.resize(btn.size())

    def eventFilter(self, obj, e):
        if self._corner_label is not None and obj is self._corner_label.parent() and e.type() == QEvent.Resize:
            self._corner_label.resize(obj.size())
        return super().eventFilter(obj, e)

    def mouseMoveEvent(self, e):
        r = self.rowAt(int(e.position().y()))
        if r != self.hover_row:
            self.hover_row = r
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.hover_row = -1
        self.viewport().update()
        super().leaveEvent(e)


class RowDelegate(QStyledItemDelegate):
    """Tự vẽ nền của hàng (xen kẽ / rê chuột / đang chọn) để cả hàng đổi màu cùng lúc và thật rõ."""

    def __init__(self, table):
        super().__init__(table)
        self.table = table

    def paint_background(self, p: QPainter, opt: QStyleOptionViewItem, idx) -> QStyleOptionViewItem:
        sel = bool(opt.state & QStyle.State_Selected)
        hover = idx.row() == getattr(self.table, "hover_row", -1)
        if sel:
            bg = QColor(theme.ROW_SELECTED)
        elif hover:
            bg = QColor(theme.ROW_HOVER)
        else:
            bg = QColor(theme.ROW_ALT if idx.row() % 2 else theme.ROW)
        p.fillRect(opt.rect, bg)
        if sel and idx.column() == 0:
            p.fillRect(QRectF(opt.rect.x(), opt.rect.y(), 4, opt.rect.height()), QColor(theme.ACCENT))
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        o.state &= ~(QStyle.State_Selected | QStyle.State_MouseOver | QStyle.State_HasFocus)
        o.backgroundBrush = QBrush(Qt.NoBrush)
        if sel or hover:
            o.palette.setColor(QPalette.Text, QColor("#ffffff"))
            if idx.column() == 0:
                o.font.setBold(sel)
        if idx.column() == 0:
            o.rect = o.rect.adjusted(6, 0, 0, 0)
        return o

    def paint(self, p: QPainter, opt: QStyleOptionViewItem, idx):
        o = self.paint_background(p, opt, idx)
        o.widget.style().drawControl(QStyle.CE_ItemViewItem, o, p, o.widget)


# ---------------------------------------------------------------- huy hiệu trong bảng

class BadgeDelegate(RowDelegate):
    """Vẽ cột "Tiếng Việt" thành huy hiệu bo tròn; ô đang tra thì nhấp nháy."""

    def __init__(self, table, colors: dict[str, str]):
        super().__init__(table)
        self.table, self.colors = table, colors
        self.phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def pulse(self, on: bool):
        (self._timer.start if on else self._timer.stop)()
        self.table.viewport().update()

    def _tick(self):
        self.phase = (self.phase + 0.06) % 1.0
        self.table.viewport().update()

    def paint(self, p: QPainter, opt: QStyleOptionViewItem, idx):
        o = self.paint_background(p, opt, idx)
        text, cat = o.text, idx.data(Qt.UserRole + 1) or "unknown"
        if not text:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.colors.get(cat, theme.GRAY))
        fm = o.fontMetrics
        w = fm.horizontalAdvance(text) + 34
        bw = min(w, o.rect.width() - 12)
        r = QRectF(o.rect.x() + 14, o.rect.center().y() - 11, bw, 22)   # căn trái, cách mép 14px
        bg = QColor(c)
        alpha = 0.18
        if cat == "pending":
            alpha = 0.10 + 0.14 * (0.5 + 0.5 * math.sin(self.phase * 2 * math.pi))
        bg.setAlphaF(min(1.0, alpha + 0.08))
        p.setPen(Qt.NoPen); p.setBrush(bg); p.drawRoundedRect(r, 11, 11)
        p.setBrush(c); p.drawEllipse(QPointF(r.x() + 10, r.center().y()), 3, 3)
        p.setPen(c.lighter(125))
        p.drawText(r.adjusted(18, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                   fm.elidedText(text, Qt.ElideRight, int(r.width() - 22)))
        p.restore()

    def sizeHint(self, opt, idx):
        s = super().sizeHint(opt, idx)
        return QSize(s.width() + 30, max(s.height(), 36))


# ---------------------------------------------------------------- huy hiệu dạng nhãn

def pill(text: str, color: str) -> QLabel:
    lb = QLabel(text)
    c = QColor(color)
    lb.setStyleSheet(f"QLabel {{ background: rgba({c.red()},{c.green()},{c.blue()},0.16); color: {c.lighter(125).name()};"
                     f" border-radius: 11px; padding: 3px 10px; font-weight: 600; font-size: 9pt; }}")
    return lb


# ---------------------------------------------------------------- biểu tượng app

def paint_logo(size: int = 256) -> QPixmap:
    """Biểu tượng: ô bo tròn nền đỏ - vàng, tay cầm chơi game và ngôi sao vàng."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256.0
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor("#ff5a5f")); g.setColorAt(1, QColor("#b3262b"))
    p.setPen(Qt.NoPen); p.setBrush(g)
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 56 * s, 56 * s)
    # tay cầm
    pad = QPainterPath()
    pad.addRoundedRect(QRectF(40 * s, 104 * s, 176 * s, 92 * s), 46 * s, 46 * s)
    p.setBrush(QColor(255, 255, 255, 240)); p.drawPath(pad)
    p.setBrush(QColor("#b3262b"))
    p.drawRect(QRectF(70 * s, 141 * s, 40 * s, 14 * s))
    p.drawRect(QRectF(83 * s, 128 * s, 14 * s, 40 * s))
    p.drawEllipse(QPointF(166 * s, 136 * s), 10 * s, 10 * s)
    p.drawEllipse(QPointF(188 * s, 160 * s), 10 * s, 10 * s)
    # ngôi sao vàng
    star = QPainterPath()
    cx, cy, R, r = 128 * s, 66 * s, 38 * s, 15 * s
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = R if i % 2 == 0 else r
        pt = QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
        star.moveTo(pt) if i == 0 else star.lineTo(pt)
    star.closeSubpath()
    p.setBrush(QColor(theme.GOLD)); p.drawPath(star)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(paint_logo(n))
    return icon
