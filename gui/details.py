"""Phần chi tiết game kiểu Steam: ảnh bìa, giờ chơi, thành tựu; và ô xem trước font tiếng Việt."""
from __future__ import annotations

import hashlib
import re
import threading
import time
import urllib.parse
import urllib.request
from html import escape as html_escape
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QObject, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from vietsub.fonts import font_family_name, missing_glyphs, system_vietnamese_fonts

from vietsub.paths import data_dir
from vietsub.placeholders import strip_vietnamese_diacritics
from vietsub.wishlist import fmt_vnd
from vietsub.steam import ICON_URL, ICON_URL_FALLBACKS, Achievement

from . import theme

VI_SAMPLES = [
    "Bắt đầu trò chơi   ·   Tiếp tục   ·   Cài đặt   ·   Thoát",
    "Hành trang đã đầy. Bạn có muốn bỏ bớt vật phẩm không?",
    "Kỹ năng mới: Lưỡi kiếm ánh trăng — gây thêm 25% sát thương.",
    "Ừ, ta sẽ đợi ngươi ở cổng thành phía Bắc khi trời sập tối.",
]
ALL_MARKS = "ă â đ ê ô ơ ư  à á ả ã ạ  ề ế ể ễ ệ  ờ ớ ở ỡ ợ  ừ ứ ử ữ ự  ỳ ý ỷ ỹ ỵ"


# ---------------------------------------------------------------- định dạng

def fmt_hours(minutes: int) -> str:
    if minutes <= 0:
        return "0 giờ"
    if minutes < 60:
        return f"{minutes} phút"
    h = minutes / 60
    return f"{h:,.1f} giờ".replace(",", " ").replace(".", ",")


def fmt_ago(ts: int) -> str:
    if not ts:
        return "Chưa chơi"
    d = time.time() - ts
    if d < 3600:
        return "Vừa xong"
    if d < 86400:
        return f"{int(d // 3600)} giờ trước"
    if d < 86400 * 2:
        return "Hôm qua"
    if d < 86400 * 30:
        return f"{int(d // 86400)} ngày trước"
    return time.strftime("%d/%m/%Y", time.localtime(ts))


def fmt_size(b: int) -> str:
    if not b:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:,.1f} {unit}".replace(".", ",") if unit != "B" else f"{b} B"
        b /= 1024
    return ""


# ---------------------------------------------------------------- tải ảnh thành tựu (có lưu đệm)

class ImageLoader(QObject):
    loaded = Signal(str, QPixmap)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = data_dir() / "steamcache" / "icons"
        self.cache.mkdir(parents=True, exist_ok=True)
        self._mem: dict[str, QPixmap] = {}
        self._loading: set[str] = set()
        self._raw = _RawRelay()
        self._raw.done.connect(self._on_raw)

    def get(self, url: str) -> QPixmap | None:
        if not url:
            return None
        if url in self._mem:
            return self._mem[url]
        ext = Path(urllib.parse.urlparse(url).path).suffix[:5]   # bỏ phần "?t=..." của đường dẫn
        f = self.cache / (hashlib.sha1(url.encode()).hexdigest()[:20] + ext)
        if f.exists():
            pm = QPixmap(str(f))
            if not pm.isNull():
                self._mem[url] = pm
                return pm
        if url not in self._loading:
            self._loading.add(url)
            threading.Thread(target=self._fetch, args=(url, f), daemon=True).start()
        return None

    @staticmethod
    def _candidates(url: str) -> list[str]:
        """Đường dẫn chính và các máy chủ ảnh dự phòng của Steam."""
        out = [url]
        m = re.search(r"/apps/(\d+)/([^/]+)$", url)
        if m and ("steamstatic.com" in url or "akamaihd.net" in url):
            for tpl in (ICON_URL, *ICON_URL_FALLBACKS):
                u = tpl.format(appid=m.group(1), file=m.group(2))
                if u not in out:
                    out.append(u)
        return out

    def _fetch(self, url: str, f: Path):
        try:
            for u in self._candidates(url):
                try:
                    req = urllib.request.Request(u, headers={"User-Agent": "GameVietsub"})
                    with urllib.request.urlopen(req, timeout=15) as r:
                        data = r.read()
                except Exception:
                    continue
                if data:
                    f.write_bytes(data)
                    self._raw.done.emit(url, str(f))
                    return
            self._raw.done.emit(url, "")          # không tải được: cho phép thử lại lần sau
        except RuntimeError:
            pass

    def _on_raw(self, url: str, path: str):
        self._loading.discard(url)
        if not path:
            return
        pm = QPixmap(path)
        if not pm.isNull():
            self._mem[url] = pm
            self.loaded.emit(url, pm)


