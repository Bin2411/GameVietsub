"""Khung cửa sổ của app: nền sao, thanh menu trên cùng (thay thanh tiêu đề Windows), nút biểu tượng, thẻ công cụ."""
from __future__ import annotations

import random
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from . import theme

# ---------------------------------------------------------------- biểu tượng nét mảnh (khung 24x24)
_ICONS = {
    "bell": '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 7h-17S6 15 6 9"/><path d="M10 20a2.2 2.2 0 0 0 4 0"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.3-4L3 9.5"/><path d="M3 4v5.5h5.5"/><path d="M4 13a8 8 0 0 0 14.3 4l2.7-2.5"/>'
               '<path d="M21 20v-5.5h-5.5"/>',
    "settings": '<path d="M3 6h9M18 6h3M3 12h3M12 12h9M3 18h9M18 18h3"/><path d="M15 3.5v5M9 9.5v5M15 15.5v5"/>',
    "update": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v4h16v-4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "gamepad": '<path d="M7 7h10a5 5 0 0 1 5 5l-1 5a2.4 2.4 0 0 1-4.3.8L15 15H9l-1.7 2.800A2.4 2.4 0 0 1 3 17l-1-5a5 5 0 0 1 5-5z"/>'
               '<path d="M8 9.500v3M6.500 11h3M16 11h.01"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.500 7.800-8 9-4.500-1.200-8-4-8-9V6z"/><path d="M8.500 12l2.500 2.500 4.500-5"/>',
    "desktop": '<path d="M3 4h18v12H3zM8 20h8M12 16v4"/>',
    "grid": '<path d="M4 4h6v7H4zM14 4h6v7h-6zM4 15h6v5H4zM14 15h6v5h-6z"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3.500 6h.01M3.500 12h.01M3.500 18h.01"/>',
    "play": '<path d="M7 4.500l12 7.500-12 7.500z"/>',
    "folder": '<path d="M3 6h6l2 2.500h10V19H3z"/>',
    "min": '<path d="M6 12h12"/>',
    "max": '<path d="M6.500 6.500h11v11h-11z"/>',
    "restore": '<path d="M5.500 9h9.500v9.500H5.500z"/><path d="M9 9V5.500h9.500V15H15"/>',
    "close": '<path d="M6.500 6.500l11 11M17.500 6.500l-11 11"/>',
}


def draw_icon(p: QPainter, name: str, rect: QRectF, color: str) -> None:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>')
    QSvgRenderer(QByteArray(svg.encode())).render(p, rect)


def line_icon(name: str, color: str = "#ffffff", size: int = 18) -> QIcon:
    """Biểu tượng nét mảnh để gắn vào nút có chữ."""
    pm = QPixmap(size * 3, size * 3); pm.fill(Qt.transparent)
    p = QPainter(pm); draw_icon(p, name, QRectF(pm.rect()), color); p.end()
    return QIcon(pm)


def _fader(w: QWidget, ms: int, on_value) -> QVariantAnimation:
    a = QVariantAnimation(w)
    a.setDuration(ms); a.setEasingCurve(QEasingCurve.OutCubic)
    a.valueChanged.connect(on_value)
    return a


def _run(a: QVariantAnimation, start: float, end: float) -> None:
    a.stop(); a.setStartValue(float(start)); a.setEndValue(float(end)); a.start()


# ---------------------------------------------------------------- nền sao

