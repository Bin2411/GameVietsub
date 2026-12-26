"""Lưới ảnh bìa game: mỗi game một thẻ bìa đứng, bên dưới là tên và tình trạng tiếng Việt."""
from __future__ import annotations

import queue
import threading
import time
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPen, QPixmap, QTransform)
from PySide6.QtWidgets import QSizePolicy, QWidget

from vietsub.paths import data_dir
from vietsub.steam import library_images

from . import theme

POSTER_URL = "https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_600x900.jpg"
RATIO = 1.79            # cao / rộng của thẻ bìa: dáng thanh
KEEP = 160              # số ảnh bìa giữ trong bộ nhớ


@dataclass
class Card:
    key: str
    name: str
    appid: str = ""
    status: str = ""
    color: str = theme.MUTED
    footer: str = ""                # chữ ở chân bìa: tình trạng tiếng Việt
    footer_color: str = theme.ACCENT_2
    soft: bool = False              # chưa có Việt hóa: chữ chân bìa màu xám nhạt
    action: str = ""                # chữ thay vào chân bìa khi rê chuột
    dim: bool = False               # chưa cài


class _Relay(QObject):
    done = Signal(str, QImage, bool)        # khóa game, ảnh (rỗng: không có), có phải bìa đứng thật không


class PosterLoader:
    """Đọc ảnh bìa ở luồng nền: ảnh Steam có sẵn trên máy → ảnh đã tải trước đó → máy chủ ảnh Steam → ảnh ngang."""

    def __init__(self, width_px: int = 420, workers: int = 5):
        self.root = None
        self.width_px, self.workers = width_px, workers
        self.relay = _Relay()
        self.q: queue.LifoQueue = queue.LifoQueue()       # thẻ vừa hiện ra trên màn hình được tải trước
        self._started = False
        self._stop = False

    def request(self, key: str, appid: str) -> None:
        if not self._started:
            self._started = True
            for _ in range(self.workers):
                threading.Thread(target=self._work, daemon=True).start()
        self.q.put((key, appid))

    def stop(self) -> None:
        self._stop = True
        if self._started:
            for _ in range(self.workers):
                self.q.put(None)

    def _work(self):
        while not self._stop:
            job = self.q.get()
            if job is None:
                return
            try:
                img, real = self._load(job[1])
            except Exception:
                img, real = QImage(), False
            try:
                self.relay.done.emit(job[0], img, real)
            except RuntimeError:                           # cửa sổ đã đóng
                return

    def _load(self, appid: str) -> tuple[QImage, bool]:
        if not appid:
            return QImage(), False
        local = library_images(self.root, appid) if self.root else {}
        if "capsule" in local:
            img = self._tall(QImage(str(local["capsule"])))
            if not img.isNull():
                return img, True
        d = data_dir() / "steamcache" / "posters"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{appid}.jpg"
        if not f.exists():
            try:
                req = urllib.request.Request(POSTER_URL.format(appid=appid), headers={"User-Agent": "GameVietsub"})
                with urllib.request.urlopen(req, timeout=12) as r:
                    data = r.read()
                if not QImage.fromData(data).isNull():
                    f.write_bytes(data)
            except OSError:
                pass
        if f.exists():
            img = self._tall(QImage(str(f)))
            if not img.isNull():
                return img, True
        for k in ("hero", "header"):
            if k in local:
                img = QImage(str(local[k]))
                if not img.isNull():
                    return self._scaled(img), False
        return QImage(), False

    def _scaled(self, img: QImage) -> QImage:
        """Cắt giữa theo dáng thẻ rồi thu nhỏ (dùng cho ảnh ngang, không có chữ sát mép)."""
        if img.isNull():
            return img
        w, h = img.width(), img.height()
        cw = min(w, int(h / RATIO)); ch = min(h, int(cw * RATIO))
        img = img.copy((w - cw) // 2, (h - ch) // 2, cw, ch)
        return img.scaledToWidth(self.width_px, Qt.SmoothTransformation) if cw > self.width_px else img

    def _tall(self, img: QImage) -> QImage:
        """Bìa Steam (2:3) thành dáng thẻ cao: giữ nguyên cả ảnh để không cắt tên game, phần dưới kéo dài bằng
        chính màu của bìa (ảnh phản chiếu làm mờ), tối nhẹ dần. Nền tối cho chữ do _paint_footer_bg vẽ thêm."""
        if img.isNull():
            return img
        img = img.scaledToWidth(self.width_px, Qt.SmoothTransformation)
        w, h, full = img.width(), img.height(), int(self.width_px * RATIO)
        if h >= full:
            return img.copy(0, 0, w, full)
        extra, feather = full - h, int(h * 0.07)
        n = min(extra, h)
        tail = img.copy(0, h - n, w, n).flipped(Qt.Vertical)
        soft = tail.scaled(5, 3, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        while soft.width() < w:                               # phóng to dần từng bước: màu chuyển mịn, không có sọc
            soft = soft.scaled(soft.width() * 2, soft.height() * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        layer = QImage(w, extra + feather, QImage.Format_ARGB32_Premultiplied); layer.fill(Qt.transparent)
        p = QPainter(layer); p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, w, extra + feather), soft)
        g = QLinearGradient(0, 0, 0, feather)                 # mép trên tan dần vào ảnh: không thấy đường nối
        g.setColorAt(0, QColor(0, 0, 0, 0)); g.setColorAt(1, QColor(0, 0, 0, 255))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(layer.rect(), g); p.end()
        out = QImage(w, full, QImage.Format_RGB32); out.fill(QColor("black"))
        p = QPainter(out)
        p.drawImage(0, 0, img); p.drawImage(0, h - feather, layer)
        g = QLinearGradient(0, h - feather, 0, full)
        g.setColorAt(0, QColor(0, 0, 0, 0)); g.setColorAt(1, QColor(0, 0, 0, 115))
        p.fillRect(QRectF(0, h - feather, w, extra + feather), g)
        p.end()
        return out


class GameGrid(QWidget):
    picked = Signal(int)                 # vị trí thẻ được chọn
    focus_moved = Signal(QRect)          # để vùng cuộn đi theo khi dùng phím mũi tên

    GAP, TEXT_H, MIN_W, PAD, PAD_R = 24, 54, 178, 14, 44

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cards: list[Card] = []
        self.index: dict[str, int] = {}
        self.loader = PosterLoader()
        self.loader.relay.done.connect(self._on_poster)
        self._pix: OrderedDict[str, tuple[QPixmap | None, bool]] = OrderedDict()
        self._loading: set[str] = set()
        self._shown_at: dict[str, float] = {}        # lúc ảnh bìa tải xong: ảnh hiện dần
        self._born: dict[str, float] = {}            # lúc thẻ xuất hiện: thẻ trượt lên lần lượt
        self._hover: dict[str, float] = {}
        self._cur, self._down, self._focus = -1, -1, -1
        self._cols, self._cw = 1, self.MIN_W
        self.setMouseTracking(True); self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._timer = QTimer(self); self._timer.setInterval(16); self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------ dữ liệu
    def set_cards(self, cards: list[Card]) -> None:
        now, fresh = time.monotonic(), 0
        for c in cards:
            if c.key not in self.index:
                self._born[c.key] = now + min(fresh, 14) * 0.035
                fresh += 1
        self.cards = cards
        self.index = {c.key: i for i, c in enumerate(cards)}
        self._born = {k: v for k, v in self._born.items() if k in self.index}
        self._cur = self._down = -1
        self._focus = min(self._focus, len(cards) - 1)
        self._hover.clear()
        self.setCursor(Qt.ArrowCursor)
        self._relayout(); self.update(); self._timer.start()

    def update_card(self, c: Card) -> None:
        i = self.index.get(c.key)
        if i is not None and self.cards[i] != c:
            self.cards[i] = c
            self.update(self._area(i))

    # ------------------------------------------------------------ bố cục
    def _relayout(self):
        w = max(1, self.width() - self.PAD - self.PAD_R)
        self._cols = max(1, (w + self.GAP) // (self.MIN_W + self.GAP))
        if w > 1500:                                 # màn hình rộng: bìa to hơn thay vì quá nhiều cột
            self._cols = max(6, (w + self.GAP) // (214 + self.GAP))
        self._cw = (w - self.GAP * (self._cols - 1)) / self._cols
        rows = -(-len(self.cards) // self._cols)
        h = int(rows * (self._cw * RATIO + self.TEXT_H + self.GAP)) + self.PAD if rows else 260
        if h != self.height():
            self.setFixedHeight(h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.oldSize().width() != e.size().width():
            self._relayout()

    def card_rect(self, i: int) -> QRectF:
        r, c = divmod(i, self._cols)
        return QRectF(self.PAD + c * (self._cw + self.GAP),
                      self.PAD + r * (self._cw * RATIO + self.TEXT_H + self.GAP), self._cw, self._cw * RATIO)

    def _area(self, i: int) -> QRect:
        return self.card_rect(i).adjusted(-14, -14, 14, self.TEXT_H + 14).toAlignedRect()

    def _at(self, pos: QPointF) -> int:
        for i in self._visible(QRect(pos.toPoint(), pos.toPoint())):
            if self.card_rect(i).adjusted(0, 0, 0, self.TEXT_H).contains(pos):
                return i
        return -1

    def _visible(self, r: QRect) -> range:
        rh = self._cw * RATIO + self.TEXT_H + self.GAP
        a = max(0, int((r.top() - self.PAD - 14) // rh)) * self._cols
        b = (int((r.bottom() - self.PAD + 14) // rh) + 1) * self._cols
        return range(a, min(max(b, a), len(self.cards)))

    # ------------------------------------------------------------ chuột, bàn phím
    def _set_cur(self, i: int):
        if i != self._cur:
            self._cur = i
            self.setCursor(Qt.PointingHandCursor if i >= 0 else Qt.ArrowCursor)
            self._timer.start()

    def mouseMoveEvent(self, e):
        self._set_cur(self._at(e.position()))

    def leaveEvent(self, _e):
        self._set_cur(-1)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._down = self._at(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        i, self._down = self._down, -1
        self.update()
        if e.button() == Qt.LeftButton and i >= 0 and i == self._at(e.position()):
            self._focus = i
            self.picked.emit(i)

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -self._cols, Qt.Key_Down: self._cols}.get(e.key())
        if step and self.cards:
            new = self._focus + step if self._focus >= 0 else 0
            if 0 <= new < len(self.cards):
                self._focus = new
                self.focus_moved.emit(self._area(new))
            self.update()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and 0 <= self._focus < len(self.cards):
            self.picked.emit(self._focus)
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e); self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e); self.update()

    # ------------------------------------------------------------ hiệu ứng
    def _tick(self):
        if not self.isVisible():
            self._timer.stop()
            return
        now, busy = time.monotonic(), False
        cur = self.cards[self._cur].key if 0 <= self._cur < len(self.cards) else None
        if cur is not None:
            self._hover.setdefault(cur, 0.0)
        for k in list(self._hover):
            goal, v = (1.0 if k == cur else 0.0), self._hover[k]
            if v != goal:
                v += (goal - v) * 0.24
                self._hover[k] = goal if abs(goal - v) < 0.01 else v
                busy = True
                if k in self.index:
                    self.update(self._area(self.index[k]))
            elif goal == 0.0:
                del self._hover[k]
        for i in self._visible(self.visibleRegion().boundingRect()):
            k = self.cards[i].key
            if k in self._loading or now - self._born.get(k, 0) < 0.5 or now - self._shown_at.get(k, 0) < 0.4:
                busy = True
                self.update(self._area(i))
        if not busy:
            self._timer.stop()

    def _on_poster(self, key: str, img: QImage, real: bool):
        self._loading.discard(key)
        self._pix[key] = (None if img.isNull() else QPixmap.fromImage(img), real)
        self._shown_at[key] = time.monotonic()
        while len(self._pix) > KEEP:
            old, _ = self._pix.popitem(last=False)
            self._shown_at.pop(old, None)
        if key in self.index:
            self.update(self._area(self.index[key])); self._timer.start()

    # ------------------------------------------------------------ vẽ
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        if not self.cards:
            f = QFont(self.font()); f.setPointSizeF(13); p.setFont(f); p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "Không có game nào khớp. Thử bỏ lọc hoặc tìm tên khác.")
            return
        now = time.monotonic()
        for i in self._visible(e.rect()):
            if self._area(i).intersects(e.rect()):
                self._paint_card(p, i, now)

    def _paint_card(self, p: QPainter, i: int, now: float):
        c, r = self.cards[i], self.card_rect(i)
        t = max(0.0, min(1.0, (now - self._born.get(c.key, 0)) / 0.38))
        ease = 1 - (1 - t) ** 3
        h = self._hover.get(c.key, 0.0)
        p.save()
        p.setOpacity(ease)
        p.translate(0, 22 * (1 - ease))
        s = 1 + 0.03 * h - (0.03 if i == self._down else 0)
        p.save()
        p.translate(r.center()); p.scale(s, s); p.translate(-r.center())
        rad = 13
        focused = i == self._focus and self.hasFocus()
        p.setPen(Qt.NoPen)
        if h > 0.02:                                                  # quầng tím quanh thẻ đang rê chuột
            for k in range(5, 0, -1):
                g = QColor(theme.ACCENT); g.setAlphaF(0.10 * h); p.setBrush(g)
                p.drawRoundedRect(r.adjusted(-k * 2, -k * 2, k * 2, k * 2), rad + k * 2, rad + k * 2)
        base = QLinearGradient(r.topLeft(), r.bottomRight())
        dark = c.dim and self._pix.get(c.key, (None,))[0] is not None      # chưa cài: bìa tối đi, không ám màu
        base.setColorAt(0, QColor("#04060f" if dark else "#2a1690"))
        base.setColorAt(1, QColor("#04060f" if dark else "#120a4a"))
        p.setBrush(base); p.drawRoundedRect(r, rad, rad)
        entry = self._pix.get(c.key)
        if entry is None:
            if c.key not in self._loading:
                self._loading.add(c.key)
                self.loader.request(c.key, c.appid)
                if not self._timer.isActive():
                    self._timer.start()
            x = r.x() + r.width() * (((now * 0.9) % 1.6) * 1.6 - 0.6)      # dải sáng chạy khi đang tải ảnh
            g = QLinearGradient(x, r.y(), x + r.width() * 0.6, r.y() + 40)
            g.setColorAt(0, QColor(255, 255, 255, 0)); g.setColorAt(.5, QColor(255, 255, 255, 34))
            g.setColorAt(1, QColor(255, 255, 255, 0))
            p.setBrush(g); p.drawRoundedRect(r, rad, rad)
        else:
            self._pix.move_to_end(c.key)
            pm, real = entry
            if pm is not None:
                k = max(r.width() / pm.width(), r.height() / pm.height())
                br = QBrush(pm)
                br.setTransform(QTransform().translate(r.x(), r.y()).scale(k, k))
                p.setOpacity(ease * min(1.0, (now - self._shown_at.get(c.key, 0)) / 0.35) * (0.62 + 0.38 * h if c.dim else 1))
                p.setBrush(br); p.drawRoundedRect(r, rad, rad)
                p.setOpacity(ease)
            if pm is None or not real:                                 # không có bìa đứng: ghi tên game lên thẻ
                g = QLinearGradient(0, r.center().y(), 0, r.bottom())
                g.setColorAt(0, QColor(0, 0, 0, 0)); g.setColorAt(1, QColor(0, 0, 0, 210))
                p.setBrush(g); p.drawRoundedRect(r, rad, rad)
                f = QFont("Segoe UI Black"); f.setPointSizeF(max(11.0, self._cw / 15)); p.setFont(f)
                p.setPen(QColor("white"))
                p.drawText(r.adjusted(14, 14, -14, -44 if c.footer or c.action else -20), Qt.AlignHCenter | Qt.AlignBottom | Qt.TextWordWrap, c.name)
        a = (1.0 if focused else h) if c.action else 0.0                # chữ tình trạng mờ đi, chữ mời dịch hiện lên
        self._paint_footer_bg(p, r, rad, ease * max(a, 1.0 if c.footer else 0.0))
        if c.footer:
            self._paint_footer_text(p, r, c.footer, c.footer_color, ease * (1 - a), "#d5d9ee" if c.soft else "#ffffff")
        if c.action:
            self._paint_footer_text(p, r, c.action, theme.ACCENT_2, ease * a, "#ffffff")
        edge = QColor(theme.ACCENT_2 if (h > .05 or focused) else "#ffffff")
        edge.setAlphaF(1.0 if focused else 0.10 + 0.75 * h)
        p.setPen(QPen(edge, 1 + h + (1.4 if focused else 0))); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)
        p.restore()

        y = r.bottom() + 9
        f = QFont(self.font()); f.setPointSizeF(11); f.setWeight(QFont.DemiBold); p.setFont(f)
        p.setPen(QColor("white" if not c.dim or h > .5 else "#c3c8e4"))
        p.drawText(QRectF(r.x(), y, r.width(), 24), Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(c.name, Qt.ElideRight, int(r.width())))
        p.setPen(Qt.NoPen); p.setBrush(QColor(c.color)); p.drawEllipse(QPointF(r.x() + 4, y + 34), 3.6, 3.6)
        f.setPointSizeF(9); f.setWeight(QFont.Normal); p.setFont(f); p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(r.x() + 15, y + 23, r.width() - 15, 22), Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(c.status, Qt.ElideRight, int(r.width() - 15)))
        p.restore()

    @staticmethod
    def _paint_footer_bg(p: QPainter, r: QRectF, rad: int, opacity: float):
        """Nền chân bìa: tối dần về đen."""
        if opacity <= 0.01:
            return
        old = p.opacity(); p.setOpacity(opacity)
        g = QLinearGradient(0, r.y() + r.height() * 0.62, 0, r.bottom())
        g.setColorAt(0, QColor(0, 0, 0, 0)); g.setColorAt(0.45, QColor(0, 0, 0, 125))
        g.setColorAt(0.72, QColor(0, 0, 0, 232)); g.setColorAt(1, QColor(0, 0, 0, 255))
        p.setPen(Qt.NoPen); p.setBrush(g); p.drawRoundedRect(r, rad, rad)
        p.setOpacity(old)

    def _paint_footer_text(self, p: QPainter, r: QRectF, text: str, color: str, opacity: float, ink: str):
        """Chữ ở giữa chân bìa và hai vạch màu hai bên."""
        if opacity <= 0.01:
            return
        old = p.opacity(); p.setOpacity(opacity)
        f = QFont(self.font()); f.setPointSizeF(9.5); f.setWeight(QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.5); p.setFont(f)
        p.setPen(QColor(ink))
        p.drawText(QRectF(r.x(), r.bottom() - 36, r.width(), 22), Qt.AlignCenter, text)
        tw = p.fontMetrics().horizontalAdvance(text) / 2 + 9
        line = min(18.0, r.width() / 2 - tw - 8)                      # thẻ hẹp: vạch ngắn lại
        if line > 3:
            p.setPen(QPen(QColor(color), 1.6))
            for d in (-1, 1):
                x = r.center().x() + d * tw
                p.drawLine(QPointF(x, r.bottom() - 25), QPointF(x + d * line, r.bottom() - 25))
        p.setOpacity(old)