class _RawRelay(QObject):
    done = Signal(str, str)


# ---------------------------------------------------------------- ảnh bìa

class HeroBanner(QWidget):
    """Ảnh nền lớn của game (từ Steam), phủ dải tối và tên game hoặc logo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(300)
        self.hero: QPixmap | None = None
        self.logo: QPixmap | None = None
        self.title = ""
        self._fade = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(380); self._anim.setStartValue(0.0); self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_fade", float(v)), self.update()))

    def set_game(self, title: str, hero: Path | None, logo: Path | None):
        self.title = title
        self.hero = QPixmap(str(hero)) if hero else None
        self.logo = QPixmap(str(logo)) if logo else None
        if self.hero is not None and self.hero.isNull():
            self.hero = None
        if self.logo is not None and self.logo.isNull():
            self.logo = None
        self._fit()
        self._anim.stop(); self._anim.start()

    def set_pixmap(self, title: str, pm: QPixmap | None):
        """Dùng ảnh đã tải sẵn (vd. ảnh cửa hàng của game trong wishlist)."""
        self.title = title
        self.hero = pm if pm is not None and not pm.isNull() else None
        self.logo = None
        self._fit()
        self._anim.stop(); self._anim.start()

    def _ratio(self) -> float:
        """Chiều cao / chiều rộng: theo đúng tỉ lệ ảnh để hiện đủ cả hình, không cắt."""
        if self.hero is not None and self.hero.width():
            return self.hero.height() / self.hero.width()
        return 0.42

    def _fit(self):
        h = max(120, int(round(self.width() * self._ratio())))
        if h != self.height():
            self.setFixedHeight(h)

    def resizeEvent(self, e):
        self._fit()
        super().resizeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        clip = QPainterPath(); clip.addRoundedRect(r, 12, 12); p.setClipPath(clip)
        p.fillRect(r, QColor(theme.SURFACE))
        if self.hero:
            p.setOpacity(self._fade)
            pm = self.hero.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - pm.width()) // 2, (self.height() - pm.height()) // 2, pm)
            p.setOpacity(1.0)
        else:
            g = QLinearGradient(0, 0, self.width(), self.height())
            g.setColorAt(0, QColor("#0f3557")); g.setColorAt(1, QColor("#1a1d26"))
            p.fillRect(r, g)
        shade = QLinearGradient(0, self.height() * 0.5, 0, self.height())
        shade.setColorAt(0, QColor(15, 17, 21, 0)); shade.setColorAt(1, QColor(15, 17, 21, 190))
        p.fillRect(r, shade)
        if self.logo:
            lg = self.logo.scaled(int(self.width() * 0.45), int(self.height() * 0.42), Qt.KeepAspectRatio,
                                  Qt.SmoothTransformation)
            p.setOpacity(self._fade)
            p.drawPixmap(18, self.height() - lg.height() - 14, lg)
        else:
            f = QFont(self.font()); f.setPointSize(20); f.setBold(True); p.setFont(f)
            p.setPen(QColor(0, 0, 0, 160))
            p.drawText(QRectF(22, 0, self.width() - 40, self.height() - 16), Qt.AlignLeft | Qt.AlignBottom,
                       self.title)
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(20, 0, self.width() - 40, self.height() - 18), Qt.AlignLeft | Qt.AlignBottom,
                       self.title)


# ---------------------------------------------------------------- ô số liệu

class StatTile(QFrame):
    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.setStyleSheet(f"QFrame#tile {{ background: {theme.SURFACE_2}; border-radius: 10px; }}")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 9, 12, 9); lay.setSpacing(2)
        self.value = QLabel("—")
        self.value.setStyleSheet("font-size: 12pt; font-weight: 700;")
        cap = QLabel(label); cap.setObjectName("muted")
        cap.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.5pt;")
        lay.addWidget(self.value); lay.addWidget(cap)

    def set(self, text: str, color: str | None = None):
        self.value.setText(text)
        self.value.setStyleSheet(f"font-size: 12pt; font-weight: 700; color: {color or theme.TEXT};")


class PriceTile(QFrame):
    """Ô giá trong phần so sánh: giá in đậm, % giảm bên cạnh, nhãn ở dưới."""

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.setStyleSheet(f"QFrame#tile {{ background: {theme.SURFACE_2}; border-radius: 10px; }}")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 10, 12, 10); lay.setSpacing(3)
        row = QHBoxLayout(); row.setSpacing(8)
        self.value = QLabel("—"); self.pct = QLabel("")
        row.addWidget(self.value); row.addWidget(self.pct); row.addStretch(1)
        cap = QLabel(label); cap.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt; font-weight: 700;")
        lay.addLayout(row); lay.addWidget(cap)

    def set(self, text: str, pct: str = "", color: str | None = None):
        self.value.setText(text)
        self.value.setStyleSheet(f"font-size: 13pt; font-weight: 800; color: {color or theme.TEXT};")
        self.pct.setText(pct); self.pct.setVisible(bool(pct))
        self.pct.setStyleSheet(f"background: {color or theme.GREEN}; color: #0b0f14; font-size: 9pt;"
                               " font-weight: 800; border-radius: 5px; padding: 1px 6px;")


def stat_grid(tiles: list, cols: int) -> QGridLayout:
    g = QGridLayout(); g.setSpacing(8)
    for i, t in enumerate(tiles):
        g.addWidget(t, i // cols, i % cols)
    return g


# ---------------------------------------------------------------- thành tựu

class AchievementRow(QWidget):
    def __init__(self, a: Achievement, loader: ImageLoader, parent=None):
        super().__init__(parent)
        self.a, self.loader = a, loader
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 3, 0, 3); lay.setSpacing(10)
        self.icon = QLabel(); self.icon.setFixedSize(40, 40)
        self.icon.setStyleSheet(f"background: {theme.SURFACE_2}; border-radius: 6px;")
        texts = QVBoxLayout(); texts.setSpacing(0)
        hidden_locked = a.hidden and not a.unlocked
        name = QLabel("Thành tựu ẩn" if hidden_locked else a.name)
        name.setStyleSheet(f"font-weight: 600; color: {theme.TEXT if a.unlocked else theme.MUTED};")
        desc = QLabel("Chi tiết sẽ hiện khi bạn đạt được." if hidden_locked else a.desc)
        desc.setWordWrap(True); desc.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt;")
        texts.addWidget(name); texts.addWidget(desc)
        lay.addWidget(self.icon); lay.addLayout(texts, 1)
        if a.unlocked and a.time:
            when = QLabel(time.strftime("%d/%m/%Y", time.localtime(a.time)))
            when.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.5pt;")
            lay.addWidget(when, 0, Qt.AlignTop)
        self._url = a.icon if a.unlocked else (a.icon_gray or a.icon)
        pm = loader.get(self._url)
        if pm:
            self._set(pm)
        else:
            loader.loaded.connect(self._maybe)

    def _maybe(self, url, pm):
        if url == self._url:
            self._set(pm)

    def _set(self, pm: QPixmap):
        self.icon.setPixmap(pm.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))


class AchievementsDialog(QDialog):
    def __init__(self, title: str, items: list[Achievement], loader: ImageLoader, parent=None):
        super().__init__(parent)
        done = sum(a.unlocked for a in items)
        self.setWindowTitle(f"Thành tựu - {title}")
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        head = QLabel(f"Đã đạt {done}/{len(items)} thành tựu")
        head.setStyleSheet("font-size: 13pt; font-weight: 700;")
        bar = QProgressBar(); bar.setRange(0, max(1, len(items))); bar.setValue(done); bar.setFixedHeight(8)
        bar.setTextVisible(False)
        lay.addWidget(head); lay.addWidget(bar)
        area = QScrollArea(); area.setWidgetResizable(True); area.setFrameShape(QFrame.NoFrame)
        inner = QWidget(); il = QVBoxLayout(inner); il.setSpacing(2)
        for a in items:
            il.addWidget(AchievementRow(a, loader))
        il.addStretch(1)
        area.setWidget(inner)
        lay.addWidget(area, 1)


# ---------------------------------------------------------------- xem trước font

class FontPreview(QWidget):
    """Vẽ chữ tiếng Việt bằng đúng font sẽ dùng trong game, KHÔNG mượn font khác:
    ký tự font thiếu sẽ hiện ô trống/ô vuông giống như trong game."""
    _families: dict[str, str] = {}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(196)
        self.family = ""
        self.font_label = ""
        self.missing: list[str] | None = None
        self.strip = False
        self.original = ""

    @classmethod
    def family_for(cls, data: bytes) -> str:
        key = hashlib.sha1(data).hexdigest()
        if key not in cls._families:
            fid = QFontDatabase.addApplicationFontFromData(data)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            cls._families[key] = fams[0] if fams else ""
        return cls._families[key]

    def set_font(self, data: bytes | None, label: str, missing: list[str] | None, original: str = ""):
        self.family = self.family_for(data) if data else ""
        self.font_label, self.missing, self.original = label, missing, original
        self.update()

    def set_strip(self, on: bool):
        self.strip = on
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(self.rect())
        path = QPainterPath(); path.addRoundedRect(r, 10, 10); p.setClipPath(path)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor("#141821")); g.setColorAt(1, QColor("#0b0d11"))
        p.fillRect(r, g)
        f = QFont(self.family) if self.family else QFont(self.font())
        f.setStyleStrategy(QFont.NoFontMerging)
        f.setPointSizeF(13)
        y = 16
        lines = ([("Gốc: " + self.original[:90], theme.MUTED)] if self.original else [])
        for s in VI_SAMPLES:
            lines.append((strip_vietnamese_diacritics(s) if self.strip else s, "#f4f1ea"))
        lines.append((strip_vietnamese_diacritics(ALL_MARKS) if self.strip else ALL_MARKS, theme.GOLD))
        for text, color in lines:
            p.setFont(f)
            fm = p.fontMetrics()
            p.setPen(QColor(0, 0, 0, 170))
            p.drawText(QRectF(19, y + 1.5, self.width() - 34, fm.height() + 4), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(text, Qt.ElideRight, self.width() - 36))
            p.setPen(QColor(color))
            p.drawText(QRectF(18, y, self.width() - 34, fm.height() + 4), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(text, Qt.ElideRight, self.width() - 36))
            y += fm.height() + 7
        self.setMinimumHeight(int(y + 10))

# ---------------------------------------------------------------- chọn font + xem trước

class FontPicker(QWidget):
    """Danh sách font (font của game / font Windows có tiếng Việt / file khác), ô "Bỏ dấu" và bản xem trước."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        row = QHBoxLayout(); row.setSpacing(8)
        self.combo = QComboBox(); self.combo.setMinimumWidth(280)
        self.strip = QCheckBox("Bỏ dấu (khi font game không hiện được chữ có dấu)")
        row.addWidget(QLabel("Font:")); row.addWidget(self.combo, 1); row.addWidget(self.strip)
        self.status = QLabel(""); self.status.setWordWrap(True)
        self.preview = FontPreview()
        lay.addLayout(row); lay.addWidget(self.status); lay.addWidget(self.preview)
        self.game_fonts: list = []
        self._extra: list[Path] = []
        self.original = ""
        self.combo.currentIndexChanged.connect(self._update)
        self.strip.toggled.connect(lambda on: (self.preview.set_strip(on), self.changed.emit()))

    def set_fonts(self, game_fonts: list, original: str = "", strip: bool = False):
        self.game_fonts, self.original = list(game_fonts), original
        self.combo.blockSignals(True)
        self.combo.clear()
        for i, gf in enumerate(self.game_fonts):
            self.combo.addItem(f"Giữ font của game: {gf.label}", ("game", i))
        if not self.game_fonts:
            self.combo.addItem("Font của game (không đọc được: nằm trong gói dữ liệu)", ("none", None))
        else:
            self.combo.insertSeparator(self.combo.count())
            for p in system_vietnamese_fonts():
                try:
                    name = font_family_name(p.read_bytes()) or p.stem
                except OSError:
                    continue
                self.combo.addItem(f"Đổi sang: {name}", ("sys", str(p)))
            for p in self._extra:
                self.combo.addItem(f"Đổi sang: {p.name}", ("sys", str(p)))
            self.combo.addItem("Chọn file font khác (.ttf/.otf)...", ("file", None))
        self.combo.setEnabled(bool(self.game_fonts))
        self.combo.blockSignals(False)
        self.strip.blockSignals(True); self.strip.setChecked(strip); self.strip.blockSignals(False)
        self.preview.set_strip(strip)
        self._update()

    def chosen_font(self) -> Path | None:
        """File font sẽ thay vào game; None nếu giữ font của game."""
        kind, val = self.combo.currentData() or ("none", None)
        return Path(val) if kind == "sys" else None

    def _update(self):
        kind, val = self.combo.currentData() or ("none", None)
        if kind == "file":
            path, _ = QFileDialog.getOpenFileName(self, "Chọn font có tiếng Việt", "", "Font (*.ttf *.otf *.ttc)")
            if path:
                self._extra.append(Path(path))
                self.combo.blockSignals(True)
                self.combo.insertItem(self.combo.count() - 1, f"Đổi sang: {Path(path).name}", ("sys", path))
                self.combo.setCurrentIndex(self.combo.count() - 2)
                self.combo.blockSignals(False)
                kind, val = "sys", path
            else:
                self.combo.blockSignals(True); self.combo.setCurrentIndex(0); self.combo.blockSignals(False)
                kind, val = self.combo.currentData() or ("none", None)
        if kind == "game":
            gf = self.game_fonts[val]
            data, label, miss = gf.data, gf.label, gf.missing
        elif kind == "sys":
            try:
                data = Path(val).read_bytes()
            except OSError:
                data = b""
            label, miss = Path(val).name, missing_glyphs(data) if data else None
        else:
            data, label, miss = None, "", None
        self.preview.set_font(data, label, miss, self.original)
        if kind == "none" or miss is None:          # không có gì đáng báo: không ghi chú
            self._say(theme.MUTED, "")
        elif miss:
            self._say(theme.RED, f"⚠ {label} thiếu {len(miss)} ký tự tiếng Việt (vd. {''.join(miss[:10])}): "
                                    "chữ có dấu sẽ bị lỗi như ô xem trước bên dưới. Hãy đổi font hoặc bật \"Bỏ dấu\".")
        else:
            self._say(theme.GREEN, f"✓ {label} có đủ chữ tiếng Việt. Bên dưới là chữ sẽ hiện trong game.")
        self.changed.emit()

    def _say(self, color: str, text: str):
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setStyleSheet(f"color: {color};")