class StarBackground(QWidget):
    """Nền trời đêm: dải tinh vân xanh - tím và các ngôi sao. Vẽ một lần cho mỗi cỡ cửa sổ rồi dùng lại."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm: QPixmap | None = None

    def _render(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        w, h = max(1, self.width()), max(1, self.height())
        pm = QPixmap(int(w * dpr), int(h * dpr)); pm.setDevicePixelRatio(dpr)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0, QColor("#050817")); base.setColorAt(0.5, QColor("#071232")); base.setColorAt(1, QColor("#04060f"))
        p.fillRect(0, 0, w, h, base)
        for cx, cy, r, color, a in ((.30, .10, .42, "#1448c8", 105), (.62, .55, .40, "#0f3fb4", 95),
                                    (.08, .75, .34, "#3a1fa0", 80), (.92, .20, .30, "#0c3c9c", 80),
                                    (.80, .95, .32, "#4a1fb8", 60), (.45, .85, .28, "#0a5aa8", 55)):
            g = QRadialGradient(QPointF(cx * w, cy * h), r * max(w, h))
            c = QColor(color); c.setAlpha(a); g.setColorAt(0, c)
            c = QColor(color); c.setAlpha(a // 3); g.setColorAt(0.5, c)
            c = QColor(color); c.setAlpha(0); g.setColorAt(1, c)
            p.fillRect(0, 0, w, h, g)
        rnd = random.Random(7)                              # cố định để đổi cỡ cửa sổ sao không nhảy lung tung
        p.setPen(Qt.NoPen)
        for _ in range(260):
            x, y, s = rnd.random() * w, rnd.random() * h, rnd.choice((.5, .6, .7, .9, 1.2))
            p.setBrush(QColor(200, 220, 255, rnd.randint(50, 190)))
            p.drawEllipse(QPointF(x, y), s, s)
        for _ in range(12):                                 # vài sao lớn có quầng sáng
            x, y, r = rnd.random() * w, rnd.random() * h, rnd.uniform(5, 10)
            g = QRadialGradient(QPointF(x, y), r)
            g.setColorAt(0, QColor(190, 225, 255, 210)); g.setColorAt(.25, QColor(80, 160, 255, 90))
            g.setColorAt(1, QColor(60, 120, 255, 0))
            p.setBrush(g); p.drawEllipse(QPointF(x, y), r, r)
        p.end()
        return pm

    def resizeEvent(self, e):
        self._pm = None
        super().resizeEvent(e)

    def paintEvent(self, _e):
        if self._pm is None or self._pm.devicePixelRatio() != self.devicePixelRatioF():
            self._pm = self._render()
        QPainter(self).drawPixmap(0, 0, self._pm)


# ---------------------------------------------------------------- nút biểu tượng

class IconButton(QPushButton):
    """Nút chỉ có biểu tượng. Chữ (text) không vẽ ra nhưng vẫn dùng cho trình đọc màn hình."""

    def __init__(self, icon: str, tip: str, parent=None, size: int = 36, danger: bool = False):
        super().__init__(tip, parent)
        self.icon_name = icon
        self.count = 0
        self.dot = False
        self._danger = danger
        self._h = 0.0
        self.setFixedSize(size, size)
        self.setToolTip(tip); self.setCursor(Qt.PointingHandCursor)
        self._anim = _fader(self, 160, lambda v: (setattr(self, "_h", float(v)), self.update()))

    def set_icon(self, icon: str) -> None:
        self.icon_name = icon; self.update()

    def set_count(self, n: int) -> None:
        self.count = n; self.update()

    def set_dot(self, on: bool) -> None:
        self.dot = on; self.update()

    def sizeHint(self) -> QSize:
        return self.size()

    def enterEvent(self, e):
        _run(self._anim, self._h, 1); super().enterEvent(e)

    def leaveEvent(self, e):
        _run(self._anim, self._h, 0); super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        on = 1.0 if self.isChecked() else self._h
        if on or self.isDown():
            c = QColor(theme.RED if self._danger else theme.ACCENT)
            c.setAlphaF(min(1.0, (.85 if self._danger else .38) * on + (.2 if self.isDown() else 0)))
            p.setPen(Qt.NoPen); p.setBrush(c); p.drawRoundedRect(r, 10, 10)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.ACCENT_2), 1.4)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(r, 10, 10)
        s = 20.0
        draw_icon(p, self.icon_name, QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s),
                  "#ffffff" if on > .5 else "#cfd4f2")
        if self.count:
            t = str(self.count) if self.count < 100 else "99+"
            f = QFont(self.font()); f.setPixelSize(10); f.setBold(True); p.setFont(f)
            w = max(16, p.fontMetrics().horizontalAdvance(t) + 8)
            b = QRectF(self.width() - w - 1, 2, w, 16)
            p.setPen(Qt.NoPen); p.setBrush(QColor(theme.GOLD)); p.drawRoundedRect(b, 8, 8)
            p.setPen(QColor("#1a1200")); p.drawText(b, Qt.AlignCenter, t)
        elif self.dot:
            p.setPen(Qt.NoPen); p.setBrush(QColor(theme.GOLD))
            p.drawEllipse(QPointF(self.width() - 9, 9), 4.5, 4.5)


# ---------------------------------------------------------------- menu trên cùng

class NavBar(QWidget):
    """Các mục TRÒ CHƠI / WISHLIST / CÔNG CỤ ngăn bằng vạch chéo, gạch chân tím trượt sang mục đang chọn."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QHBoxLayout(self); self.lay.setContentsMargins(14, 0, 14, 0); self.lay.setSpacing(0)
        self.buttons: list[QPushButton] = []
        self._x = -1.0
        self._anim = _fader(self, 260, lambda v: (setattr(self, "_x", float(v)), self.update()))
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Expanding)

    def add(self, text: str) -> QPushButton:
        b = QPushButton(text); b.setObjectName("nav"); b.setCheckable(True); b.setFocusPolicy(Qt.TabFocus); b.setCursor(Qt.PointingHandCursor)
        b.toggled.connect(lambda on, b=b: on and self._slide(b))
        self.lay.addWidget(b); self.buttons.append(b)
        return b

    def set_compact(self, on: bool) -> None:
        for b in self.buttons:
            b.setProperty("compact", on); b.style().unpolish(b); b.style().polish(b)

    def _target(self, b) -> float:
        return b.x() + b.width() / 2

    def _slide(self, b):
        if self._x < 0 or not self.isVisible():
            self._x = -1.0; self.update()
        else:
            _run(self._anim, self._x, self._target(b))

    def resizeEvent(self, e):
        self._x = -1.0
        super().resizeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.2))
        h = self.height()
        for x in [b.x() for b in self.buttons] + [self.buttons[-1].geometry().right()]:
            p.drawLine(QPointF(x + 6, 12), QPointF(x - 6, h - 12))
        cur = next((b for b in self.buttons if b.isChecked()), None)
        if cur:
            if self._x < 0:
                self._x = self._target(cur)
            x, y = self._x, h / 2 + 14
            p.setPen(Qt.NoPen)
            g = QLinearGradient(x - 24, 0, x + 24, 0)
            g.setColorAt(0, QColor(theme.ACCENT)); g.setColorAt(1, QColor(theme.ACCENT_2)); p.setBrush(g)
            p.drawPolygon(QPolygonF([QPointF(x - 24, y), QPointF(x + 26, y), QPointF(x + 22, y + 4), QPointF(x - 24, y + 4)]))