# ---------------------------------------------------------------- tin cập nhật

def _mini_pill(text: str, color: str) -> QLabel:
    c = QColor(color)
    lb = QLabel(text)
    lb.setStyleSheet(f"QLabel {{ background: rgba({c.red()},{c.green()},{c.blue()},0.18); color: {c.lighter(120).name()};"
                     " border-radius: 8px; padding: 1px 8px; font-size: 8pt; font-weight: 700; }")
    return lb


class VietsubRow(QFrame):
    """Một bản Việt hóa có sẵn: tên nhóm / mod, miễn phí hay VIP, ngày cập nhật, còn theo kịp game không, nút mở trang."""
    open_url = Signal(str)

    def __init__(self, name: str, tag: tuple[str, str] | None, meta: str, state: tuple[str, str] | None, note: str,
                 url: str, parent=None):
        super().__init__(parent)
        self.url = url
        self.setObjectName("vsRow")
        self.setStyleSheet(f"QFrame#vsRow {{ background: rgba(255,255,255,0.04); border-radius: 8px; }}"
                           f"QFrame#vsRow:hover {{ background: {theme.ROW_HOVER}; }}")
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 9, 10, 9); lay.setSpacing(10)
        col = QVBoxLayout(); col.setSpacing(3)
        top = QHBoxLayout(); top.setSpacing(8)
        t = QLabel(name); t.setTextFormat(Qt.PlainText); t.setWordWrap(True); t.setStyleSheet("font-weight: 700;")
        top.addWidget(t, 1 if len(name) > 24 else 0)
        if tag:
            top.addWidget(_mini_pill(*tag), 0, Qt.AlignVCenter)
        if len(name) <= 24:
            top.addStretch(1)
        col.addLayout(top)
        if meta or state:
            line = QLabel("  ·  ".join(([f"<span style='color:{state[1]}'>{state[0]}</span>"] if state else [])
                                       + ([html_escape(meta)] if meta else [])))
            line.setTextFormat(Qt.RichText); line.setWordWrap(True)
            line.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt;")
            col.addWidget(line)
        if note:                                         # lý do chi tiết chỉ hiện khi rê chuột, để danh sách gọn
            self.setToolTip(f"<p style='white-space: pre-wrap'>{html_escape(note)}</p>")
        lay.addLayout(col, 1)
        self.btn = QPushButton("Mở trang ↗"); self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setToolTip(url)
        self.btn.clicked.connect(lambda: self.open_url.emit(self.url))
        lay.addWidget(self.btn, 0, Qt.AlignVCenter)


class NewsRow(QFrame):
    """Một tin cập nhật: tiêu đề (bấm để mở trên Steam), nhãn Bản vá / Mới, thời gian, tóm tắt."""
    clicked = Signal(object)

    def __init__(self, item, is_new: bool = False, show_game: bool = False, parent=None):
        super().__init__(parent)
        self.item = item
        self.setObjectName("newsRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"QFrame#newsRow {{ background: transparent; border-radius: 8px; }}"
                           f"QFrame#newsRow:hover {{ background: {theme.ROW_HOVER}; }}")
        lay = QVBoxLayout(self); lay.setContentsMargins(10, 8, 10, 8); lay.setSpacing(3)
        top = QHBoxLayout(); top.setSpacing(6)
        if show_game:
            g = QLabel(item.game); g.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 700; font-size: 9pt;")
            top.addWidget(g)
        if is_new:
            top.addWidget(_mini_pill("MỚI", theme.ACCENT))
        if "sale" in item.tags:
            top.addWidget(_mini_pill("Giảm giá", theme.GOLD))
        elif item.is_patch:
            top.addWidget(_mini_pill("Bản vá", theme.GREEN))
        top.addStretch(1)
        when = QLabel(fmt_ago(item.date) if item.date else ""); when.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.5pt;")
        top.addWidget(when)
        title = QLabel(item.title); title.setWordWrap(True)
        title.setStyleSheet(f"font-weight: {700 if is_new else 600}; color: {'#ffffff' if is_new else theme.TEXT};")
        lay.addLayout(top); lay.addWidget(title)
        if item.summary:
            s = QLabel(item.summary[:170] + ("…" if len(item.summary) > 170 else ""))
            s.setWordWrap(True); s.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt;")
            lay.addWidget(s)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.item)
        super().mouseReleaseEvent(e)