class ProfilePill(QWidget):
    """Ảnh đại diện và tên tài khoản Steam đang đăng nhập trên máy."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name, self.avatar, self.compact = "", None, False
        self.setFixedHeight(36); self.setToolTip("Tài khoản Steam trên máy này")
        self.hide()

    def set_user(self, name: str, avatar: Path | None) -> None:
        self.name = name
        pm = QPixmap(str(avatar)) if avatar and avatar.exists() else QPixmap()
        self.avatar = None if pm.isNull() else pm
        self.setVisible(bool(name)); self._fit()

    def set_compact(self, on: bool) -> None:
        self.compact = on; self._fit()

    def _font(self) -> QFont:
        f = QFont(self.font()); f.setPointSizeF(10); f.setWeight(QFont.DemiBold)
        return f

    def _fit(self):
        from PySide6.QtGui import QFontMetrics
        w = 36 if self.compact else 36 + min(150, QFontMetrics(self._font()).horizontalAdvance(self.name)) + 26
        self.setFixedWidth(w); self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setPen(QPen(QColor(255, 255, 255, 95), 1.3)); p.setBrush(QColor(255, 255, 255, 14))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 17, 17)
        c = QRectF(5, 5, 26, 26)
        p.setPen(Qt.NoPen)
        if self.avatar:
            br = QBrush(self.avatar)
            from PySide6.QtGui import QTransform
            s = 26 / max(1, self.avatar.width())
            br.setTransform(QTransform().translate(5, 5).scale(s, s)); p.setBrush(br); p.drawEllipse(c)
        else:
            p.setBrush(QColor(theme.ACCENT)); p.drawEllipse(c)
            p.setPen(QColor("white")); p.setFont(self._font()); p.drawText(c, Qt.AlignCenter, self.name[:1].upper())
        if not self.compact:
            p.setFont(self._font()); p.setPen(QColor(theme.TEXT))
            t = p.fontMetrics().elidedText(self.name, Qt.ElideRight, 150)
            p.drawText(QRectF(39, 0, self.width() - 44, self.height()), Qt.AlignVCenter | Qt.AlignLeft, t)


class TitleBar(QFrame):
    """Thanh trên cùng: kéo để di chuyển cửa sổ, bấm đúp để phóng to / thu lại."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("header"); self.setFixedHeight(56)

    def mousePressEvent(self, e):
        h = self.window().windowHandle()
        if e.button() == Qt.LeftButton and h:
            h.startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.window().toggle_max()