class NotificationPanel(QFrame):
    """Bảng thông báo xổ xuống từ nút chuông: tin mới của các game trong thư viện."""
    open_item = Signal(object)        # bấm một tin
    mark_all = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("notifPanel")
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setStyleSheet(f"QFrame#notifPanel {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
                           " border-radius: 12px; }")
        self.setFixedWidth(460)
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 12, 12, 12); lay.setSpacing(8)
        head = QHBoxLayout()
        t = QLabel("Thông báo"); t.setStyleSheet("font-size: 12pt; font-weight: 700;")
        from PySide6.QtWidgets import QPushButton
        self.btn_all = QPushButton("Đánh dấu đã đọc"); self.btn_all.setObjectName("ghost")
        self.btn_all.setCursor(Qt.PointingHandCursor); self.btn_all.clicked.connect(self.mark_all.emit)
        head.addWidget(t); head.addStretch(1); head.addWidget(self.btn_all)
        self.sub = QLabel(""); self.sub.setStyleSheet(f"color: {theme.MUTED}; font-size: 9pt;")
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget(); self.list = QVBoxLayout(self.body)
        self.list.setContentsMargins(0, 0, 4, 0); self.list.setSpacing(2)
        self.scroll.setWidget(self.body)
        lay.addLayout(head); lay.addWidget(self.sub); lay.addWidget(self.scroll, 1)
        self.setFixedHeight(560)

    def set_items(self, items: list, is_new, loading: bool = False):
        while self.list.count():
            it = self.list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        n_new = sum(1 for i in items if is_new(i))
        self.btn_all.setEnabled(bool(n_new))
        if loading and not items:
            self.sub.setText("Đang tải tin cập nhật và giá của các game...")
        elif not items:
            self.sub.setText("Chưa có tin cập nhật hay đợt giảm giá nào.")
        else:
            self.sub.setText(f"{n_new} tin mới · {len(items)} tin (giảm giá trong wishlist và tin cập nhật 30 ngày qua)")
        for i in items:
            row = NewsRow(i, is_new(i), show_game=True)
            row.clicked.connect(self._pick)
            self.list.addWidget(row)
        self.list.addStretch(1)

    def _pick(self, item):
        self.hide()
        self.open_item.emit(item)


# ---------------------------------------------------------------- chi tiết game trong wishlist

class WishDetail(QWidget):
    """Ảnh, giá hiện tại, % giảm, hạn giảm, so với giá thấp nhất app từng ghi nhận; nút mở Steam / SteamDB."""

    def __init__(self, loader: ImageLoader, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QPushButton
        self.loader = loader
        self.item = None
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 6, 0); lay.setSpacing(12)
        self.banner = HeroBanner()
        lay.addWidget(self.banner)
        card = QFrame(); card.setObjectName("card")
        cl = QVBoxLayout(card); cl.setContentsMargins(16, 12, 16, 14); cl.setSpacing(8)
        self.title = QLabel(""); self.title.setObjectName("gameTitle"); self.title.setWordWrap(True)
        prow = QHBoxLayout(); prow.setSpacing(12)
        self.pct = QLabel(""); self.pct.setAlignment(Qt.AlignCenter)
        self.pct.setStyleSheet(f"background: {theme.GREEN}; color: #08130a; font-size: 16pt; font-weight: 800;"
                               " border-radius: 8px; padding: 4px 12px;")
        pcol = QVBoxLayout(); pcol.setSpacing(0)
        self.orig = QLabel(""); self.orig.setStyleSheet(f"color: {theme.MUTED}; text-decoration: line-through;")
        self.final = QLabel(""); self.final.setStyleSheet("font-size: 20pt; font-weight: 800;")
        pcol.addWidget(self.orig); pcol.addWidget(self.final)
        prow.addWidget(self.pct); prow.addLayout(pcol); prow.addStretch(1)
        self.ends = QLabel(""); self.ends.setStyleSheet(f"color: {theme.GOLD}; font-weight: 600;")
        cl.addWidget(self.title); cl.addLayout(prow); cl.addWidget(self.ends)
        lay.addWidget(card)

        cmp_card = QFrame(); cmp_card.setObjectName("card")
        ml = QVBoxLayout(cmp_card); ml.setContentsMargins(16, 12, 16, 14); ml.setSpacing(10)
        s1 = QLabel("SO SÁNH GIÁ"); s1.setObjectName("sectionTitle")
        s1.setStyleSheet(f"color: {theme.TEXT}; font-size: 10.5pt; font-weight: 800; letter-spacing: 1px;")
        self.tiles = (PriceTile("Giá gốc"), PriceTile("Giá giảm hiện tại"), PriceTile("Giá giảm thấp nhất"))
        self.tiles[2].setToolTip("Mức giá thấp nhất app ghi nhận được mỗi lần kiểm tra wishlist.")
        self.verdict = QLabel(""); self.verdict.setWordWrap(True)
        brow = QHBoxLayout(); brow.setSpacing(8)
        self.btn_store = QPushButton("Mở trên Steam ↗"); self.btn_store.setObjectName("primary")
        self.btn_db = QPushButton("Lịch sử giá trên SteamDB ↗")
        for b in (self.btn_store, self.btn_db):
            b.setCursor(Qt.PointingHandCursor); brow.addWidget(b)
        brow.addStretch(1)
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        self.btn_store.clicked.connect(lambda: self.item and QDesktopServices.openUrl(QUrl(self.item.store_url)))
        self.btn_db.clicked.connect(lambda: self.item and QDesktopServices.openUrl(QUrl(self.item.steamdb_url)))
        ml.addWidget(s1); ml.addLayout(stat_grid(list(self.tiles), 3)); ml.addWidget(self.verdict)
        ml.addLayout(brow)
        lay.addWidget(cmp_card)
        lay.addStretch(1)
        self._url = ""
        loader.loaded.connect(self._img)

    def set_item(self, w, since: int = 0):
        self.item = w
        self.title.setText(w.name or f"App {w.appid}")
        self._url = w.hero or w.header
        pm = self.loader.get(self._url) if self._url else None
        self.banner.set_pixmap(w.name, pm)
        self.pct.setVisible(w.on_sale)
        self.pct.setText(f"-{w.discount}%")
        self.orig.setVisible(w.on_sale); self.orig.setText(w.original_fmt)
        if w.coming_soon and not w.final:
            self.final.setText("Sắp phát hành")
        else:
            self.final.setText("Miễn phí" if w.is_free else (w.final_fmt or "—"))
        if w.on_sale and w.discount_end:
            left = w.discount_end - time.time()
            self.ends.setText(f"⏰ Giảm giá đến {time.strftime('%H:%M %d/%m/%Y', time.localtime(w.discount_end))}"
                              + (f"  (còn {int(left // 86400)} ngày)" if left > 86400 else "  (sắp hết)"))
            self.ends.show()
        else:
            self.ends.hide()
        base_fmt = w.original_fmt if w.on_sale else w.final_fmt
        self.tiles[0].set(base_fmt or "—")
        self.tiles[1].set(w.final_fmt if w.on_sale else "Không giảm", f"-{w.discount}%" if w.on_sale else "",
                          theme.GREEN if w.on_sale else theme.MUTED)
        self.tiles[2].set(w.low_fmt if w.low_pct else "Chưa có", f"-{w.low_pct}%" if w.low_pct else "",
                          theme.GOLD if w.low_pct else theme.MUTED)
        bold = "font-size: 11.5pt; font-weight: 800;"
        if w.on_sale:
            save = fmt_vnd(w.original - w.final)
            txt, col = f"Giảm {w.discount}% so với giá gốc · rẻ hơn {save}", theme.GREEN
            if w.low and w.final > w.low:
                txt += f" · cao hơn mức thấp nhất {fmt_vnd(w.final - w.low)}"
        elif w.final:
            txt, col = "Đang bán giá gốc", theme.MUTED
        else:
            txt, col = "Chưa có giá bán", theme.MUTED
        self.verdict.setText(txt)
        self.verdict.setStyleSheet(f"{bold} color: {col};")

    def _img(self, url, pm):
        if url == self._url and self.item:
            self.banner.set_pixmap(self.item.name, pm)