class SectionTitle(QWidget):
    """Tiêu đề trang chữ rộng, kèm đường kẻ có chấm sáng kéo dài sang phải."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.text = text
        self.setFixedHeight(38); self.setMinimumWidth(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_text(self, t: str):
        self.text = t; self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        f = QFont("Segoe UI Black"); f.setPointSizeF(15); f.setStretch(116); p.setFont(f)
        p.setPen(QColor("white"))
        t = p.fontMetrics().elidedText(self.text, Qt.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, t)
        x, y, end = p.fontMetrics().horizontalAdvance(t) + 24, self.height() / 2 + 2, self.width() - 12
        if end - x < 60:
            return
        p.setPen(QPen(QColor(150, 170, 255, 90), 1)); p.drawLine(QPointF(x, y), QPointF(end, y))
        p.drawLine(QPointF(end + 5, y - 12), QPointF(end - 5, y + 12))
        g = QRadialGradient(QPointF(x + 40, y), 9)
        g.setColorAt(0, QColor(255, 255, 255, 240)); g.setColorAt(.35, QColor(150, 180, 255, 130))
        g.setColorAt(1, QColor(100, 120, 255, 0))
        p.setPen(Qt.NoPen); p.setBrush(g); p.drawEllipse(QPointF(x + 40, y), 9, 9)


class ToolCard(QAbstractButton):
    """Thẻ công cụ: biểu tượng, tên và mô tả ngắn."""

    def __init__(self, icon: str, title: str, desc: str, parent=None):
        super().__init__(parent)
        self.icon_name, self.desc = icon, desc
        self.setText(title); self.setAccessibleDescription(desc)
        self.setCursor(Qt.PointingHandCursor); self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(250, 128); self.setMaximumHeight(136)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._h = 0.0
        self._anim = _fader(self, 200, lambda v: (setattr(self, "_h", float(v)), self.update()))

    def sizeHint(self):
        return QSize(320, 160)

    def enterEvent(self, e):
        _run(self._anim, self._h, 1); super().enterEvent(e)

    def leaveEvent(self, e):
        _run(self._anim, self._h, 0); super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 6 - 4 * self._h, -2, -2 - 4 * self._h)
        if self.isDown():
            r.translate(0, 3)
        p.setBrush(QColor(18 + int(18 * self._h), 24 + int(8 * self._h), 66 + int(40 * self._h), 205))
        edge = QColor(theme.ACCENT if self._h > .05 or self.hasFocus() else "#8f9cff")
        edge.setAlphaF(max(.22, self._h, .9 if self.hasFocus() else 0))
        p.setPen(QPen(edge, 1.4)); p.drawRoundedRect(r, 10, 10)
        box = QRectF(r.x() + 18, r.y() + 18, 44, 44)
        g = QLinearGradient(box.topLeft(), box.bottomRight())
        g.setColorAt(0, QColor(theme.ACCENT)); g.setColorAt(1, QColor(theme.BLUE))
        p.setPen(Qt.NoPen); p.setBrush(g); p.drawRoundedRect(box, 9, 9)
        draw_icon(p, self.icon_name, box.adjusted(10, 10, -10, -10), "#ffffff")
        f = QFont(self.font()); f.setPointSizeF(12); f.setBold(True); p.setFont(f); p.setPen(QColor("white"))
        p.drawText(QRectF(box.right() + 14, box.y(), r.right() - box.right() - 26, 44), Qt.AlignVCenter, self.text())
        f.setPointSizeF(9.5); f.setBold(False); p.setFont(f); p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(box.x(), box.bottom() + 10, r.width() - 36, r.bottom() - box.bottom() - 16),
                   Qt.TextWordWrap | Qt.AlignTop, self.desc)


class FloatingBar(QFrame):
    """Khung nổi ở góc dưới bên phải cho tiến trình đang chạy: hiện ở mọi trang, tự ẩn cùng nội dung."""

    def __init__(self, inner: QWidget, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("floating")
        lay = QHBoxLayout(self); lay.setContentsMargins(16, 10, 10, 10); lay.addWidget(inner)
        self.inner = inner
        inner.installEventFilter(self); parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, o, e):
        t = e.type()
        if o is self.inner and t in (QEvent.ShowToParent, QEvent.HideToParent):
            self.setVisible(t == QEvent.ShowToParent); self.place()
        elif t == QEvent.Resize and o is self.parentWidget():
            self.place()
        return False

    def event(self, e):
        r = super().event(e)
        if e.type() == QEvent.LayoutRequest:
            self.place()
        return r

    def place(self):
        self.adjustSize()
        par = self.parentWidget()
        self.move(par.width() - self.width() - 22, par.height() - self.height() - 18); self.raise_()


# ---------------------------------------------------------------- cửa sổ không viền trên Windows

_WM_NCCALCSIZE, _WM_NCHITTEST = 0x83, 0x84
_EDGE = 7


class FramelessMixin:
    """Bỏ thanh tiêu đề Windows nhưng giữ đổi cỡ ở cạnh, kéo sát mép để chia màn hình, bóng đổ và bo góc."""

    def init_frameless(self) -> None:
        self._native = sys.platform == "win32" and QGuiApplication.platformName() == "windows"
        if self._native:
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint
                                | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint)

    def apply_native_frame(self) -> None:
        if not getattr(self, "_native", False):
            return
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        hwnd = wintypes.HWND(int(self.winId()))
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
        u.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        style = u.GetWindowLongPtrW(hwnd, -16)
        u.SetWindowLongPtrW(hwnd, -16, style | 0x00C00000 | 0x00040000 | 0x00010000 | 0x00020000)
        corner = ctypes.c_int(2)                                   # Windows 11: bo góc cửa sổ
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), 4)
        u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)

    def toggle_max(self) -> None:
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def nativeEvent(self, kind, message):
        if getattr(self, "_native", False) and bytes(kind) == b"windows_generic_MSG":
            import ctypes
            from ctypes import wintypes
            m = wintypes.MSG.from_address(int(message))
            if m.message == _WM_NCCALCSIZE and m.wParam:
                u = ctypes.windll.user32
                if u.IsZoomed(wintypes.HWND(m.hWnd)):              # phóng to: Windows đẩy viền ra ngoài màn hình
                    r = wintypes.RECT.from_address(m.lParam)
                    dpi = u.GetDpiForWindow(wintypes.HWND(m.hWnd)) or 96
                    pad = u.GetSystemMetricsForDpi(92, dpi)
                    fx, fy = u.GetSystemMetricsForDpi(32, dpi) + pad, u.GetSystemMetricsForDpi(33, dpi) + pad
                    r.left += fx; r.right -= fx; r.top += fy; r.bottom -= fy
                return True, 0
            if m.message == _WM_NCHITTEST and not self.isMaximized():
                u = ctypes.windll.user32
                r = wintypes.RECT(); u.GetWindowRect(wintypes.HWND(m.hWnd), ctypes.byref(r))
                x = ctypes.c_short(m.lParam & 0xFFFF).value
                y = ctypes.c_short((m.lParam >> 16) & 0xFFFF).value
                e = int(_EDGE * self.devicePixelRatioF())
                col = 0 if x < r.left + e else 2 if x >= r.right - e else 1
                row = 0 if y < r.top + e else 2 if y >= r.bottom - e else 1
                hit = ((13, 12, 14), (10, 1, 11), (16, 15, 17))[row][col]
                if hit != 1:
                    return True, hit
        return super().nativeEvent(kind, message)
