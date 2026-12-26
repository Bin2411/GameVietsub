"""Giao diện launcher (PySide6/Qt)."""
from __future__ import annotations

import sys
import threading
import time
import traceback
from datetime import datetime
from html import escape as html_escape
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QSizePolicy, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from gui import shortcut, theme
from gui.chrome import (FloatingBar, FramelessMixin, IconButton, NavBar, ProfilePill, SectionTitle, StarBackground,
                        TitleBar, ToolCard, line_icon)
from gui.grid import Card, GameGrid
from gui.details import (AchievementRow, AchievementsDialog, FontPicker, HeroBanner, ImageLoader, NewsRow,
                         NotificationPanel, StatTile, VietsubRow, WishDetail,
                         fmt_ago, fmt_hours, fmt_size, stat_grid)
from vietsub.backup import BackupManager
from vietsub import news as steam_news
from vietsub.pool import pmap
from vietsub import wishlist as steam_wishlist
from vietsub.steam import achievements, current_user, library_images
from gui.widgets import (BadgeDelegate, GameTable, RowDelegate, SmoothProgress, StepBar, TaskProgress,
                         Toast, app_icon,
                         fade_in, paint_logo, pill)
from vietsub import __version__, community, freshness, runtime, safety, sources
from gui.plan_dialog import PlanDialog, SourcesDialog
from vietsub.config import PRESETS, Settings, load_settings, save_settings
from vietsub.paths import data_dir
from vietsub.pipeline import Pipeline, glossary_path
from vietsub import updater
from vietsub.steam import Game, app_activity, fetch_store_info, find_steam_root, owned_appids, sync_library, watch_paths
from vietsub import owned as owned_games

MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
PRESET_NAMES = {"chat_luong": "Chất lượng (Haiku + Opus 5.5)", "can_bang": "Cân bằng (Haiku + Sonnet 5.5)",
                "tiet_kiem": "Tiết kiệm tối đa (chỉ Haiku 5.5)"}

# Cột "Tiếng Việt" trong bảng chọn game: chữ ngắn, màu, và mục lọc tương ứng
VN_CATEGORY = {k: (text, theme.VN_COLORS[k]) for k, text in (
    ("steam", "Steam có sẵn"), ("free", "Có bản miễn phí"), ("mod", "Có bản mod"), ("paid", "Chỉ bản trả phí"),
    ("none", "Chưa có"), ("unknown", "Không rõ"), ("pending", "Đang tra..."))}
# Dòng trạng thái dưới ảnh bìa: đủ nghĩa khi đứng một mình
CARD_TEXT = {"steam": "Steam có sẵn tiếng Việt", "none": "Chưa có Việt hóa", "free": "Có bản Việt hóa miễn phí",
             "mod": "Có bản Việt hóa dạng mod"}
# Chân bìa: (chữ, màu hai vạch). Chưa có Việt hóa thì chữ xám và đổi thành DỊCH NGAY khi rê chuột
CARD_FOOTER = {"steam": ("TIẾNG VIỆT", theme.GREEN), "free": ("CÓ BẢN VIỆT HÓA", theme.BLUE),
               "mod": ("CÓ BẢN VIỆT HÓA", theme.BLUE), "none": ("CHƯA VIỆT HÓA", theme.GRAY),
               "paid": ("CÓ BẢN TRẢ PHÍ", theme.ORANGE)}
# (nhãn, điều kiện theo số phút đã chơi)
TIME_FILTERS = [("Tất cả", None), ("Chưa chơi", lambda g: g.playtime_min == 0),
                ("Dưới 1 giờ", lambda g: 0 < g.playtime_min < 60),
                ("1 - 10 giờ", lambda g: 60 <= g.playtime_min < 600),
                ("10 - 50 giờ", lambda g: 600 <= g.playtime_min < 3000),
                ("Trên 50 giờ", lambda g: g.playtime_min >= 3000),
                ("Chơi trong 2 tuần qua", lambda g: g.playtime_2wks_min > 0)]
# Ô tích trong "Lọc": cùng nhóm là HOẶC, khác nhóm là VÀ, nhóm không tích ô nào = không lọc theo nhóm đó
INSTALL_FILTERS = [("installed", "Đã cài"), ("owned", "Chưa cài (đã mua)"), ("updating", "Đang tải / cập nhật")]
VN_CHECKS = [("steam", "Steam có sẵn tiếng Việt"), ("free", "Có bản Việt hóa miễn phí"),
             ("mod", "Có bản Việt hóa dạng mod"), ("paid", "Chỉ có bản trả phí"), ("none", "Chưa có Việt hóa"),
             ("app", "Dịch AI bằng app")]
TIME_CHECKS = [(str(i), t) for i, (t, c) in enumerate(TIME_FILTERS) if c]
FILTER_GROUPS = [("inst", "TRẠNG THÁI CÀI", INSTALL_FILTERS), ("vn", "TIẾNG VIỆT", VN_CHECKS),
                 ("time", "THỜI GIAN CHƠI", TIME_CHECKS)]


def install_state(g) -> str:
    if g.source == "owned":
        return "owned"
    return "installed" if g.installed or g.source == "manual" else "updating"


class FilterPopup(QFrame):
    """Bảng "Lọc" dạng ô tích, xổ xuống dưới nút Lọc; tích/bỏ tích là lọc ngay."""
    changed = Signal()
    reset = Signal()

    def __init__(self, parent, sort_combo: QComboBox):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("filterPopup")
        lay = QVBoxLayout(self); lay.setContentsMargins(16, 14, 16, 12); lay.setSpacing(12)
        cols = QHBoxLayout(); cols.setSpacing(28)
        self.boxes: dict[tuple[str, str], tuple[QCheckBox, str]] = {}
        for gid, title, items in FILTER_GROUPS:
            col = QVBoxLayout(); col.setSpacing(7)
            lb = QLabel(title); lb.setObjectName("sectionTitle"); col.addWidget(lb)
            for key, text in items:
                cb = QCheckBox(text); cb.setCursor(Qt.PointingHandCursor)
                cb.toggled.connect(lambda _c: self.changed.emit())
                col.addWidget(cb)
                self.boxes[(gid, key)] = (cb, text)
            col.addStretch(1)
            cols.addLayout(col)
        lay.addLayout(cols)
        bottom = QHBoxLayout(); bottom.setSpacing(8)
        sl = QLabel("SẮP XẾP"); sl.setObjectName("sectionTitle")
        sort_combo.setParent(self); sort_combo.show()
        bottom.addWidget(sl); bottom.addWidget(sort_combo); bottom.addStretch(1)
        b_reset = QPushButton("↺  Bỏ lọc"); b_reset.clicked.connect(self.reset.emit)
        b_done = QPushButton("Xong"); b_done.setObjectName("primary"); b_done.clicked.connect(self.hide)
        bottom.addWidget(b_reset); bottom.addWidget(b_done)
        lay.addLayout(bottom)

    def selected(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {gid: set() for gid, _, _ in FILTER_GROUPS}
        for (gid, key), (cb, _) in self.boxes.items():
            if cb.isChecked():
                out[gid].add(key)
        return out

    def set_selected(self, sel: dict) -> None:
        for (gid, key), (cb, _) in self.boxes.items():
            cb.blockSignals(True); cb.setChecked(key in set(sel.get(gid, ()))); cb.blockSignals(False)

    def set_counts(self, counts: dict[tuple[str, str], int]) -> None:
        for k, (cb, text) in self.boxes.items():
            cb.setText(f"{text}   ({counts.get(k, 0)})")


_VN_ORDER = {"steam": 0, "free": 1, "mod": 2, "paid": 3, "none": 4, "unknown": 5, "pending": 6}
# (nhãn, khóa sắp xếp, đảo ngược)
SORTS = [("Tên A → Z", "name", False), ("Tên Z → A", "name", True),
         ("Chơi nhiều nhất", "play", True), ("Chơi ít nhất", "play", False),
         ("Chơi gần đây nhất", "last", True), ("Dung lượng lớn nhất", "size", True),
         ("Tình trạng tiếng Việt", "vn", False)]
SORTS = [(t, (k, rev)) for t, k, rev in SORTS]


WINDOW_W, WINDOW_H = 1280, 760          # cỡ cửa sổ khi mở app (nhỏ gọn, 5 bìa mỗi hàng)


class Worker(QObject):
    log = Signal(str)
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except Exception as e:  # hiển thị lỗi thay vì làm sập app
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")


class _Relay(QObject):
    """Sống ở luồng giao diện: nhận tín hiệu từ Worker (luồng nền) và gọi hàm xử lý trên luồng giao diện.
    Nối thẳng tín hiệu vào một hàm Python thường thì hàm đó chạy ngay trên luồng nền -> treo/sập app."""
    def __init__(self, parent, on_progress, on_ok, on_fail, on_log):
        super().__init__(parent)
        self._p, self._ok, self._fail, self._log = on_progress, on_ok, on_fail, on_log

    @Slot(int, int)
    def progress(self, d, t):
        self._p(d, t)

    @Slot(object)
    def ok(self, r):
        self._ok(r)

    @Slot(str)
    def fail(self, e):
        self._fail(e)

    @Slot(str)
    def log(self, m):
        self._log(m)


class SettingsDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cài đặt")
        self.s = s
        f = QFormLayout(self)
        self.key = QLineEdit(s.api_key)
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-... (để trống nếu đã đặt ANTHROPIC_API_KEY)")
        f.addRow("Claude API key", self.key)
        self.engine = QComboBox()
        self.engine.addItem("Claude API (chất lượng cao, trả phí)", "claude")
        self.engine.addItem("AI chạy trên máy qua Ollama (miễn phí, chậm hơn)", "ollama")
        self.engine.setCurrentIndex(1 if s.engine == "ollama" else 0)
        f.addRow("Bộ dịch", self.engine)
        self.o_model = QComboBox(); self.o_model.setEditable(True)
        from vietsub.local_llm import list_models
        have = list_models(s.ollama_url, timeout=1.0) or []
        self.o_model.addItems(list(dict.fromkeys(have + ["gemma3:12b", "qwen3:8b", "aya-expanse:8b", "gemma3:4b"])))
        self.o_model.setCurrentText(s.ollama_model)
        self.o_model.setToolTip("Model đã tải trong Ollama (lệnh: ollama pull <tên>). Máy 8 GB VRAM: gemma3:12b (đúng nhất) hoặc qwen3:8b (nhanh hơn).")
        f.addRow("Model AI trên máy", self.o_model)
        self.o_url = QLineEdit(s.ollama_url)
        f.addRow("Địa chỉ Ollama", self.o_url)
        self.protect = QCheckBox("Bảo vệ máy khi dịch bằng AI trên máy: nghỉ giữa các lô, canh nhiệt độ GPU")
        self.protect.setChecked(s.protect_enabled)
        f.addRow(self.protect)
        self.p_pause = QSpinBox(); self.p_pause.setRange(0, 120); self.p_pause.setSuffix(" giây")
        self.p_pause.setValue(s.protect_pause_s)
        f.addRow("   Nghỉ giữa các lô", self.p_pause)
        self.p_hot = QSpinBox(); self.p_hot.setRange(60, 95); self.p_hot.setSuffix(" °C")
        self.p_hot.setValue(s.protect_max_temp)
        self.p_cool = QSpinBox(); self.p_cool.setRange(40, 90); self.p_cool.setSuffix(" °C")
        self.p_cool.setValue(s.protect_resume_temp)
        f.addRow("   GPU nóng tới thì tạm dừng", self.p_hot)
        f.addRow("   ...và dịch tiếp khi nguội còn", self.p_cool)
        self.p_session = QSpinBox(); self.p_session.setRange(0, 1440); self.p_session.setSuffix(" phút")
        self.p_session.setSpecialValueText("Không giới hạn"); self.p_session.setValue(s.protect_session_min)
        f.addRow("   Dịch tối đa mỗi buổi", self.p_session)
        self.preset = QComboBox()
        for k, v in PRESET_NAMES.items():
            self.preset.addItem(v, k)
        self.preset.setCurrentIndex(max(0, list(PRESET_NAMES).index(s.preset) if s.preset in PRESET_NAMES else 0))
        self.preset.currentIndexChanged.connect(self._preset)
        f.addRow("Gói cấu hình", self.preset)
        self.m_short = QComboBox(); self.m_short.setEditable(True); self.m_short.addItems(MODELS)
        self.m_short.setCurrentText(s.model_short)
        self.m_long = QComboBox(); self.m_long.setEditable(True); self.m_long.addItems(MODELS)
        self.m_long.setCurrentText(s.model_long)
        f.addRow("Model cho chuỗi ngắn (menu, nút)", self.m_short)
        f.addRow("Model cho lời thoại, mô tả", self.m_long)
        self.budget = QDoubleSpinBox(); self.budget.setRange(0.01, 1000); self.budget.setDecimals(2)
        self.budget.setPrefix("$ "); self.budget.setValue(s.budget_usd)
        f.addRow("Trần chi phí mỗi lần chạy", self.budget)
        self.batch = QCheckBox("Dùng Batch API: rẻ hơn 50% nhưng có thể chờ tới 24 giờ")
        self.batch.setChecked(s.batch_api)
        f.addRow(self.batch)
        self.fallback = QCheckBox("Tự chuyển sang model dự phòng nếu model chính từ chối dịch")
        self.fallback.setChecked(s.use_fallbacks)
        f.addRow(self.fallback)
        self.strip = QCheckBox("Bỏ dấu tiếng Việt (khi font game không hiện được chữ có dấu)")
        self.strip.setChecked(s.strip_diacritics)
        f.addRow(self.strip)
        self.genre = QCheckBox("Lấy thể loại game từ cửa hàng Steam để chọn giọng văn")
        self.genre.setChecked(s.fetch_steam_genre)
        f.addRow(self.genre)
        self.upd = QCheckBox("Tự kiểm tra bản cập nhật của app khi mở")
        self.upd.setChecked(s.check_updates)
        f.addRow(self.upd)
        self.owned = QCheckBox("Hiện cả game đã mua trên Steam nhưng chưa cài (tự cập nhật khi mua game mới)")
        self.owned.setChecked(s.show_owned)
        f.addRow(self.owned)
        self.community = QCheckBox("Tra tiếng Việt trên Steam và bản Việt hóa của các nhóm (cần mạng)")
        self.community.setChecked(s.community_lookup)
        f.addRow(self.community)
        self.vt = QLineEdit(s.virustotal_api_key)
        self.vt.setEchoMode(QLineEdit.Password)
        self.vt.setPlaceholderText("Tùy chọn, miễn phí tại virustotal.com (chỉ gửi mã băm của file)")
        f.addRow("VirusTotal API key", self.vt)
        self.steam = QLineEdit(s.custom_steam_path)
        self.steam.setPlaceholderText("Tự tìm (để trống)")
        f.addRow("Thư mục Steam", self.steam)
        self.h_key = QCheckBox("Phím tắt khi đang chơi: Ctrl+Shift+G mở trợ lý, Ctrl+Shift+T dịch chữ trên màn hình")
        self.h_key.setChecked(s.helper_hotkey)
        f.addRow("Trợ lý chơi game", self.h_key)
        self.h_shot = QCheckBox("Tự chụp màn hình game kèm câu hỏi khi mở bằng phím tắt")
        self.h_shot.setChecked(s.helper_auto_screenshot)
        f.addRow(self.h_shot)
        self.h_web = QCheckBox("Cho trợ lý tra hướng dẫn, wiki của game trên web (mỗi lượt tra ≈ 260₫)")
        self.h_web.setChecked(s.helper_web_search)
        f.addRow(self.h_web)
        self.h_model = QComboBox(); self.h_model.setEditable(True); self.h_model.addItems(MODELS)
        self.h_model.setCurrentText(s.helper_model)
        f.addRow("Model của trợ lý", self.h_model)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _preset(self):
        p = PRESETS[self.preset.currentData()]
        self.m_short.setCurrentText(p["model_short"])
        self.m_long.setCurrentText(p["model_long"])

    def apply(self):
        s = self.s
        s.api_key = self.key.text().strip()
        s.engine = self.engine.currentData()
        s.ollama_model = self.o_model.currentText().strip() or "gemma3:12b"
        s.ollama_url = self.o_url.text().strip() or "http://localhost:11434"
        s.protect_enabled, s.protect_pause_s = self.protect.isChecked(), self.p_pause.value()
        s.protect_max_temp = self.p_hot.value()
        s.protect_resume_temp = min(self.p_cool.value(), self.p_hot.value() - 5)
        s.protect_session_min = self.p_session.value()
        s.preset = self.preset.currentData()
        s.model_short, s.model_long = self.m_short.currentText().strip(), self.m_long.currentText().strip()
        s.budget_usd = self.budget.value()
        s.batch_api, s.use_fallbacks = self.batch.isChecked(), self.fallback.isChecked()
        s.strip_diacritics, s.fetch_steam_genre = self.strip.isChecked(), self.genre.isChecked()
        s.custom_steam_path = self.steam.text().strip()
        s.check_updates = self.upd.isChecked()
        s.community_lookup = self.community.isChecked()
        s.show_owned = self.owned.isChecked()
        s.virustotal_api_key = self.vt.text().strip()
        s.helper_hotkey, s.helper_auto_screenshot = self.h_key.isChecked(), self.h_shot.isChecked()
        s.helper_web_search = self.h_web.isChecked()
        s.helper_model = self.h_model.currentText().strip() or "claude-opus-5-5"


class MainWindow(FramelessMixin, QMainWindow):
    TIP_GO = ("Quét file chữ của game, tính chi phí và cho xem trước chữ tiếng Việt.\n"
              "Chưa tốn tiền cho tới khi bạn bấm \"Bắt đầu dịch\".")
    update_found = Signal(object)
    vn_status = Signal(str, object)    # khóa game, VNStatus (từ luồng tra cứu nền)
    vn_done = Signal(str)
    mods_found = Signal(str, object)     # khóa game, danh sách sources.ModSource
    mods_all_done = Signal()             # tìm mod nền cho mọi game xong
    fresh_done = Signal(object, object)
    live_new = Signal(str, int)          # tên game, số câu vừa dịch khi đang chơi  # {khóa game: [freshness.Fresh]}, [freshness.Change]
    news_loaded = Signal(str, object)    # appid, danh sách tin của một game
    lib_news_done = Signal(object)        # tin của cả thư viện
    mods_shown = Signal()                 # đã tra xong các game chưa có kết quả mod
    lib_news_cached = Signal(object)      # tin lưu từ lần trước: hiện ngay trong lúc tải tin mới
    vn_cached = Signal(object, object, object)   # tình trạng tiếng Việt, bản mod đã lưu, game có bản mod hết hạn
    wish_done = Signal(object, object, str)  # wishlist, đợt giảm mới, lỗi (nếu có)
    owned_done = Signal(object)          # (thư mục Steam, lỗi): đã tra xong tên các game đã mua
    task_progress = Signal(str, int, int)  # tiến trình của việc nền chạy bằng luồng Python

    def __init__(self):
        super().__init__()
        self.init_frameless()
        self.setWindowTitle("GameVietsub")
        self.resize(WINDOW_W, WINDOW_H)
        self.s = load_settings()
        self.games: list[Game] = []
        self.owned: list[Game] = []              # game đã mua trên Steam nhưng chưa cài
        self._owned_busy = False
        self.pipeline: Pipeline | None = None
        self._thread: QThread | None = None
        self._shown_key: str | None = None       # game đang hiện ở trang chi tiết
        self._last_info = None
        self.vn: dict[str, community.VNStatus] = {}
        self.mods: dict[str, list] = {}          # bản Việt hóa dạng mod (Nexus, Workshop, hướng dẫn Steam)
        self._mods_busy: set[str] = set()
        self._mods_stale: set[str] = set()      # đang hiện kết quả cũ, cần tìm lại ở nền
        self._vn_running = False
        self.mods_found.connect(self._on_mods)
        self.mods_all_done.connect(self._on_mods_all_done)
        self.owned_done.connect(self._on_owned)
        self.fresh: dict[str, list] = {}         # độ mới của các bản Việt hóa (cũ / có thể cũ / ổn)
        self.vh_notifs: list = []                # thông báo: bản Việt hóa mới / vừa cập nhật / vừa bị cũ
        self.fresh_done.connect(self._on_fresh)
        self.live = None                         # máy chủ cho chế độ dịch khi game chạy
        self.live_spent = 0.0
        self.live_new.connect(lambda name, n: self.toast(f"🎮 Đã dịch thêm {n} câu mới trong {name}.", "info"))
        self.vn_status.connect(self._on_vn_status)
        self.vn_done.connect(self._on_vn_done)
        self.news_loaded.connect(self._on_news_loaded)
        self.lib_news_done.connect(self._on_lib_news)
        self.lib_news_cached.connect(self._on_cached_news)
        self.mods_shown.connect(lambda: self.task_end("mods"))
        self.vn_cached.connect(self._on_vn_cached)
        self.wish_done.connect(self._on_wishlist)
        self.wish: list = []
        self._wish_running = False
        self._wish_error = ""
        self.prices = steam_wishlist.PriceHistory()
        self.task_progress.connect(self.task_set)
        self.tasks: dict[str, list] = {}
        self.seen = steam_news.SeenStore()
        self.lib_news: list = []
        self._news_running = False

        self.setWindowIcon(app_icon())

        # ---------------- thanh trên cùng (thay thanh tiêu đề của Windows)
        self._app_on: dict[str, bool] = {}       # khóa game -> bản dịch của app đang dùng trong game
        self._app_tr: dict[str, bool] = {}       # khóa game -> đã Việt hóa bằng app (đỡ đọc đĩa mỗi lần lọc)
        header = TitleBar()
        hl = QHBoxLayout(header); hl.setContentsMargins(18, 0, 10, 0); hl.setSpacing(4)
        logo = QLabel(); logo.setPixmap(paint_logo(32))
        self.app_name = QLabel("GameVietsub"); self.app_name.setObjectName("appName")
        self.nav = NavBar()
        self.tab_lib, self.tab_wish, self.tab_tools = (self.nav.add(t) for t in ("TRÒ CHƠI", "WISHLIST", "CÔNG CỤ"))
        self.tab_group = QButtonGroup(self); self.tab_group.setExclusive(True)
        for i, b in enumerate((self.tab_lib, self.tab_wish, self.tab_tools)):
            self.tab_group.addButton(b, i)
        self.tab_lib.setChecked(True)
        self.tab_group.idClicked.connect(self._switch_tab)
        self.profile = ProfilePill()
        self.btn_bell = IconButton("bell", "Thông báo: tin cập nhật mới của các game trong thư viện")
        self.btn_bell.clicked.connect(self.show_notifications)
        self.notif = NotificationPanel(self)
        self.notif.open_item.connect(self._open_news_item)
        self.notif.mark_all.connect(self._mark_all_news)
        self.overlay = None
        self.hotkey = None
        self.btn_refresh = IconButton("refresh", "Làm mới thư viện và quét lại các nguồn Việt hóa")
        self.btn_refresh.clicked.connect(self.refresh_all)
        self.btn_update = IconButton("update", "Kiểm tra cập nhật")
        self.btn_update.clicked.connect(self.update_app)
        self.btn_settings = IconButton("settings", "Cài đặt")
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_min = IconButton("min", "Thu nhỏ"); self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max = IconButton("max", "Phóng to"); self.btn_max.clicked.connect(self.toggle_max)
        self.btn_close = IconButton("close", "Đóng", danger=True); self.btn_close.clicked.connect(self.close)
        hl.addWidget(logo); hl.addSpacing(6); hl.addWidget(self.app_name); hl.addSpacing(10)
        hl.addWidget(self.nav); hl.addStretch(1); hl.addWidget(self.profile); hl.addSpacing(8)
        for b in (self.btn_bell, self.btn_refresh, self.btn_update, self.btn_settings):
            hl.addWidget(b)
        hl.addSpacing(10)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            hl.addWidget(b); b.setVisible(self._native)
        self.progress = TaskProgress()

        # ---------------- các trang: 0 trò chơi, 1 wishlist, 2 công cụ, 3 chi tiết game
        self.left_stack = QStackedWidget()
        lib_page = QWidget(); lib_l = QVBoxLayout(lib_page); lib_l.setContentsMargins(30, 18, 16, 10); lib_l.setSpacing(10)
        self.search = QLineEdit(); self.search.setObjectName("search")
        self.search.setPlaceholderText("🔍  Tìm game trong thư viện...")
        self.search.textChanged.connect(self._filter)
        # Ô tìm kiếm + nút "Lọc" (bấm vào xổ xuống bảng ô tích: trạng thái cài, tiếng Việt, thời gian chơi, sắp xếp)
        self.f_sort = QComboBox(self)
        self.f_sort.addItems([t for t, _ in SORTS])
        self.f_sort.currentIndexChanged.connect(lambda _i: self._filter())
        self.btn_filter = QPushButton("⏷  Lọc"); self.btn_filter.setObjectName("filterBtn")
        self.btn_filter.setCursor(Qt.PointingHandCursor)
        self.filter_pop = FilterPopup(self, self.f_sort)
        self.filter_pop.set_selected(self.s.library_filters or {})
        self.filter_pop.changed.connect(self._filters_changed)
        self.filter_pop.reset.connect(self._reset_filters)
        self.btn_filter.clicked.connect(self._show_filters)
        self.btn_view = IconButton("list", "Đổi kiểu xem: ảnh bìa / bảng")
        self.btn_view.clicked.connect(self._toggle_view)
        self.search.setFixedWidth(250)
        srow = QHBoxLayout(); srow.setSpacing(8); srow.setContentsMargins(14, 0, 10, 0)    # thẳng mép với bìa
        srow.addWidget(SectionTitle("Danh sách"), 1); srow.addSpacing(8)
        srow.addWidget(self.search); srow.addWidget(self.btn_filter); srow.addWidget(self.btn_view)
        lib_l.addLayout(srow)

        self.list = GameTable(0, 4)
        self.list.setHorizontalHeaderLabels(["Game", "Tiếng Việt", "Bản Việt hóa (nhóm)", "Đã chơi"])
        self.list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        vh = self.list.verticalHeader()          # cột số thứ tự 1, 2, 3...
        vh.setVisible(True); vh.setDefaultAlignment(Qt.AlignCenter); vh.setFixedWidth(46)
        vh.setSectionResizeMode(QHeaderView.Fixed); vh.setSectionsClickable(False)
        self.list.set_corner_text("STT")
        self.list.setWordWrap(False)
        hh = self.list.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setDefaultAlignment(Qt.AlignCenter)
        hh.setHighlightSections(False)
        hh.setSectionsClickable(True)
        hh.sectionClicked.connect(self._header_sort)
        hh.setCursor(Qt.PointingHandCursor)
        self.list.setColumnWidth(1, 190)
        self.list.setColumnWidth(2, 250)
        self.list.setColumnWidth(3, 130)
        self.list.verticalHeader().setDefaultSectionSize(44)
        self.list.setShowGrid(True)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setItemDelegate(RowDelegate(self.list))
        self.badges = BadgeDelegate(self.list, theme.VN_COLORS)
        self.list.setItemDelegateForColumn(1, self.badges)
        self.list.setSortingEnabled(False)
        self.list.itemSelectionChanged.connect(lambda: self._select(self.list.currentRow()))
        self.list.clicked.connect(lambda _i: self.open_game(self.list.currentRow()))
        self.grid = GameGrid()
        self.grid.loader.root = find_steam_root(self.s.custom_steam_path)
        self.grid.picked.connect(self.open_game)
        gscroll = QScrollArea(); gscroll.setWidgetResizable(True); gscroll.setFrameShape(QFrame.NoFrame)
        gscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        gscroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)      # luôn có chỗ cho thanh cuộn: lưới không giật cột
        gscroll.setWidget(self.grid); gscroll.setAlignment(Qt.AlignTop); gscroll.verticalScrollBar().setSingleStep(48)
        self.grid.focus_moved.connect(lambda r: gscroll.ensureVisible(r.center().x(), r.center().y(), 0, r.height() // 2))
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(gscroll); self.view_stack.addWidget(self.list)
        lib_l.addWidget(self.view_stack, 1)
        self._apply_view()
        self.vn_summary = QLabel(""); self.vn_summary.setContentsMargins(14, 0, 0, 0); self.vn_summary.setObjectName("muted")
        lib_l.addWidget(self.vn_summary)
        self.left_stack.addWidget(lib_page)
        self.left_stack.addWidget(self._build_wish_page())
        self.left_stack.addWidget(self._build_tools_page())

        # ---------------- cột phải: chưa chọn game / chi tiết game
        self.stack = QStackedWidget()
        empty = QFrame()
        el = QVBoxLayout(empty); el.setAlignment(Qt.AlignCenter); el.setSpacing(10)
        big = QLabel(); big.setPixmap(paint_logo(96)); big.setAlignment(Qt.AlignCenter)
        t1 = QLabel("Chọn một game để bắt đầu"); t1.setObjectName("emptyTitle"); t1.setAlignment(Qt.AlignCenter)
        t2 = QLabel("Danh sách cho biết game nào Steam đã có tiếng Việt, game nào đã có bản Việt hóa miễn phí "
                    "của các nhóm, và game nào chưa có.\nVới game chưa có, app quét file chữ tiếng Anh rồi dịch "
                    "bằng AI: Quét → Ước tính chi phí → Dịch → Ghi vào game.")
        t2.setObjectName("emptyText"); t2.setWordWrap(True); t2.setAlignment(Qt.AlignCenter); t2.setMaximumWidth(460)
        for w_ in (big, t1, t2):
            el.addWidget(w_, 0, Qt.AlignHCenter)
        self.stack.addWidget(empty)

        self.images = ImageLoader(self)
        self.detail = QWidget()
        cols = QHBoxLayout(self.detail); cols.setContentsMargins(0, 0, 8, 0); cols.setSpacing(16)
        dl = QVBoxLayout(); dl.setSpacing(12)            # trái: ảnh, thông tin, thành tựu
        dr = QVBoxLayout(); dr.setSpacing(12)            # phải: tiếng Việt, phần dịch, thao tác nhanh, tin
        cols.addLayout(dl, 3); cols.addLayout(dr, 2)

        # --- ảnh bìa + thông tin kiểu Steam
        self.hero = HeroBanner()
        dl.addWidget(self.hero)
        info = QFrame(); info.setObjectName("card")
        il = QVBoxLayout(info); il.setContentsMargins(16, 10, 16, 12); il.setSpacing(8)
        self.title = QLabel(""); self.title.setObjectName("gameTitle"); self.title.setWordWrap(True)
        self.path = QLabel(""); self.path.setObjectName("path")
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.badge_row = QHBoxLayout(); self.badge_row.setSpacing(6)
        il.addWidget(self.title); il.addLayout(self.badge_row)
        self.path.hide()
        self.t_play, self.t_2wk, self.t_last, self.t_size = (StatTile("Đã chơi"), StatTile("2 tuần qua"),
                                                             StatTile("Lần chơi gần nhất"), StatTile("Dung lượng"))
        il.addLayout(stat_grid([self.t_play, self.t_2wk, self.t_last, self.t_size], 4))
        self.ach_head = QHBoxLayout()
        self.ach_label = QLabel(""); self.ach_label.setStyleSheet("font-weight: 600;")
        self.btn_all_ach = QPushButton("Xem tất cả"); self.btn_all_ach.setObjectName("ghost")
        self.btn_all_ach.setCursor(Qt.PointingHandCursor); self.btn_all_ach.clicked.connect(self.show_achievements)
        self.ach_head.addWidget(self.ach_label); self.ach_head.addStretch(1); self.ach_head.addWidget(self.btn_all_ach)
        self.ach_bar = SmoothProgress()
        self.ach_list = QVBoxLayout(); self.ach_list.setSpacing(0)
        self.ach_box = QWidget(); ab = QVBoxLayout(self.ach_box); ab.setContentsMargins(0, 4, 0, 0); ab.setSpacing(6)
        ab.addLayout(self.ach_head); ab.addWidget(self.ach_bar); ab.addLayout(self.ach_list)
        il.addWidget(self.ach_box)
        dl.addWidget(info)

        # --- tình trạng tiếng Việt
        vn_card = QFrame(); vn_card.setObjectName("card")
        vl = QVBoxLayout(vn_card); vl.setContentsMargins(18, 12, 18, 14); vl.setSpacing(6)
        s1 = QLabel("TIẾNG VIỆT"); s1.setObjectName("sectionTitle")
        self.vn_box = QLabel("")
        self.vn_box.setWordWrap(True)
        self.vn_box.setTextFormat(Qt.RichText)
        self.vn_box.setOpenExternalLinks(False)
        self.vn_box.linkActivated.connect(self.show_mods)
        self.vn_box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        # các bản Việt hóa có sẵn của nhóm / mod, mỗi bản một dòng kèm nút mở trang chính thức
        self.vs_box = QWidget(); self.vs_list = QVBoxLayout(self.vs_box)
        self.vs_list.setContentsMargins(0, 6, 0, 0); self.vs_list.setSpacing(6)
        self._vs_shown: list = []
        # nút dịch / cài / dừng nằm bên phải, cùng hàng với dòng tình trạng
        self.vn_row = QHBoxLayout(); self.vn_row.setSpacing(12); self.vn_row.addWidget(self.vn_box, 1)
        self.job_box = QWidget(); self.job_lay = QVBoxLayout(self.job_box)       # tiến trình lúc đang dịch
        self.job_lay.setContentsMargins(0, 8, 0, 0); self.job_lay.setSpacing(8)
        vl.addWidget(s1); vl.addLayout(self.vn_row); vl.addWidget(self.job_box); vl.addWidget(self.vs_box)
        self.vs_box.hide()
        dr.addWidget(vn_card)

        # --- Việt hóa bằng AI (chỉ cho game chưa có tiếng Việt / bản miễn phí)
        self.btn_go = QPushButton("Dịch ngay"); self.btn_go.setObjectName("primary")
        self.btn_go.setToolTip(self.TIP_GO)
        self._translating = False
        self.steps = StepBar()
        self.bar = SmoothProgress()
        self.bar_text = QLabel(""); self.bar_text.setObjectName("muted")
        # kết quả quét: số dòng, chi phí, font
        self.plan_box = QWidget()
        pb = QVBoxLayout(self.plan_box); pb.setContentsMargins(0, 0, 0, 0); pb.setSpacing(10)
        self.p_lines, self.p_free, self.p_todo, self.p_cost = (StatTile("Tổng số dòng chữ"),
                                                               StatTile("Dịch sẵn, miễn phí"),
                                                               StatTile("Cần AI dịch"), StatTile("Chi phí dự kiến"))
        self.p_unique = self.p_free
        pb.addLayout(stat_grid([self.p_lines, self.p_free, self.p_todo, self.p_cost], 4))
        self.p_note = QLabel(""); self.p_note.setObjectName("muted"); self.p_note.setWordWrap(True)
        pb.addWidget(self.p_note)
        s3 = QLabel("CHỮ TIẾNG VIỆT SẼ HIỆN TRONG GAME"); s3.setObjectName("sectionTitle")
        self.font_picker = FontPicker()
        pb.addWidget(s3); pb.addWidget(self.font_picker)
        self.chk_runtime = QCheckBox("Không sửa file game: dịch khi game chạy (Alt+T bật/tắt tiếng Việt; game cập nhật "
                                     "không bị hỏng; dịch thêm câu mới gặp khi chơi)")
        self.chk_runtime.setToolTip("Cài BepInEx + XUnity.AutoTranslator (mã nguồn mở) vào thư mục game thay vì sửa file "
                                    "dữ liệu của game. Chỉ dùng cho game offline: game online có chống gian lận có thể "
                                    "coi plugin là can thiệp.")
        self.chk_runtime.hide()
        pb.addWidget(self.chk_runtime)
        prow = QHBoxLayout(); prow.setSpacing(8)
        self.btn_start = QPushButton("Bắt đầu dịch"); self.btn_start.setObjectName("primary")
        self.btn_gloss = QPushButton("Thuật ngữ")
        self.btn_gloss.setToolTip("Danh sách thuật ngữ dịch cố định cho game này (tên riêng, kỹ năng...)")
        self.btn_drop = QPushButton("Đóng")
        self.btn_compare = QPushButton("⚖  So sánh model")
        self.btn_compare.setToolTip("Dịch thử vài câu của game bằng Haiku, Sonnet, Opus để chọn model rẻ mà dịch tốt")
        prow.addWidget(self.btn_start); prow.addWidget(self.btn_compare); prow.addWidget(self.btn_gloss)
        prow.addWidget(self.btn_drop); prow.addStretch(1)
        pb.addLayout(prow)
        self.btn_cancel = QPushButton("■  Dừng")
        for b, fn in ((self.btn_go, self.start), (self.btn_start, self.begin_translation),
                      (self.btn_gloss, self.edit_glossary), (self.btn_drop, self._drop_plan),
                      (self.btn_compare, self.compare_models),
                      (self.btn_cancel, self.cancel)):
            b.clicked.connect(fn); b.setCursor(Qt.PointingHandCursor)
        self.btn_install = QPushButton("Cài để dịch"); self.btn_install.setObjectName("primary")
        self.btn_install.setToolTip("Mở hộp cài đặt của Steam. Cài xong game tự hiện trong danh sách để Việt hóa.")
        self.btn_install.setCursor(Qt.PointingHandCursor)
        self.btn_install.clicked.connect(self.install_in_steam); self.btn_install.hide()
        for b in (self.btn_go, self.btn_install, self.btn_cancel):
            self.vn_row.addWidget(b, 0, Qt.AlignTop)
        self.btn_cancel.hide()
        for w_ in (self.steps, self.bar, self.bar_text):
            self.job_lay.addWidget(w_)
        self.bar_text.setWordWrap(True); self.job_box.hide()
        self.plan_dlg = PlanDialog(self.plan_box, self)
        self.plan_dlg.btn_live.clicked.connect(self.enable_live_only)       # kết quả quét hiện trong popup
        self.plan_dlg.rejected.connect(self._drop_plan)

        # --- game đã được app Việt hóa: khôi phục / áp dụng lại
        self._old_only = False                       # chỉ còn bản dịch cũ được giữ lại, không dùng trong game
        self.restore_card = QFrame(); self.restore_card.setObjectName("card")
        rl = QVBoxLayout(self.restore_card); rl.setContentsMargins(18, 12, 18, 14); rl.setSpacing(8)
        s4 = QLabel("BẢN DỊCH CỦA APP"); s4.setObjectName("sectionTitle")
        rrow = QHBoxLayout(); rrow.setSpacing(8)
        self.btn_restore = QPushButton("↩  Khôi phục ngôn ngữ gốc"); self.btn_restore.setObjectName("danger")
        self.btn_reapply = QPushButton("Áp dụng lại bản dịch")
        self.btn_font = QPushButton("Đổi font")
        self.btn_open_tr = QPushButton("Mở thư mục bản dịch"); self.btn_open_tr.setObjectName("ghost")
        for b, fn in ((self.btn_restore, self.restore), (self.btn_reapply, self.reapply),
                      (self.btn_font, self.fonts), (self.btn_open_tr, self.open_translated)):
            b.clicked.connect(fn); b.setCursor(Qt.PointingHandCursor); rrow.addWidget(b)
        rrow.addStretch(1)
        rl.addWidget(s4); rl.addLayout(rrow)
        dr.addWidget(self.restore_card)

        # --- tin cập nhật của game (thông báo chính thức trên Steam)
        self.news_card = QFrame(); self.news_card.setObjectName("card")
        nl = QVBoxLayout(self.news_card); nl.setContentsMargins(16, 12, 16, 12); nl.setSpacing(6)
        nh = QHBoxLayout()
        s5 = QLabel("TIN CẬP NHẬT"); s5.setObjectName("sectionTitle")
        self.btn_news_all = QPushButton("Xem trên Steam ↗"); self.btn_news_all.setObjectName("ghost")
        self.btn_news_all.setCursor(Qt.PointingHandCursor)
        self.btn_news_all.clicked.connect(self._open_steam_news)
        nh.addWidget(s5); nh.addStretch(1); nh.addWidget(self.btn_news_all)
        self.update_line = QLabel(""); self.update_line.setWordWrap(True)
        self.news_list = QVBoxLayout(); self.news_list.setSpacing(2)
        nl.addLayout(nh); nl.addWidget(self.update_line); nl.addLayout(self.news_list)
        dr.addWidget(self._build_quick_card())
        dr.addWidget(self.news_card)
        dl.addStretch(1); dr.addStretch(1)
        self.left_col, self.right_col = dl, dr

        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.detail)
        self.stack.addWidget(scroll)
        self.wish_detail = WishDetail(self.images)
        wscroll = QScrollArea(); wscroll.setWidgetResizable(True); wscroll.setFrameShape(QFrame.NoFrame)
        wscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); wscroll.setWidget(self.wish_detail)
        self.stack.addWidget(wscroll)
        self._achs: list = []
        self._plan = None
        self._game_fonts: list = []

        # Nhật ký kỹ thuật không hiện trên giao diện: chỉ ghi ra file để gỡ lỗi khi cần.
        self._log_lines: list[str] = []

        # Bảng chi tiết (self.stack) dùng chung: nằm ở trang chi tiết game hoặc bên phải trang wishlist
        detail_page = QWidget(); dp = QVBoxLayout(detail_page)
        dp.setContentsMargins(36, 18, 22, 16); dp.setSpacing(12)
        self.btn_back = QPushButton("‹  Danh sách game"); self.btn_back.setObjectName("back")
        self.btn_back.setCursor(Qt.PointingHandCursor); self.btn_back.setShortcut("Esc")
        self.btn_back.clicked.connect(self.show_library)
        dp.addWidget(self.btn_back, 0, Qt.AlignLeft)
        self.detail_slot = QVBoxLayout(); dp.addLayout(self.detail_slot, 1)
        self.detail_slot.addWidget(self.stack)
        self.left_stack.addWidget(detail_page)

        root = QVBoxLayout(); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        root.addWidget(header); root.addWidget(self.left_stack, 1)
        w = StarBackground(); w.setObjectName("central"); w.setLayout(root); self.setCentralWidget(w)
        self.floating = FloatingBar(self.progress, w)
        self._busy(False)
        # Tự đồng bộ khi Steam cài, gỡ hoặc cập nhật game (đợi 2 giây cho Steam ghi xong)
        self.watcher = QFileSystemWatcher(self)
        self._sync_timer = QTimer(self); self._sync_timer.setSingleShot(True); self._sync_timer.setInterval(2000)
        self._sync_timer.timeout.connect(lambda: self.load_games(quiet=True))
        self.watcher.directoryChanged.connect(lambda _p: self._sync_timer.start())
        self.watcher.fileChanged.connect(lambda _p: self._sync_timer.start())
        self.load_games()
        if self.s.check_updates and updater.UPDATE_REPO:
            self.update_found.connect(self._offer_update)
            threading.Thread(target=self._bg_check, daemon=True).start()
        self._setup_hotkey()
        self.grid.setFocus()                     # mở app là dùng được phím mũi tên để chọn game
        # nạp sẵn thư viện gọi AI ở luồng nền (mất vài giây lần đầu) để trợ lý chơi game trả lời ngay
        threading.Thread(target=lambda: __import__("anthropic"), daemon=True).start()

    # ------------------------------------------------------------ dịch khi game chạy (câu mới gặp khi chơi)
    def enable_live_only(self):
        """Game không quét được chữ (vd. Unity IL2CPP mã hóa): cài plugin, dịch dần các câu hiện trong game."""
        g = self.current()
        if not g:
            return
        try:
            runtime.install(g.path, live=True, strip_diacritics=self.s.strip_diacritics)
        except (runtime.RuntimeError_, OSError) as e:
            QMessageBox.warning(self, "Không cài được", str(e))
            return
        self.s.live_translate = True
        save_settings(self.s)
        self.plan_dlg.done(QDialog.Accepted)
        self.ensure_live()
        self._refresh_restore(g)
        self.toast(f"Đã bật dịch khi đang chơi cho {g.name}. Mở game và để app chạy: chữ sẽ được dịch dần.", "ok")

    def _runtime_games(self) -> list:
        return [g for g in self.games if g.path and runtime.status(g.path) == "ours"]

    def ensure_live(self):
        if self.live or not self.s.live_translate or not self._runtime_games():
            return
        srv = runtime.LiveServer(self._live_translate, self._live_saved)
        try:
            srv.start()
        except OSError as e:
            self.log(f"Không mở được cổng dịch khi chơi ({runtime.LIVE_PORT}): {e}")
            return
        self.live = srv

    def _live_game(self):
        games = self._runtime_games()
        if len(games) <= 1:
            return games[0] if games else None
        try:                                       # nhiều game: chọn game đang chạy
            import subprocess
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
        except Exception:
            out = ""
        for g in games:
            if any(f'"{e.name.lower()}"' in out for e in Path(g.path).glob("*.exe")):
                return g
        return None

    def _live_translate(self, texts: list[str]) -> dict:
        g = self._live_game()
        if not g:
            return {}
        pl = Pipeline(g.name, g.path, g.key, self.s, log=lambda m: None)
        if self.live_spent >= self.s.budget_usd or not self.s.can_translate():
            from vietsub.formats.base import TextUnit       # hết trần chi phí / chưa có key: chỉ phần miễn phí
            from vietsub.detect import EngineInfo
            plan = pl.plan(EngineInfo("Unity", Path(g.path)),
                           [TextUnit(Path("live"), str(i), t) for i, t in enumerate(texts)])
            return {t: plan.items[t.strip()].translation for t in texts
                    if t.strip() in plan.items and plan.items[t.strip()].translation}
        res, spent = pl.translate_texts(texts)
        self.live_spent += spent
        return res

    def _live_saved(self, new: dict):
        g = self._live_game()
        if g:
            runtime.write_translations(g.path, new)
            self.live_new.emit(g.name, len(new))

    def closeEvent(self, ev):
        if self.live:
            self.live.stop()
            self.live = None
        self.grid.loader.stop()
        if self.hotkey:
            self.hotkey.unregister()
            self.hotkey_tr.unregister()
        if self.overlay:
            self.overlay.close()
        super().closeEvent(ev)

    # ------------------------------------------------------------ danh sách game
    def load_games(self, quiet: bool = False, refresh: bool = False):
        self.task_start("lib", "Đang tải lại thư viện Steam", 3)
        QApplication.processEvents()
        root = find_steam_root(self.s.custom_steam_path)
        keep = self.current()
        before = {g.appid or str(g.path) for g in self.games}
        games, user = sync_library(root, self.s.extra_library_paths)
        games += [Game(name=m["name"], path=Path(m["path"]), source="manual") for m in self.s.manual_games
                  if Path(m["path"]).is_dir()]
        self.games = games
        self._app_tr.clear(); self._app_on.clear()
        self.grid.loader.root = root
        self.profile.set_user((user.persona or user.account) if user else "",
                              root / "config" / "avatarcache" / f"{user.steamid64}.png" if root and user else None)
        self._load_owned(root, user)
        self.task_set("lib", 2, 3)
        self._filter(keep)
        self._rewatch(root)
        self.task_end("lib")
        self.lookup_vietnamese(refresh=refresh)
        self.refresh_library_news(refresh=refresh)
        self.refresh_wishlist()
        if quiet:
            added = [g.name for g in games if (g.appid or str(g.path)) not in before]
            if added:
                self.log("Steam vừa có thêm: " + ", ".join(added))
            return
        self.log(f"Steam: {root or 'không tìm thấy (có thể thêm game thủ công)'} - {len(self.games)} game"
                 + (f", tài khoản {user.persona or user.account}." if user else "."))
        if not self.s.can_translate():
            self.log("Chưa có API key: mở Cài đặt để nhập (hoặc đặt biến môi trường ANTHROPIC_API_KEY), hoặc chọn "
                     "dịch bằng AI trên máy (Ollama).")

    def _load_owned(self, root, user=None):
        """Game đã mua chưa cài: lấy ngay từ tên đã lưu, tra tên của appid mới (game vừa mua) ở luồng nền."""
        if not self.s.show_owned or not root:
            self.owned = []
            return
        ids = owned_appids(root)
        cache = owned_games.load_cache()
        self.owned = owned_games.not_installed(root, {g.appid for g in self.games if g.appid}, cache, ids)
        if user:
            act = app_activity(root, user)
            for g in self.owned:
                a = act.get(g.appid, {})
                g.last_played, g.playtime_min = a.get("last_played", 0), a.get("playtime", 0)
        if self._owned_busy or not ids - set(cache):
            return
        self._owned_busy = True

        def work():
            err = ""
            try:
                owned_games.resolve(ids, cache)
                owned_games.save_cache(cache)
            except Exception as e:
                err = str(e)
            try:
                self.owned_done.emit((root, user, err))
            except (RuntimeError, TypeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_owned(self, res):
        root, user, err = res
        self._owned_busy = False
        if err:
            self.log(f"Không tra được tên các game đã mua trên Steam (cần mạng): {err}")
            return
        before = {g.appid for g in self.owned}
        self._load_owned(root, user)
        new = [g.name for g in self.owned if g.appid not in before]
        if new and before:
            self.log("Tài khoản Steam vừa có thêm (chưa cài): " + ", ".join(new))
            self.toast(f"Steam vừa có game mới: {', '.join(new[:3])}. Chọn game rồi bấm nút cài; cài xong "
                       "app tự hiện để Việt hóa.", "ok")
        elif new:
            self.log(f"Đã đọc {len(new)} game đã mua trên Steam nhưng chưa cài (ghi \"chưa cài\" trong danh sách).")
        self._filter()
        self.lookup_vietnamese()

    def install_in_steam(self):
        g = self.current()
        if g and g.appid:
            QDesktopServices.openUrl(QUrl(f"steam://install/{g.appid}"))
            self.toast(f"Đã mở hộp cài {g.name} trong Steam. Cài xong, game tự hiện trong app để Việt hóa.", "ok")

    def _rewatch(self, root):
        old = self.watcher.files() + self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        paths = [str(p) for p in watch_paths(root, self.s.extra_library_paths) if p.exists()]
        if paths:
            self.watcher.addPaths(paths)

    def _category(self, g: Game) -> str:
        st = self.vn.get(g.key)
        cat = ("pending" if self._vn_running else "unknown") if st is None else st.category
        if cat in ("none", "unknown", "paid") and any(m.full_game for m in self.mods.get(g.key, [])):
            return "mod"
        return cat

    def _filter(self, keep: Game | None = None):
        keep = keep if isinstance(keep, Game) else self.current()
        shown = self._visible_games()
        self.list.blockSignals(True)
        self.list.setRowCount(0)
        for g in shown:
            row = self.list.rowCount()
            self.list.insertRow(row)
            tag = {"manual": "  (thêm tay)", "owned": "  (chưa cài)"}.get(
                g.source, "" if g.installed else "  (đang tải/cập nhật)")
            it = QTableWidgetItem(g.name + tag)
            if g.source == "owned":
                it.setForeground(QBrush(QColor(theme.MUTED)))
            it.setData(Qt.UserRole, g)
            f = QFont(self.list.font()); f.setPointSizeF(9.5); it.setFont(f)
            self.list.setItem(row, 0, it)
            self.list.setItem(row, 1, QTableWidgetItem())
            self.list.setItem(row, 2, QTableWidgetItem())
            pt = QTableWidgetItem(fmt_hours(g.playtime_min) if g.playtime_min else "—")
            pt.setTextAlignment(Qt.AlignCenter)
            f = QFont(self.list.font()); f.setPointSizeF(11); f.setBold(bool(g.playtime_min)); pt.setFont(f)
            pt.setForeground(QBrush(QColor(theme.TEXT if g.playtime_min else theme.MUTED)))
            self.list.setItem(row, 3, pt)
            self._paint_row(row, g)
            if keep and (g.key, g.source, g.path) == (keep.key, keep.source, keep.path):
                self.list.selectRow(row)
        self.list.blockSignals(False)
        self.grid.set_cards([self._card(g) for g in shown])
        if keep and self.current() is None:
            self._select(-1)
        self._update_summary()

    def _visible_games(self) -> list[Game]:
        q = self.search.text().lower().strip()
        sel = self.filter_pop.selected()
        key, rev = SORTS[max(0, self.f_sort.currentIndex())][1]
        out = [g for g in self.games + self.owned if (not q or q in g.name.lower()) and self._passes(g, sel)]
        name = lambda g: g.name.casefold()
        keyf = {"name": name, "play": lambda g: g.playtime_min, "last": lambda g: g.last_played,
                "size": lambda g: g.size_bytes, "vn": lambda g: _VN_ORDER.get(self._category(g), 9)}[key]
        out.sort(key=name)                       # cùng giá trị thì xếp theo tên
        out.sort(key=keyf, reverse=rev)
        return out

    def _header_sort(self, col: int):
        """Bấm tiêu đề cột: sắp xếp theo cột đó (bấm lần nữa để đảo chiều)."""
        pairs = {0: (0, 1), 1: (6, 6), 2: (6, 6), 3: (2, 3)}
        a, b = pairs.get(col, (0, 1))
        self.f_sort.setCurrentIndex(b if self.f_sort.currentIndex() == a else a)

    def _app_translated(self, g: Game) -> bool:
        if g.source == "owned":
            return False
        if g.key not in self._app_tr:
            bm = BackupManager(g.key, g.path)
            self._app_tr[g.key] = bm.has_backup() or bool(bm.snapshots())
        return self._app_tr[g.key]

    def _card(self, g: Game) -> Card:
        """Thẻ bìa của game: chấm màu và dòng chữ cho biết tình trạng tiếng Việt."""
        cat = self._category(g)
        text, color = VN_CATEGORY[cat]
        text = CARD_TEXT.get(cat, text)
        active = self._app_active(g)
        ready = g.installed or g.source == "manual"
        footer, line = ("VIỆT HÓA", theme.ACCENT_2) if active else CARD_FOOTER.get(cat, ("", theme.ACCENT_2))
        action = ""
        soft = not active and cat in ("none", "paid")
        if soft or (cat == "unknown" and not active):  # đang tra (pending) thì chưa mời dịch
            action = "CÀI ĐỂ DỊCH" if g.source == "owned" else "DỊCH NGAY" if ready else ""
        if active:
            text, color = "Dịch AI bằng app", theme.GREEN
        elif g.source == "owned":
            text = f"Chưa cài · {text}"
        elif not ready:
            text = f"Đang tải · {text}"
        return Card(g.key, g.name, g.appid, text, color, footer, line, soft, action, g.source == "owned")

    def _app_active(self, g: Game) -> bool:
        """Bản dịch của app đang dùng trong game: đã ghi vào file game, hoặc chế độ dịch khi chạy."""
        if g.source == "owned":
            return False
        if g.key not in self._app_on:
            self._app_on[g.key] = BackupManager(g.key, g.path).has_backup() or runtime.status(g.path) == "ours"
        return self._app_on[g.key]

    # ------------------------------------------------------------ chuyển trang
    def _go(self, i: int):
        """Chuyển sang trang `i` với hiệu ứng hiện dần."""
        if self.left_stack.currentIndex() != i:
            self.left_stack.setCurrentIndex(i)
            fade_in(self.left_stack.currentWidget(), 240)

    def open_game(self, row: int):
        """Mở trang chi tiết của game ở hàng `row` (thứ tự thẻ bìa và hàng trong bảng giống nhau)."""
        it = self.list.item(row, 0) if row >= 0 else None
        if it is None:
            return
        if getattr(self, "_running", False) and it.data(Qt.UserRole).key != self._shown_key:
            self.toast(f"Đang xử lý {self.title.text()}. Xong việc này mới mở được game khác.", "warn")
            return
        self.list.selectRow(row)
        self._select(row)
        if getattr(self, "_running", False):
            self.stack.setCurrentIndex(1)
        self.detail_slot.addWidget(self.stack)
        self._go(3)

    def show_library(self):
        self.tab_lib.setChecked(True)
        self._go(0)
        self.grid.setFocus()

    def _toggle_view(self):
        self.s.library_view = "list" if self.s.library_view == "grid" else "grid"
        save_settings(self.s)
        self._apply_view()
        fade_in(self.view_stack.currentWidget(), 220)

    def _apply_view(self):
        grid = self.s.library_view != "list"
        self.view_stack.setCurrentIndex(0 if grid else 1)
        self.btn_view.set_icon("list" if grid else "grid")

    def _build_tools_page(self) -> QWidget:
        page = QWidget(); lay = QVBoxLayout(page); lay.setContentsMargins(36, 18, 36, 20); lay.setSpacing(16)
        lay.addWidget(SectionTitle("Công cụ"))
        g = QGridLayout(); g.setSpacing(16)
        for i, (icon, title, desc, fn) in enumerate((
                ("gamepad", "Trợ lý game", "Hỏi đáp khi bị kẹt trong game. Phím tắt khi đang chơi: Ctrl+Shift+G.",
                 self.open_helper),
                ("shield", "Kiểm tra file", "Quét virus và kiểm tra nguồn của file Việt hóa đã tải về.", self.check_file),
                ("plus", "Thêm game", "Thêm game không có trên Steam vào danh sách.", self.add_manual),
                ("refresh", "Làm mới", "Đọc lại thư viện Steam, tin cập nhật và quét lại mọi nguồn Việt hóa.",
                 self.refresh_all),
                ("desktop", "Lối tắt Desktop", "Tạo biểu tượng mở app ngoài màn hình Desktop.", self.make_shortcut),
                ("update", "Kiểm tra cập nhật", f"Bạn đang dùng bản {__version__}. Xem thay đổi trước khi cập nhật.",
                 self.update_app),
                ("settings", "Cài đặt", "Khóa API, model dịch, thư mục Steam và các tùy chọn khác.", self.open_settings))):
            b = ToolCard(icon, title, desc)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            g.addWidget(b, i // 3, i % 3)
        lay.addLayout(g); lay.addStretch(1)
        return page

    def _filter_keys(self, g: Game) -> dict[str, set[str]]:
        """Các ô lọc mà game này khớp, theo từng nhóm."""
        vn = {self._category(g)}
        if self._app_active(g) or self._app_translated(g) and not vn & {"steam", "free"}:
            vn.add("app")
        return {"inst": {install_state(g)}, "vn": vn,
                "time": {k for k, _ in TIME_CHECKS if TIME_FILTERS[int(k)][1](g)}}

    def _passes(self, g: Game, sel: dict[str, set[str]]) -> bool:
        if not any(sel.values()):
            return True
        keys = self._filter_keys(g)
        return all(not want or want & keys[gid] for gid, want in sel.items())

    def _show_filters(self):
        counts: dict[tuple[str, str], int] = {}
        for g in self.games + self.owned:
            for gid, ks in self._filter_keys(g).items():
                for k in ks:
                    counts[(gid, k)] = counts.get((gid, k), 0) + 1
        self.filter_pop.set_counts(counts)
        self.filter_pop.adjustSize()
        p = self.btn_filter.mapToGlobal(self.btn_filter.rect().bottomRight())
        self.filter_pop.move(p.x() - self.filter_pop.width(), p.y() + 6)
        self.filter_pop.show()

    def _filters_changed(self):
        self.s.library_filters = {k: sorted(v) for k, v in self.filter_pop.selected().items() if v}
        save_settings(self.s)
        self._filter()

    def _reset_filters(self):
        self.filter_pop.set_selected({})
        self.f_sort.blockSignals(True); self.f_sort.setCurrentIndex(0); self.f_sort.blockSignals(False)
        self.search.clear()
        self._filters_changed()

    def _paint_row(self, row: int, g: Game):
        cat = self._category(g)
        text, color = VN_CATEGORY[cat]
        st = self.vn.get(g.key)
        c1, c2 = self.list.item(row, 1), self.list.item(row, 2)
        c1.setText(text)
        c1.setForeground(QBrush(QColor(color)))
        c1.setData(Qt.UserRole, list(VN_CATEGORY).index(cat))
        c1.setData(Qt.UserRole + 1, cat)
        c2.setForeground(QBrush(QColor(theme.TEXT if st and st.matches else theme.MUTED)))
        groups = ""
        if st and st.matches:
            names = []
            for m in st.matches:
                n = m.translation.group_name + ("" if m.translation.free is not False else " ($)")
                if n not in names:
                    names.append(n)
            groups = ", ".join(names)
        warn = [f for f in self.fresh.get(g.key, []) if f.status in ("outdated", "maybe")]
        if groups and warn and all(f.status in ("outdated", "maybe") for f in self.fresh.get(g.key, [])):
            groups = "⚠ " + groups                     # mọi bản đều cũ / có thể cũ
        c2.setText(groups or ("—" if st else ""))
        c2.setTextAlignment(Qt.AlignCenter)
        if warn:
            c2.setForeground(QBrush(QColor(theme.ORANGE if any(f.status == "outdated" for f in warn) else theme.GOLD)))
        c2.setToolTip("\n".join([st.summary() if st else ""] + [f"⚠ {f.title}: {f.reason}" for f in warn]))
        c1.setToolTip(st.summary() if st else "")
        self.grid.update_card(self._card(g))

    def _row_of(self, key: str) -> int:
        for r in range(self.list.rowCount()):
            it = self.list.item(r, 0)
            if it and it.data(Qt.UserRole).key == key:
                return r
        return -1

    def _update_summary(self):
        counts = {k: 0 for k in VN_CATEGORY}
        for g in self.games:
            counts[self._category(g)] += 1
        shown = self.list.rowCount()
        n_active = sum(len(v) for v in self.filter_pop.selected().values())
        self.btn_filter.setText(f"⏷  Lọc  ·  {n_active}" if n_active else "⏷  Lọc")
        self.btn_filter.setProperty("active", bool(n_active))
        self.btn_filter.style().unpolish(self.btn_filter); self.btn_filter.style().polish(self.btn_filter)
        msg = f"Hiện {shown}/{len(self.games) + len(self.owned)} game"
        if self.owned:
            msg += f" ({len(self.owned)} chưa cài)"
        if counts["steam"] or counts["free"]:
            msg += (f"  ·  {counts['steam']} có tiếng Việt trên Steam  ·  {counts['free']} có bản miễn phí  ·  "
                    + (f"{counts['mod']} có bản mod  ·  " if counts["mod"] else "") + f"{counts['none']} chưa có")
        if counts["pending"]:
            msg += f" · đang tra tiếng Việt cho {counts['pending']} game..."
        elif not self.tasks and (self._vn_running or self._news_running or getattr(self, "_mods_all_running", False)):
            msg += "  ·  đang làm mới ở nền…"
        self.vn_summary.setText(msg)

    def current(self) -> Game | None:
        row = self.list.currentRow()
        it = self.list.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _select(self, _row):
        g = self.current()
        if getattr(self, "_running", False):
            # đang chạy việc của một game: giữ nguyên bảng điều khiển của game đó cho tới khi xong
            return
        prev = getattr(self, "_shown_key", None)
        if g and prev == g.key and self.stack.currentIndex() == 1:
            self._show_vn(g)
            return
        self._last_info = None
        self.pipeline = None
        self._plan = None
        if g:
            self.title.setText(g.name)
            self.path.setText("Chưa cài trên máy" if g.source == "owned" else str(g.path))
            self._show_steam(g)
            self._reset_ai()
            self.stack.setCurrentIndex(1)
            fade_in(self.detail, 240)
        else:
            self.stack.setCurrentIndex(0)
        self._shown_key = g.key if g else None
        self._show_vn(g)
        if g:
            self.lookup_mods(g)
        self._refresh_restore(g)
        self._busy(False)

    # ------------------------------------------------------------ chi tiết kiểu Steam
    def _show_steam(self, g: Game):
        root = find_steam_root(self.s.custom_steam_path)
        imgs = library_images(root, g.appid) if g.source in ("steam", "owned") else {}
        self.hero.set_game(g.name, imgs.get("hero") or imgs.get("header"), imgs.get("logo"))
        self.t_play.set(fmt_hours(g.playtime_min) if g.source in ("steam", "owned") else "—")
        self.t_2wk.set(fmt_hours(g.playtime_2wks_min) if g.playtime_2wks_min else "—")
        self.t_last.set(fmt_ago(g.last_played) if g.source in ("steam", "owned") else "—")
        self.t_size.set(fmt_size(g.size_bytes))
        self._show_quick(g)
        self._show_news_for(g)
        user = current_user(root) if root else None
        self._achs = (achievements(root, user, g.appid) or []) if g.source == "steam" else []
        while self.ach_list.count():
            it = self.ach_list.takeAt(0)
            if it.widget():
                it.widget().hide(); it.widget().deleteLater()
        # game không có thành tựu: tin cập nhật nằm ở cột trái để cột này không trống
        col = self.right_col if self._achs else self.left_col
        if col.indexOf(self.news_card) < 0:              # đã ở đúng cột thì giữ nguyên, chèn lại sẽ rơi xuống dưới khoảng co giãn
            col.insertWidget(col.count() - 1, self.news_card)
        if not self._achs:
            self.ach_box.hide()
            return
        self.ach_box.show()
        done = sum(a.unlocked for a in self._achs)
        self.ach_label.setText(f"🏆  Thành tựu: {done}/{len(self._achs)}  ({100 * done // len(self._achs)}%)")
        self.ach_bar.setValue(0)
        self.ach_bar.animate_to(done, len(self._achs))
        recent = [a for a in self._achs if a.unlocked][:3]
        if not recent:
            lb = QLabel("Chưa đạt thành tựu nào."); lb.setObjectName("muted")
            self.ach_list.addWidget(lb)
        for a in recent:
            self.ach_list.addWidget(AchievementRow(a, self.images))
        # vài thành tựu chưa đạt để biết làm gì tiếp; loại ẩn (không có mô tả) xếp sau
        todo = sorted((a for a in self._achs if not a.unlocked), key=lambda a: a.hidden)[:5 - len(recent)]
        if todo and recent:
            lb = QLabel("CHƯA ĐẠT"); lb.setObjectName("sectionTitle"); lb.setContentsMargins(0, 8, 0, 2)
            self.ach_list.addWidget(lb)
        for a in todo:
            self.ach_list.addWidget(AchievementRow(a, self.images))

    def show_achievements(self):
        g = self.current()
        if g and self._achs:
            AchievementsDialog(g.name, self._achs, self.images, self).exec()

    # ------------------------------------------------------------ phần dịch bằng AI
    def _show_ai(self):
        """Nút bên phải dòng tình trạng: "Dịch ngay", hoặc "Cài để dịch" khi chưa cài.
        Game đã có tiếng Việt (Steam hoặc bản miễn phí) thì không cần dịch bằng AI."""
        g = self.current()
        cat = self._category(g) if g else "unknown"
        owned = bool(g and g.source == "owned")
        if self._old_only:                           # đã có tiếng Việt sẵn thì khỏi mời áp dụng lại bản dịch cũ
            self.restore_card.setVisible(cat not in ("steam", "free"))
        self.btn_install.setVisible(owned)
        self.btn_install.setText("Cài game" if cat in ("steam", "free") else "Cài để dịch")
        self.btn_go.setVisible(bool(g) and not owned and not self._translating and cat not in ("steam", "free"))

    def _go_text(self, g: Game | None) -> str:
        return "Dịch lại" if g and self._app_active(g) else "Dịch ngay"

    def _reset_ai(self):
        """Trạng thái gọn: chỉ một nút "Dịch ngay" ("Dịch lại" khi game đang dùng bản dịch của app)."""
        self.btn_go.setText(self._go_text(self.current()))
        for w_ in (self.job_box, self.plan_box, self.btn_cancel):
            w_.hide()
        self.steps.set_state(-1)
        self.bar.animate_to(0, 1); self.bar_text.setText("")
        self._show_ai()

    def _drop_plan(self):
        """Đóng popup (nút Đóng / X) mà chưa dịch: bỏ kết quả quét, về lại nút "Dịch ngay"."""
        self._plan = None
        if self.plan_dlg.scanning:                     # đóng lúc đang quét: bỏ kết quả khi quét xong
            self._scan_dropped = True
            self.plan_dlg.scanning = False
        if self.plan_dlg.isVisible():
            self.plan_dlg.hide()
        self._reset_ai()
        self._idle("", -1)

    def _refresh_restore(self, g: Game | None):
        """Thẻ "Bản dịch của app": chỉ có nút, chi tiết nằm trong chú thích khi rê chuột."""
        if g:                                   # vừa dịch / khôi phục xong: thẻ bìa đổi trạng thái theo
            self._app_tr.pop(g.key, None); was = self._app_on.pop(g.key, None)
            self.grid.update_card(self._card(g))
            if was is not None and was != self._app_active(g):
                self._show_vn(g)
                if self.btn_go.text() in ("Dịch ngay", "Dịch lại"):
                    self.btn_go.setText(self._go_text(g))
        self._old_only = False
        self.btn_go.setToolTip(self.TIP_GO)
        if not g or g.source == "owned":
            self.restore_card.hide()
            return
        if runtime.status(g.path) == "ours":
            self.restore_card.show(); self.btn_restore.show()
            for b in (self.btn_font, self.btn_reapply, self.btn_open_tr):
                b.hide()
            n = len(runtime.read_translations(g.path))
            self.btn_restore.setText("↩  Gỡ chế độ dịch khi chạy")
            self.btn_restore.setToolTip(f"Đang dịch khi chạy ({n:,} câu), không sửa file game.\n"
                                        "Trong game bấm Alt+T để bật/tắt tiếng Việt.")
            return
        self.btn_restore.setText("↩  Khôi phục ngôn ngữ gốc")
        bm = BackupManager(g.key, g.path)
        active, snaps = bm.has_backup(), bm.snapshots()
        self._old_only = not active and bool(snaps)
        self.restore_card.setVisible(active or self._old_only and self._category(g) not in ("steam", "free"))
        self.btn_restore.setVisible(active)
        self.btn_font.setVisible(active)
        self.btn_reapply.setVisible(not active and bool(snaps))
        self.btn_open_tr.setVisible(bool(snaps))
        if active:
            when = max((e.get("time", 0) for e in bm.manifest.get("files", {}).values()), default=0)
            note = freshness.app_translation_note(g.last_updated, when)
            self.btn_restore.setToolTip("Trả file gốc về cho game, dùng khi game lỗi hoặc không mở được.\n"
                                        "Bản dịch vẫn được giữ để áp dụng lại.")
            self.btn_go.setToolTip(f"<p>{note}</p>" if note else self.TIP_GO)
        else:
            d = snaps[0].name[:8] if snaps else ""       # tên thư mục: 20261224-175821
            when = f" ngày {d[6:]}/{d[4:6]}/{d[:4]}" if len(d) == 8 and d.isdigit() else ""
            self.btn_reapply.setToolTip(f"Dùng lại bản dịch{when}, không tốn phí.")

    def _set_badges(self, items: list[tuple[str, str]]):
        while self.badge_row.count():
            it = self.badge_row.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        for text, color in items:
            self.badge_row.addWidget(pill(text, color))
        self.badge_row.addStretch(1)

    def toast(self, text: str, kind: str = "info"):
        Toast(self.centralWidget(), text, kind)

    def make_shortcut(self):
        try:
            p = shortcut.create_desktop_shortcut()
        except Exception as e:
            self.toast(f"Không tạo được lối tắt: {e}", "error")
            self.log(f"Lỗi tạo lối tắt: {e}")
            return
        self.log(f"Đã tạo lối tắt: {p}")
        self.toast("Đã tạo lối tắt GameVietsub ngoài Desktop.", "ok")

    # ------------------------------------------------------------ tiếng Việt có sẵn / bản Việt hóa cộng đồng
    def lookup_vietnamese(self, refresh: bool = False):
        if not self.s.community_lookup:
            return
        if self._vn_running:
            # đang tra dở: tra tiếp ngay sau khi xong (đầy đủ nếu bấm Làm mới, không thì chỉ game vừa có thêm)
            self._vn_again = refresh or getattr(self, "_vn_again", None) or False
            return
        games = [g for g in self.games + self.owned if refresh or g.key not in self.vn]
        if not games:
            return
        self._vn_running = True
        self.badges.pulse(True)
        self.task_start("vn", "Đang tra tiếng Việt cho các game", len(games))
        self._filter()

        def work():
            if not refresh:                              # hiện ngay kết quả lần trước, rồi mới gọi mạng
                try:
                    old = community.cached_statuses(games, community.Catalog.load(offline=True))
                    self.vn_cached.emit(old, *sources.cached_all(games))
                except (RuntimeError, TypeError):
                    return
                except Exception:
                    pass                                 # file đệm hỏng: tra lại từ đầu
            try:
                cat = community.Catalog.load(refresh=refresh, log=lambda m: self.vn_status.emit("", m))
            except Exception as e:
                cat = None
                self.vn_status.emit("", f"Không tải được danh sách bản Việt hóa: {e}")
            stats = {}
            try:
                def status(g):
                    try:
                        return community.status_for(g.name, g.appid, cat)
                    except Exception:
                        return community.VNStatus()

                for i, (g, st) in enumerate(pmap(status, games, workers=6), 1):
                    if st != self.vn.get(g.key):         # giống kết quả đang hiện thì khỏi vẽ lại
                        self.vn_status.emit(g.key, st)
                    self.task_progress.emit("vn", i, len(games))
                    stats[g.key] = st
                n = len(cat.items) if cat else 0
                # độ mới của bản Việt hóa (bản cũ so với bản vá lớn / DLC); làm mới thì đọc lại trang các nhóm
                self.task_progress.emit("vn", 0, 0)
                fresh, changes = self.check_freshness(stats, games, refresh,
                                                      report=lambda d, t: self.task_progress.emit("vn", d, t))
                self.fresh_done.emit(fresh, changes)
                self.vn_done.emit(f"Đã tra tiếng Việt cho {len(games)} game ({n} bản Việt hóa từ "
                                  f"{', '.join(g.name for g in community.GROUPS.values())}).")
            except (RuntimeError, TypeError):
                pass  # cửa sổ đã đóng trong lúc đang tra (tín hiệu không còn)

        threading.Thread(target=work, daemon=True).start()

    def _on_vn_cached(self, statuses: dict, mods: dict, stale: set):
        self.vn.update({k: v for k, v in statuses.items() if k not in self.vn})
        self.mods.update({k: v for k, v in mods.items() if k not in self.mods})
        self._mods_stale |= stale
        if all(g.key in self.vn for g in self.games + self.owned):
            self.task_end("vn")                          # đã có đủ để hiện: phần làm mới chạy êm ở nền
        self._filter()
        cur = self.current()
        if cur:
            self._show_vn(cur)

    def _on_vn_status(self, key: str, st):
        if not key:
            self.log(str(st))
            return
        self.vn[key] = st
        r = self._row_of(key)
        if r >= 0:
            g = self.list.item(r, 0).data(Qt.UserRole)
            self._paint_row(r, g)
        cur = self.current()
        if cur and cur.key == key:
            self._show_vn(cur)
        self._update_summary()

    def _on_vn_done(self, msg: str):
        self._vn_running = False
        again, self._vn_again = getattr(self, "_vn_again", None), None
        if again is not None:
            QTimer.singleShot(0, lambda: self.lookup_vietnamese(refresh=again))
        self.badges.pulse(False)
        self.task_end("vn")
        self.log(msg)
        self._filter()
        self.lookup_all_mods()

    def _show_vn(self, g: Game | None):
        if not g:
            self.vn_box.setText("")
            self._show_versions([])
            return
        badges = []
        if g.source == "manual":
            badges.append(("Thêm tay", theme.GRAY))
        elif g.source == "owned":
            badges.append(("Chưa cài", theme.GRAY))
        elif not g.installed:
            badges.append(("Đang tải/cập nhật", theme.ORANGE))
        st = self.vn.get(g.key)
        big = "font-size:12.5pt; font-weight:700"
        by_app = f"<span style='color:{theme.GREEN}; {big}'>✓ Dịch AI bằng app</span>" if self._app_active(g) else ""
        if st is None and by_app:
            self._set_badges(badges)
            self.vn_box.setText(by_app)
            self._show_versions([])
            return
        if st is None:
            self._set_badges(badges)
            self.vn_box.setText(f"<span style='color:{theme.MUTED}'>"
                                + ("Đang tra tiếng Việt trên Steam và danh sách của các nhóm..." if self._vn_running
                                   else "Chưa tra tình trạng tiếng Việt (bật trong Cài đặt).") + "</span>")
            self._show_versions([])
            return
        self._set_badges(badges)
        self._show_ai()
        text, color = VN_CATEGORY[st.category]
        cat = st.category
        if cat == "steam":
            lines = [f"<span style='color:{color}; {big}'>✓ Đã có sẵn tiếng Việt trên Steam</span>"]
        elif cat == "free":
            lines = [f"<span style='color:{color}; {big}'>✓ Đã có bản Việt hóa miễn phí</span>"]
        elif cat == "paid":
            lines = [f"<span style='color:{color}; {big}'>Chỉ có bản Việt hóa trả phí</span>"]
        elif cat == "none":
            lines = [f"<span style='color:{theme.GOLD}; {big}'>Chưa có bản Việt hóa</span>"]
        else:
            lines = [f"<span style='color:{theme.MUTED}'>Chưa rõ game đã có tiếng Việt hay chưa.</span>"]
        mods = self.mods.get(g.key, [])
        if cat not in ("steam", "free") and mods:
            full = sum(1 for m in mods if m.full_game)
            if full:
                lines = [f"<span style='color:{theme.ACCENT_2}; {big}'>✓ Có bản Việt hóa dạng mod</span>"]
        elif cat not in ("steam", "free") and g.key in self._mods_busy:
            lines.append(f"<span style='color:{theme.MUTED}'>Đang tìm bản mod trên Nexus Mods, Steam Workshop…</span>")
        if by_app and cat not in ("steam", "free"):
            lines = [by_app]
        rows = self._version_rows(g) if cat != "steam" else []
        if mods and cat != "steam":
            sites = ", ".join(dict.fromkeys(m.site_name for m in mods))
            lines.append(f"<a href='mods' style='color:{theme.ACCENT_HOVER}'>Xem {len(mods)} bản mod trên {sites} ›</a>")
        self.vn_box.setText("<br>".join(lines))
        self._show_versions(rows)

    def _version_rows(self, g: Game) -> list[tuple]:
        """Các bản Việt hóa có sẵn (tối đa 5), bản còn theo kịp game và miễn phí xếp trước."""
        fresh = {f.url: f for f in self.fresh.get(g.key, [])}
        states = {"ok": ("✓ Theo kịp bản game", theme.GREEN), "maybe": ("⚠ Có thể đã cũ", theme.GOLD),
                  "outdated": ("⚠ Đã cũ", theme.ORANGE)}
        order = {"ok": 0, "unknown": 1, "maybe": 2, "outdated": 3}
        date = lambda ts: f"cập nhật {freshness.fmt_date(ts)}" if ts else ""
        out = []
        st = self.vn.get(g.key)
        for m in st.matches if st else []:
            t, f = m.translation, fresh.get(m.translation.url)
            tag = ("Miễn phí", theme.GREEN) if t.free else ("VIP", theme.ORANGE) if t.free is False else None
            note = f.reason[:1].upper() + f.reason[1:] + "." if f and f.status in ("maybe", "outdated") else ""
            if not m.exact:
                note = f"Tên trên trang: {t.title}. Kiểm tra đúng phiên bản game trước khi tải. {note}".strip()
            out.append((order.get(f.status if f else "unknown", 1), t.free is False,
                        (t.group_name, tag, date((f and f.updated) or t.updated), states.get(f.status) if f else None,
                         note, t.url)))
        for m in sorted((m for m in self.mods.get(g.key, []) if m.full_game), key=lambda m: -m.popularity)[:2]:
            f = fresh.get(m.url)
            meta = "  ·  ".join(x for x in (date(m.updated), m.popularity_text) if x)
            note = f.reason[:1].upper() + f.reason[1:] + "." if f and f.status in ("maybe", "outdated") else ""
            out.append((order.get(f.status if f else "unknown", 1), False,
                        (m.title, (m.site_name, theme.BLUE), meta, states.get(f.status) if f else None, note, m.url)))
        out.sort(key=lambda x: x[:2])
        return [r for _, _, r in out[:5]]

    def _show_versions(self, rows: list[tuple]):
        if rows == self._vs_shown:                       # không đổi thì khỏi vẽ lại
            return
        self._vs_shown = rows
        while self.vs_list.count():
            w = self.vs_list.takeAt(0).widget()
            if w:
                w.hide(); w.deleteLater()
        for r in rows:
            row = VietsubRow(*r)
            row.open_url.connect(self._open_web)
            self.vs_list.addWidget(row)
        self.vs_box.setVisible(bool(rows))
        if rows:
            fade_in(self.vs_box, 220)

    def _open_web(self, url: str):
        """Mở trang của nhóm / mod trong trình duyệt. App không tự tải bản dịch."""
        if url.startswith(("https://", "http://")):
            QDesktopServices.openUrl(QUrl(url))

    # ------------------------------------------------------------ thao tác nhanh
    def _build_quick_card(self) -> QFrame:
        self.quick_card = QFrame(); self.quick_card.setObjectName("card")
        lay = QVBoxLayout(self.quick_card); lay.setContentsMargins(18, 12, 18, 14); lay.setSpacing(10)
        t = QLabel("THAO TÁC NHANH"); t.setObjectName("sectionTitle"); lay.addWidget(t)
        grid = QGridLayout(); grid.setSpacing(8)
        self.quick = {}
        for i, (key, icon, text, tip, fn) in enumerate((
                ("play", "play", "Chơi", "Mở game qua Steam", self.play_game),
                ("folder", "folder", "Thư mục game", "Mở thư mục cài game để chép file Việt hóa", self.open_game_folder),
                ("check", "shield", "Kiểm tra file", "Quét virus file Việt hóa đã tải trước khi chạy", self.check_file),
                ("helper", "gamepad", "Trợ lý game", "Hỏi đáp khi bị kẹt trong game", self.open_helper))):
            b = QPushButton(line_icon(icon), "  " + text); b.setToolTip(tip); b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            grid.addWidget(b, i // 2, i % 2); self.quick[key] = b
        lay.addLayout(grid)
        return self.quick_card

    def _show_quick(self, g: Game):
        self.quick_card.setVisible(g.source == "manual" or (g.source != "owned" and g.installed))
        self.quick["play"].setEnabled(bool(g.appid))
        self.quick["play"].setToolTip("Mở game qua Steam" if g.appid else "Game thêm tay: hãy mở từ thư mục game")

    def play_game(self):
        g = self.current()
        if not g or not g.appid:
            return
        if getattr(self, "_running", False):
            self.toast("App đang xử lý game. Xong việc này rồi hãy mở game.", "warn")
            return
        QDesktopServices.openUrl(QUrl(f"steam://rungameid/{g.appid}"))
        self.toast(f"Đang mở {g.name} qua Steam…", "info")

    def open_game_folder(self):
        g = self.current()
        if g and Path(g.path).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(g.path)))
        elif g:
            self.toast("Không tìm thấy thư mục game.", "error")

    # ------------------------------------------------------------ làm mới toàn bộ + kiểm tra bản Việt hóa cũ
    def refresh_all(self):
        """Nút "Làm mới": đọc lại thư viện, tin tức, và quét lại mọi nguồn Việt hóa (bản mới / bản đã cũ)."""
        self.load_games(refresh=True)            # gồm tra lại tiếng Việt (refresh) + kiểm tra bản cũ

    def check_freshness(self, stats: dict, games: list, refresh: bool, report=lambda d, t: None):
        """Chạy ở luồng nền sau khi tra tình trạng tiếng Việt. refresh: tải lại trang các nhóm và tìm lại bản mod."""
        fresh, changes = {}, []
        known = freshness.load_known()
        todo = [g for g in games if g.key in stats and (stats[g.key].matches or self.mods.get(g.key)
                                                       or (refresh and stats[g.key].category != "steam"))]
        log = lambda m: self.vn_status.emit("", m)
        infos = freshness.page_infos(list({m.translation.url: m.translation for g in todo
                                           for m in stats[g.key].matches}.values()), refresh=refresh, log=log)

        def gather(g):
            mods = self.mods.get(g.key, [])
            if refresh and stats[g.key].category != "steam":
                try:
                    got, err = sources.find_sources(g.name, g.appid, refresh=True)
                    if got or not err:
                        mods = got
                        self.mods_found.emit(g.key, mods)
                except Exception:
                    pass
            return mods, steam_news.news_for(g.appid, count=10) if g.appid else []

        for i, (g, (mods, nw)) in enumerate(pmap(gather, todo, workers=3 if refresh else 6), 1):
            fr = freshness.assess_game(stats[g.key].matches, mods, infos, nw)
            fresh[g.key] = fr
            changes += freshness.diff_known(g.key, g.name, fr, known, deep=refresh)
            report(i, len(todo))
        freshness.save_known(known)
        return fresh, changes

    def _on_fresh(self, fresh, changes):
        self.fresh.update(fresh)
        now = int(time.time())
        for c in changes:
            title, desc = freshness.change_text(c)
            self.vh_notifs.append(steam_news.NewsItem(appid=f"vh:{c.key}", gid=c.url, title=title, url=c.url,
                                                      date=max(now, int(c.date)), summary=desc,
                                                      tags=["vietsub"], game=c.game))
        for r in range(self.list.rowCount()):
            self._paint_row(r, self.list.item(r, 0).data(Qt.UserRole))
        cur = self.current()
        if cur:
            self._show_vn(cur)
        self._update_bell()
        old = sum(1 for fr in fresh.values() if fr and all(f.status in ("outdated", "maybe") for f in fr))
        if changes:
            games = list(dict.fromkeys(c.game for c in changes))
            self.toast(f"🔔 Bản Việt hóa có thay đổi: {', '.join(games[:3])}" + (" ..." if len(games) > 3 else ""),
                       "info")
        elif old:
            self.log(f"{old} game có bản Việt hóa đã cũ / có thể đã cũ so với bản game mới.")

    # ------------------------------------------------------------ bản Việt hóa dạng mod
    def lookup_mods(self, g: Game, refresh: bool = False):
        if not self.s.community_lookup or g.key in self._mods_busy:
            return
        if g.key in self.mods and g.key not in self._mods_stale and not refresh:
            return
        self._mods_busy.add(g.key)
        self._show_vn(g)

        def work():
            try:
                items, _err = sources.find_sources(g.name, g.appid, refresh=refresh)
            except Exception:
                items = []
            try:
                self.mods_found.emit(g.key, items)
            except (RuntimeError, TypeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def lookup_all_mods(self, refresh: bool = False):
        """Tìm bản mod Việt hóa cho mọi game chưa có tiếng Việt (chạy nền, mỗi lúc chỉ 3 game để không dồn yêu cầu
        tới các trang; trang báo quá nhiều yêu cầu thì dừng, lần mở app sau tìm tiếp), để danh sách hiện ngay "Có bản Việt hóa dạng mod" mà không cần bấm vào từng game."""
        if not self.s.community_lookup or getattr(self, "_mods_all_running", False):
            return
        games = [g for g in self.games + self.owned
                 if (refresh or g.key not in self.mods or g.key in self._mods_stale) and g.key not in self._mods_busy
                 and self._category(g) in ("none", "unknown", "paid")]
        if not games:
            return
        self._mods_all_running = True
        for g in games:
            self._mods_busy.add(g.key)
        games.sort(key=lambda g: g.key in self.mods)     # game chưa tra lần nào trước
        missing = sum(g.key not in self.mods for g in games)
        if missing or refresh:                           # chỉ làm mới kết quả cũ thì chạy êm ở nền
            self.task_start("mods", "Đang tìm bản mod Việt hóa cho các game", missing or len(games))

        def work():
            def find(g):
                try:
                    return sources.find_sources(g.name, g.appid, refresh=refresh)
                except Exception as e:
                    return [], {"": str(e)}

            try:
                for i, (g, (items, err)) in enumerate(pmap(find, games, workers=3), 1):
                    if items or not err:
                        self.mods_found.emit(g.key, items)
                    if missing and not refresh and i == missing:
                        self.mods_shown.emit()           # phần còn lại chỉ là làm mới
                    self.task_progress.emit("mods", i, len(games) if refresh else missing or len(games))
                    if any("429" in e for e in err.values()):
                        self.vn_status.emit("", "Trang mod đang giới hạn số lần tra, phần còn lại sẽ tìm ở lần mở sau.")
                        break
                self.mods_all_done.emit()
            except (RuntimeError, TypeError):
                pass  # cửa sổ đã đóng

        threading.Thread(target=work, daemon=True).start()

    def _on_mods_all_done(self):
        self._mods_all_running = False
        self._mods_busy.clear()
        self.task_end("mods")
        self._filter()
        if self.current():
            self._show_vn(self.current())

    def _on_mods(self, key: str, items):
        self._mods_busy.discard(key); self._mods_stale.discard(key)
        self.mods[key] = items
        r = self._row_of(key)
        if r >= 0:
            self._paint_row(r, self.list.item(r, 0).data(Qt.UserRole))
        cur = self.current()
        if cur and cur.key == key:
            self._show_vn(cur)
            if self.plan_dlg.isVisible():
                self.plan_dlg.set_sources(items)
        self._update_summary()

    def show_mods(self, _link: str = ""):
        g = self.current()
        if g and self.mods.get(g.key):
            SourcesDialog(g.name, self.mods[g.key], self).exec()

    # ------------------------------------------------------------ tiến trình chung (thanh 0 - 100% ở trên cùng)
    def task_start(self, tid: str, label: str, total: int = 0):
        self.tasks[tid] = [0, max(total, 0), label]
        self._render_tasks()

    def task_set(self, tid: str, done: int, total: int):
        t = self.tasks.get(tid)
        if t is None:
            return
        t[0], t[1] = done, total
        self._render_tasks()

    def task_end(self, tid: str):
        t = self.tasks.pop(tid, None)
        if t is None:
            return
        if self.tasks:
            self._render_tasks()
        else:
            self.progress.finish(f"Xong: {t[2].rstrip('.').lower()}")

    def _render_tasks(self):
        if not self.tasks:
            return
        done = sum(min(t[0], t[1]) / t[1] if t[1] else 0.0 for t in self.tasks.values())
        frac = done / len(self.tasks)
        label = list(self.tasks.values())[-1][2]
        if len(self.tasks) > 1:
            label += f"  (+{len(self.tasks) - 1} việc)"
        self.progress.update_state(label, max(frac, 0.03))

    # ------------------------------------------------------------ tin cập nhật / thông báo
    def _show_news_for(self, g: Game):
        while self.news_list.count():
            it = self.news_list.takeAt(0)
            if it.widget():
                it.widget().hide(); it.widget().deleteLater()
        lines = []
        if g.update_pending:
            lines.append(f"<span style='color:{theme.GOLD}; font-weight:700'>⬇ Steam có bản cập nhật mới cho game "
                         "này, chưa tải xong.</span>")
        if g.last_updated:
            lines.append(f"<span style='color:{theme.MUTED}'>Bản cài trên máy được cập nhật lần cuối: "
                         f"{fmt_ago(g.last_updated).replace('Chưa chơi', '—')}</span>")
        self.update_line.setText("<br>".join(lines))
        self.update_line.setVisible(bool(lines))
        self.news_card.setVisible(bool(g.appid))
        if not g.appid:
            return
        lb = QLabel("Đang tải tin cập nhật..."); lb.setObjectName("muted")
        self.news_list.addWidget(lb)
        appid = g.appid

        def work():
            try:
                self.news_loaded.emit(appid, steam_news.news_for(appid))
            except (RuntimeError, TypeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_news_loaded(self, appid: str, items):
        g = self.current()
        if not g or g.appid != appid:
            return
        while self.news_list.count():
            it = self.news_list.takeAt(0)
            if it.widget():
                it.widget().hide(); it.widget().deleteLater()
        if not items:
            lb = QLabel("Chưa có tin cập nhật nào (hoặc không tải được tin từ Steam)."); lb.setObjectName("muted")
            self.news_list.addWidget(lb)
            return
        for n in items[:3]:
            row = NewsRow(n, self.seen.is_new(n))
            row.clicked.connect(lambda item: QDesktopServices.openUrl(QUrl(item.url)))
            self.news_list.addWidget(row)
        # đã xem tin của game này: bỏ khỏi số thông báo mới
        if any(self.seen.is_new(n) for n in items):
            self.seen.mark_seen(appid, max(n.date for n in items))
            self._update_bell()

    def _open_steam_news(self):
        g = self.current()
        if g and g.appid:
            QDesktopServices.openUrl(QUrl(f"https://store.steampowered.com/news/app/{g.appid}"))

    def refresh_library_news(self, refresh: bool = False):
        if self._news_running:
            return
        games = [g for g in self.games if g.appid]
        if not games:
            return
        self._news_running = True
        self.task_start("news", "Đang tải tin cập nhật của các game", len(games))

        def work():
            try:
                if not refresh and not self.lib_news:    # hiện ngay tin lần trước, rồi mới tải tin mới
                    self.lib_news_cached.emit(steam_news.cached_library_news(games))
                items = steam_news.library_news(games, refresh=refresh,
                                                progress=lambda d, t: self.task_progress.emit("news", d, t))
                self.lib_news_done.emit(items)
            except (RuntimeError, TypeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_cached_news(self, items):
        self.lib_news = items
        if items:
            self.task_end("news")
        self._update_bell()

    def _on_lib_news(self, items):
        self._news_running = False
        self.lib_news = items
        self.task_end("news")
        self._update_bell()
        self._update_summary()
        n = self._new_count()
        if n:
            games = list(dict.fromkeys(i.game for i in items if self.seen.is_new(i)))
            self.toast(f"🔔 {n} tin cập nhật mới: {', '.join(games[:3])}" + (" ..." if len(games) > 3 else ""), "info")

    def _sale_notifs(self) -> list:
        out = []
        for w in self.wish:
            if not w.on_sale:
                continue
            low = f" · giảm thấp nhất {w.low_fmt} (-{w.low_pct}%)" if w.low_pct else ""
            end = (f" · đến {time.strftime('%d/%m', time.localtime(w.discount_end))}" if w.discount_end else "")
            out.append(steam_news.NewsItem(
                appid=f"sale:{w.appid}", gid=w.appid, title=f"Đang giảm {w.discount}%: {w.final_fmt}",
                url=w.store_url, date=w.sale_since or int(time.time()),
                summary=f"Giá gốc {w.original_fmt}{low}{end}.", tags=["sale"], game=w.name))
        return out

    def _all_notifs(self) -> list:
        return sorted(self._sale_notifs() + self.lib_news + self.vh_notifs, key=lambda n: -n.date)

    def _new_count(self) -> int:
        return sum(1 for i in self._all_notifs() if self.seen.is_new(i))

    # ------------------------------------------------------------ thanh trên cùng vừa màn hình nhỏ
    def fit_header(self, width: int | None = None):
        """Màn hình hẹp (laptop phóng to 150%...): bỏ tên app, tên tài khoản và thu hẹp menu để không tràn."""
        on = (width or self.width()) < 1200
        if on == getattr(self, "_hdr_compact", None):
            return
        self._hdr_compact = on
        self.app_name.setVisible(not on)
        self.nav.set_compact(on)
        self.profile.set_compact(on)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "profile"):
            self.fit_header(ev.size().width())

    def showEvent(self, ev):
        super().showEvent(ev)
        if not getattr(self, "_framed", False):
            self._framed = True
            self.apply_native_frame()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.WindowStateChange and hasattr(self, "btn_max"):
            self.btn_max.set_icon("restore" if self.isMaximized() else "max")
            self.btn_max.setToolTip("Thu lại" if self.isMaximized() else "Phóng to")

    def _update_bell(self):
        n = self._new_count()
        self.btn_bell.setText(f"🔔  Thông báo  {n}" if n else "🔔  Thông báo")     # cho trình đọc màn hình
        self.btn_bell.set_count(n)
        if self.notif.isVisible():
            self.notif.set_items(self._all_notifs(), self.seen.is_new, self._news_running or self._wish_running)

    def show_notifications(self):
        self.notif.set_items(self._all_notifs(), self.seen.is_new, self._news_running or self._wish_running)
        pos = self.btn_bell.mapToGlobal(self.btn_bell.rect().bottomRight())
        self.notif.move(pos.x() - self.notif.width(), pos.y() + 6)
        self.notif.show()

    def _open_news_item(self, item):
        """Bấm một thông báo: mở game đó (trong thư viện, hoặc trong wishlist nếu là tin giảm giá)."""
        self.seen.mark_seen(item.appid, item.date)
        if "vietsub" in item.tags:                      # thông báo bản Việt hóa: mở game đó
            self.tab_lib.setChecked(True); self._switch_tab(0)
            key = item.appid.split(":", 1)[1]
            r = self._row_of(key)
            if r < 0:
                self._reset_filters()
                r = self._row_of(key)
            if r >= 0:
                self.open_game(r)
        elif "sale" in item.tags:
            self.tab_wish.setChecked(True); self._switch_tab(1)
            for r in range(self.wlist.rowCount()):
                if self.wlist.item(r, 0).data(Qt.UserRole).appid == item.gid:
                    self.wlist.selectRow(r); self.wlist.scrollToItem(self.wlist.item(r, 0))
                    break
        else:
            self.tab_lib.setChecked(True); self._switch_tab(0)
            r = self._row_of(item.appid)
            if r < 0:
                self._reset_filters()
                r = self._row_of(item.appid)
            if r >= 0:
                self.open_game(r)
        self._update_bell()

    def _mark_all_news(self):
        self.seen.mark_all(self._all_notifs())
        self._update_bell()

    # ------------------------------------------------------------ wishlist Steam
    def _build_wish_page(self) -> QWidget:
        page = QWidget(); outer = QHBoxLayout(page); outer.setContentsMargins(36, 18, 22, 16); outer.setSpacing(16)
        lay = QVBoxLayout(); lay.setSpacing(10)
        right = QWidget(); right.setMinimumWidth(505)
        self.wish_slot = QVBoxLayout(right); self.wish_slot.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(lay, 5); outer.addWidget(right, 3)
        lay.addWidget(SectionTitle("Wishlist"))
        top = QHBoxLayout()
        self.wish_info = QLabel(""); self.wish_info.setObjectName("muted"); self.wish_info.setWordWrap(True)
        self.btn_wish_reload = QPushButton("⟳  Kiểm tra giá"); self.btn_wish_reload.setObjectName("ghost")
        self.btn_wish_reload.setCursor(Qt.PointingHandCursor)
        self.btn_wish_reload.clicked.connect(lambda: self.refresh_wishlist(force=True))
        top.addWidget(self.wish_info, 1); top.addStretch(0); top.addWidget(self.btn_wish_reload, 0, Qt.AlignRight)
        sp = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        sp.setRetainSizeWhenHidden(True)          # ẩn dòng ghi chú thì nút "Kiểm tra giá" vẫn nằm bên phải
        self.wish_info.setSizePolicy(sp)
        lay.addLayout(top)
        t = GameTable(0, 5)
        t.setHorizontalHeaderLabels(["Game", "Giảm", "Giá hiện tại", "Giảm thấp nhất", "Hết giảm"])
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setWordWrap(False); t.setShowGrid(True); t.setFocusPolicy(Qt.NoFocus)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, wd in ((1, 70), (2, 125), (3, 160), (4, 90)):
            hh.setSectionResizeMode(c, QHeaderView.Fixed); t.setColumnWidth(c, wd)
        hh.setDefaultAlignment(Qt.AlignCenter); hh.setHighlightSections(False)
        vh = t.verticalHeader()
        vh.setVisible(True); vh.setDefaultAlignment(Qt.AlignCenter); vh.setFixedWidth(46)
        vh.setSectionResizeMode(QHeaderView.Fixed); vh.setDefaultSectionSize(44)
        t.setItemDelegate(RowDelegate(t))
        t.set_corner_text("STT")
        t.itemSelectionChanged.connect(self._select_wish)
        self.wlist = t
        lay.addWidget(t, 1)
        return page

    def _switch_tab(self, i: int):
        self._go(i)
        if i == 1:
            self.wish_slot.addWidget(self.stack)
            self._select_wish()

    def refresh_wishlist(self, force: bool = False):
        if self._wish_running:
            return
        root = find_steam_root(self.s.custom_steam_path)
        user = current_user(root) if root else None
        if not user or not user.steamid64:
            self._wish_error = "Không tìm thấy tài khoản Steam trên máy."
            self._render_wish()
            return
        self._wish_running = True
        sid = user.steamid64
        if not self.wish:                                # hiện ngay giá lần trước trong lúc kiểm tra giá mới
            self.wish = steam_wishlist.cached_items(sid)
            if self.wish:
                self._render_wish(); self._update_bell()
        if force or not self.wish:
            self.task_start("wish", "Đang kiểm tra giá trong wishlist", 0)

        def work():
            try:
                items, alerts = steam_wishlist.load_wishlist(
                    sid, history=self.prices, progress=lambda d, t: self.task_progress.emit("wish", d, t))
                steam_wishlist.save_items(sid, items)
                self.wish_done.emit(items, alerts, "")
            except (RuntimeError, TypeError):
                pass
            except Exception as e:
                try:
                    self.wish_done.emit([], [], str(e))
                except (RuntimeError, TypeError):
                    pass

        threading.Thread(target=work, daemon=True).start()

    def _on_wishlist(self, items, alerts, error: str):
        self._wish_running = False
        self.task_end("wish")
        self._wish_error = error
        if not error:
            self.wish = items
        self._render_wish()
        self._update_bell()
        if alerts:
            names = ", ".join(f"{a.name} -{a.discount}%" for a in alerts[:3])
            self.toast(f"🏷 {len(alerts)} game trong wishlist đang giảm giá: {names}"
                       + (" ..." if len(alerts) > 3 else ""), "ok")

    def _render_wish(self):
        # chỉ hiện dòng chữ khi có vấn đề (lỗi mạng, wishlist riêng tư)
        if self._wish_error:
            self.wish_info.setText("Không tải được wishlist, kiểm tra kết nối mạng rồi bấm “Kiểm tra giá”.")
        elif not self.wish:
            self.wish_info.setText("Wishlist trống hoặc đang để riêng tư (hồ sơ Steam → Quyền riêng tư → "
                                   "Chi tiết game: Công khai).")
        else:
            self.wish_info.setText("")
        self.wish_info.setVisible(bool(self.wish_info.text()))
        keep = self._current_wish()
        t = self.wlist
        t.blockSignals(True)
        t.setRowCount(0)
        bold = QFont(t.font()); bold.setBold(True); bold.setPointSizeF(10.5)
        for w in self.wish:
            r = t.rowCount(); t.insertRow(r)
            name = QTableWidgetItem(w.name or f"App {w.appid}"); name.setData(Qt.UserRole, w)
            pct = QTableWidgetItem(f"-{w.discount}%" if w.on_sale else "—")
            if w.on_sale:
                pct.setForeground(QBrush(QColor(theme.GREEN))); pct.setFont(bold)
            price = QTableWidgetItem("Sắp phát hành" if w.coming_soon and not w.final
                                     else "Miễn phí" if w.is_free else (w.final_fmt or "—"))
            price.setFont(bold)
            if w.on_sale:
                price.setForeground(QBrush(QColor(theme.GREEN)))
                price.setToolTip(f"Giá gốc {w.original_fmt}")
            low = QTableWidgetItem(f"{w.low_fmt}  (-{w.low_pct}%)" if w.low_pct else "—")
            if w.low_pct:
                low.setForeground(QBrush(QColor(theme.GREEN if w.at_lowest else theme.GOLD)))
            end = QTableWidgetItem(time.strftime("%d/%m", time.localtime(w.discount_end))
                                   if w.on_sale and w.discount_end else "—")
            for c, it in enumerate((name, pct, price, low, end)):
                if c:
                    it.setTextAlignment(Qt.AlignCenter)
                t.setItem(r, c, it)
            if keep and keep.appid == w.appid:
                t.selectRow(r)
        t.blockSignals(False)
        if self.left_stack.currentIndex() == 1:
            self._select_wish()

    def _current_wish(self):
        r = self.wlist.currentRow()
        it = self.wlist.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _select_wish(self):
        if self.left_stack.currentIndex() != 1:
            return
        w = self._current_wish()
        if not w:
            self.stack.setCurrentIndex(0)
            return
        self.wish_detail.set_item(w, self.prices.first_seen())
        if self.stack.currentIndex() != 2:
            self.stack.setCurrentIndex(2)
        fade_in(self.wish_detail, 220)
        sale = f"sale:{w.appid}"
        if w.on_sale and self.seen.is_new(steam_news.NewsItem(sale, w.appid, "", "", w.sale_since or 0)):
            self.seen.mark_seen(sale, w.sale_since)
            self._update_bell()

    def check_file(self):
        """Mở hộp kiểm tra file: dán đường dẫn (hoặc kéo thả file) rồi quét."""
        from gui.checkfile import CheckFileDialog
        dlg = CheckFileDialog(self.s.virustotal_api_key, self)
        dlg.finished_scan.connect(lambda rep, err: rep and self.log(
            f"Kiểm tra {rep.path.name}: {safety.LEVEL_TEXT[rep.level]}"))
        dlg.exec()

    def add_manual(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục cài game")
        if not d:
            return
        name, ok = QInputDialog.getText(self, "Tên game", "Tên game:", text=Path(d).name)
        if ok and name:
            self.s.manual_games.append({"name": name, "path": d})
            save_settings(self.s)
            self.load_games()

    def open_settings(self):
        dlg = SettingsDialog(self.s, self)
        if dlg.exec():
            dlg.apply()
            save_settings(self.s)
            self.log("Đã lưu cài đặt.")
            self.toast("Đã lưu cài đặt.", "ok")
            if self.overlay:
                self.overlay.helper = None             # đổi model / key: tạo lại khi hỏi lần sau
            self._setup_hotkey()
            self.load_games()

    # ------------------------------------------------------------ trợ lý chơi game (cửa sổ nổi trên game)
    def _get_overlay(self):
        if self.overlay is None:
            from gui.overlay import HelperOverlay
            self.overlay = HelperOverlay(self.s, games=lambda: self.games)
        return self.overlay

    def open_helper(self):
        ov = self._get_overlay()
        ov.summon(from_hotkey=False)

    def _setup_hotkey(self):
        from gui.overlay import GlobalHotkey
        if self.hotkey is None:
            self.hotkey = GlobalHotkey()
            self.hotkey.activated.connect(lambda: self._get_overlay().toggle())
            # Ctrl+Shift+T: dịch ngay chữ trên màn hình game
            self.hotkey_tr = GlobalHotkey(vk=ord("T"), hid=0xB18)
            self.hotkey_tr.activated.connect(lambda: self._get_overlay().summon_translate())
        for hk, name in ((self.hotkey, "Ctrl+Shift+G"), (self.hotkey_tr, "Ctrl+Shift+T")):
            if self.s.helper_hotkey:
                if not hk.register():
                    self.log(f"Không đăng ký được phím tắt {name} (có thể app khác đang dùng).")
            else:
                hk.unregister()

    # ------------------------------------------------------------ chạy nền
    def log(self, msg: str):
        """Ghi nhật ký kỹ thuật ra file (không hiện trên giao diện); lỗi quan trọng đã có thông báo riêng."""
        self._log_lines.append(msg)
        del self._log_lines[:-2000]
        try:
            p = data_dir() / "logs" / "app.log"
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
        except OSError:
            pass

    def _busy(self, busy: bool):
        cur = self.current()
        has = cur is not None and cur.source != "owned"
        for b in (self.btn_go, self.btn_start, self.btn_gloss, self.btn_drop, self.btn_compare, self.btn_restore, self.btn_reapply,
                  self.btn_font):
            b.setEnabled(has and not busy)
        self.font_picker.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

    def _run(self, fn, on_done, label: str = "Đang xử lý...", step: int = -1):
        """Chạy `fn` ở luồng nền. `step`: bước đang chạy trên thanh các bước (-1: không đổi)."""
        self._running = True
        self._busy(True)
        self.task_start("job", label.rstrip("."), 0)
        self.bar.busy(True)
        self.bar_text.setText(label)
        if step >= 0:
            self.steps.set_state(step - 1, step)
        th = QThread(self)
        wk = Worker(fn)
        wk.moveToThread(th)

        def progress(d, t):
            if self.bar.maximum() == 0:
                self.bar.busy(False)
            self.bar.animate_to(d, t)
            self.bar_text.setText(f"{label} {d}/{t}")
            self.task_set("job", d, t)
            if self.plan_dlg.scanning:
                self.plan_dlg.set_progress(d, t, ("Đang quét file chữ…", "Đang tính chi phí…", "Đang đọc font của "
                                                  "game…", "Xong")[min(d, 3)])

        def finish():
            self._running = False
            self.task_end("job")
            self.bar.busy(False)
            self._busy(False)
            self.btn_cancel.hide()
            self._translating = False
            self._show_ai()

        def ok(r):
            finish()
            on_done(r)          # on_done có thể mở việc nền tiếp theo (vd. xác nhận rồi dịch)

        def fail(e):
            finish()
            if step >= 0:
                self.steps.set_state(step - 1)
            self.bar_text.setText("Có lỗi: " + e.splitlines()[0][:200])
            self.log("Lỗi: " + e)
            self.toast("Có lỗi: " + e.splitlines()[0][:160], "error")
            if self.plan_dlg.scanning:                 # lỗi lúc quét: báo ngay trong popup
                self.plan_dlg.show_empty("⚠ Có lỗi khi quét game: " + e.splitlines()[0][:300])
                self._reset_ai()
                return
            QMessageBox.warning(self, "Lỗi", e[:800])

        relay = _Relay(self, progress, ok, fail, self.log)
        wk.log.connect(relay.log)
        wk.progress.connect(relay.progress)
        wk.done.connect(relay.ok)
        wk.failed.connect(relay.fail)
        th.finished.connect(relay.deleteLater)
        for sig in (wk.done, wk.failed):
            sig.connect(th.quit)
        th.started.connect(wk.run)
        th.finished.connect(wk.deleteLater)
        th.finished.connect(th.deleteLater)
        self._thread, self._worker = th, wk
        th.start()

    def _idle(self, text: str = "", done_step: int = -1):
        self.steps.set_state(done_step)
        self.bar_text.setText(text)

    def _make_pipeline(self, wk, g: Game) -> Pipeline:
        genres = desc = ""
        if self.s.fetch_steam_genre and g.appid:
            info = fetch_store_info(g.appid)
            genres, desc = ", ".join(info.get("genres", [])), info.get("short_description", "")
            if genres:
                wk.log.emit(f"Thể loại trên Steam: {genres}")
        return Pipeline(g.name, g.path, g.key, self.s, log=wk.log.emit,
                        progress=lambda d, t: wk.progress.emit(d, t), genres=genres, description=desc)

    # ------------------------------------------------------------ hành động
    def start(self):
        """Bấm "Dịch ngay": quét game, tính chi phí, đọc font để xem trước. Chưa tốn phí."""
        g = self.current()
        if not g:
            return
        self.plan_box.hide()
        self._scan_dropped = False
        self.plan_dlg.set_sources(self.mods.get(g.key, []))
        self.plan_dlg.begin_scan(g.name)          # popup hiện ngay, tiến trình quét nằm trong popup

        def job(wk):
            pl = self._make_pipeline(wk, g)
            info, units = pl.scan()
            wk.progress.emit(1, 3)
            plan = pl.plan(info, units)
            wk.progress.emit(2, 3)
            fonts = pl.game_fonts(info)
            wk.progress.emit(3, 3)
            return pl, plan, fonts

        self._run(job, self._show_plan, "Đang quét game và tính chi phí...", step=0)

    def _show_plan(self, r):
        pl, plan, fonts = r
        g = self.current()
        if getattr(self, "_scan_dropped", False):     # đã bấm Đóng trong lúc quét: bỏ kết quả
            self._scan_dropped = False
            self._reset_ai()
            return
        self.pipeline, self._last_info, self._plan, self._game_fonts = pl, plan.info, plan, fonts
        e = plan.estimate
        units = plan.units
        nfiles = len({u.file for u in units})
        badges = [(plan.info.engine, theme.GOLD)]
        if "vi" in getattr(plan.info, "flags", set()):
            badges.append(("Đã có tiếng Việt trong file game", theme.GREEN))
        self._set_badges(badges)
        self.bar.animate_to(1, 1)
        if not units:
            self._idle("Không tìm thấy chữ tiếng Anh dịch được.", -1)
            why = [*plan.info.warnings, *plan.info.notes][:4]
            msg = (f"Engine: {plan.info.engine}. Không tìm thấy file chữ tiếng Anh dịch được: định dạng "
                   "chưa hỗ trợ hoặc bị mã hóa." + ("".join(f"\n• {w}" for w in why)))
            self._reset_ai()
            self.btn_go.setText("Quét lại")
            be = runtime.backend(g.path) if g and not runtime.unsupported_reason(g.path) else None
            if be and runtime.status(g.path) != "foreign":
                self.plan_dlg.show_empty(msg + "\n\nGame Unity này có thể dịch khi đang chơi: app cài plugin dịch (không "
                                         "sửa file game), chữ hiện trong game được gửi về app để AI dịch (theo trần chi "
                                         "phí), lần sau miễn phí. Chỉ dùng cho game offline.")
                self.plan_dlg.btn_live.show()
            else:
                self.plan_dlg.show_empty(msg + "\n\nGợi ý: dùng bản mod ở trên (nếu có), hoặc mở Trợ lý game và bấm "
                                         "Ctrl+Shift+T khi đang chơi để dịch chữ trên màn hình.")
            self.toast(f"Chưa lấy được chữ của {g.name if g else 'game'}.", "warn")
            return
        self._idle(f"Quét xong ({plan.info.engine}): {len(units):,} dòng trong {nfiles} file.", 1)
        self._fill_plan(r)
        self.plan_dlg.set_game(g.name if g else "", "")
        self.plan_dlg.set_sources(self.mods.get(g.key, []) if g else [])
        self.plan_box.show()
        self.plan_dlg.show_plan()
        self.plan_dlg.show(); self.plan_dlg.raise_(); self.plan_dlg.activateWindow()
        self.toast(f"Quét xong: {len(units):,} dòng, chi phí dự kiến ~${e.usd:.2f}.", "ok")

    def _fill_plan(self, r):
        """Điền số liệu, chi phí, font vào popup kết quả quét (gọi lại sau khi đổi model)."""
        pl, plan, fonts = r
        e, units = plan.estimate, plan.units
        nfiles = len({u.file for u in units})
        self.p_lines.set(f"{len(units):,}")
        free = plan.from_tm + plan.from_dict + plan.kept_names + plan.from_official
        self.p_free.set(f"{free:,}", theme.GREEN if free else theme.TEXT)
        self.p_free.setToolTip((f"{plan.from_official:,} câu lấy từ bản tiếng Việt chính thức của game (app chỉ dịch "
                                f"phần còn thiếu; {plan.official_terms:,} thuật ngữ chính thức được dặn AI dùng đúng)\n"
                                if plan.from_official else "") +
                               f"{plan.from_dict:,} câu phổ biến (menu, nút, câu thoại ngắn) dịch bằng từ điển có sẵn"
                               f"\n{plan.kept_names:,} tên riêng (nhân vật, quái, địa danh) giữ nguyên"
                               f"\n{plan.from_tm:,} câu đã dịch trước đây (bộ nhớ dịch)\nKhông tốn tiền.")
        self.p_todo.set(f"{e.items:,}", theme.GOLD if e.items else theme.GREEN)
        over = e.usd > self.s.budget_usd
        self.p_cost.set(f"~${e.usd:.2f}", theme.RED if over else theme.TEXT)
        # chỉ giữ cảnh báo quan trọng, bỏ các dòng ghi chú kỹ thuật (engine, số lô, model)
        self.p_note.setText(f"⚠ Vượt trần chi phí ${self.s.budget_usd:.2f} trong Cài đặt: app sẽ dừng ở trần, lần "
                            "sau chạy tiếp" if over else "")
        self.p_note.setStyleSheet(f"color: {theme.ORANGE};")
        self.p_note.setVisible(over)
        g = self.current()
        be = runtime.backend(g.path) if g and not runtime.unsupported_reason(g.path) else None
        self.chk_runtime.setVisible(be is not None)
        if be:
            st = runtime.status(g.path)
            self.chk_runtime.setEnabled(st != "foreign")
            self.chk_runtime.setChecked(st == "ours" or be == "il2cpp")
            if st == "foreign":
                self.chk_runtime.setToolTip("Game đã có BepInEx / bản Việt hóa plugin khác: gỡ bản đó trước.")
        sample = next((u.source.strip() for u in units if 20 <= len(u.source.strip()) <= 90), "")
        self.font_picker.set_fonts(fonts, sample, self.s.strip_diacritics)
        if plan.batches and self.s.engine == "ollama":
            self.btn_start.setText(f"▶  Bắt đầu dịch bằng AI trên máy ({e.items:,} câu, miễn phí)")
        else:
            self.btn_start.setText(f"▶  Bắt đầu dịch (~${e.usd:.2f})" if plan.batches else "▶  Ghi bản dịch vào "
                                   "game (miễn phí)")

    def compare_models(self):
        pl, plan = self.pipeline, self._plan
        if not pl or not plan or not plan.batches:
            return
        if not self.s.resolved_api_key():
            QMessageBox.information(self, "Thiếu API key", "Hãy nhập Claude API key trong phần Cài đặt trước.")
            return
        from gui.compare_dialog import CompareDialog
        dlg = CompareDialog(pl, plan, self.plan_dlg)
        if dlg.exec() and dlg.chosen:
            m = dlg.chosen.model
            self.s.model_short = self.s.model_long = m           # lưu lựa chọn cho các lần dịch sau
            save_settings(self.s)
            self._fill_plan((pl, plan, self._game_fonts))
            self.toast(f"Đã chọn {dlg.chosen.label} cho cả game: dự kiến ~${plan.estimate.usd:.2f}.", "ok")

    def begin_translation(self):
        pl, plan = self.pipeline, self._plan
        g = self.current()
        if not pl or not plan or not g:
            return
        if plan.batches and self.s.engine == "ollama":
            from vietsub.local_llm import list_models
            have = list_models(self.s.ollama_url)
            if have is None:
                QMessageBox.information(self, "Chưa mở Ollama", "Không kết nối được Ollama. Hãy cài Ollama từ "
                                        "ollama.com, mở nó lên rồi bấm lại.")
                return
            if not any(m == self.s.ollama_model or m.split(":")[0] == self.s.ollama_model for m in have):
                QMessageBox.information(self, "Chưa có model", f"Ollama chưa có model \"{self.s.ollama_model}\".\n"
                                        f"Mở cửa sổ lệnh và chạy:  ollama pull {self.s.ollama_model}")
                return
        elif plan.batches and not self.s.resolved_api_key():
            QMessageBox.information(self, "Thiếu API key", "Hãy nhập Claude API key trong phần Cài đặt trước, "
                                    "hoặc chọn dịch bằng AI trên máy (Ollama).")
            return
        e = plan.estimate
        if plan.batches and e.usd > self.s.budget_usd:
            if QMessageBox.question(self, "Vượt trần chi phí",
                                    f"Chi phí dự kiến ~${e.usd:.2f} vượt trần ${self.s.budget_usd:.2f}. App sẽ dịch tới "
                                    "khi chạm trần rồi dừng (phần đã dịch vẫn được lưu, lần sau chạy tiếp).\n\n"
                                    "Tiếp tục?") != QMessageBox.Yes:
                return
        strip = self.font_picker.strip.isChecked()
        if strip != self.s.strip_diacritics:
            self.s.strip_diacritics = strip
            save_settings(self.s)
        new_font = self.font_picker.chosen_font()
        fonts = list(self._game_fonts)
        use_rt = self.chk_runtime.isVisible() and self.chk_runtime.isEnabled() and self.chk_runtime.isChecked()
        self.plan_dlg.done(QDialog.Accepted)        # đóng popup, không coi là "hủy"
        self._translating = True
        self.btn_go.hide(); self.btn_cancel.show()
        self.job_box.show(); fade_in(self.job_box, 220)

        def job(wk):
            rep = pl.translate(plan) if plan.batches else None
            if use_rt:
                wk.log.emit("Đang cài plugin dịch khi chạy (không sửa file game)...")
                rep = pl.apply_runtime(plan, rep, live=self.s.live_translate)
                if rep.files_written and self.s.live_translate:
                    QTimer.singleShot(0, self.ensure_live)
                return rep
            wk.log.emit("Đang ghi bản dịch vào game...")
            rep = pl.apply(plan, rep)
            if new_font and fonts:
                wk.log.emit(f"Đang thay font bằng {new_font.name}...")
                pl.apply_font(fonts, new_font)
            return rep

        self._run(job, self._finished, "Đang dịch bằng AI..." if plan.batches else "Đang ghi vào game...",
                  step=2 if plan.batches else 3)

    def _finished(self, rep):
        if rep and getattr(rep, "stopped_by_guard", False):
            self.toast("Bảo vệ máy: đã hết thời gian của buổi dịch. Phần đã dịch đã được ghi; bấm dịch lại để "
                       "chạy tiếp.", "ok")
        self.log(f"Xong: dịch {rep.translated} chuỗi, lỗi {rep.failed}, chưa dịch vì trần chi phí "
                 f"{rep.skipped_budget}, ghi {rep.files_written} file, tốn ${rep.spent_usd:.4f}.")
        self.bar.animate_to(1, 1)
        complete = rep.files_written and not rep.skipped_budget and not rep.failed
        self._idle(f"Xong: {rep.translated} chuỗi, ghi {rep.files_written} file, tốn ${rep.spent_usd:.2f}.",
                   3 if complete else 2 if rep.files_written else 1)
        if complete:
            self.toast(f"Việt hóa xong! Đã ghi {rep.files_written} file, tốn ${rep.spent_usd:.2f}. "
                       "Hãy mở game để kiểm tra.", "ok")
        elif rep.files_written:
            self.toast(f"Đã ghi {rep.files_written} file; còn {rep.skipped_budget + rep.failed} dòng chưa dịch "
                       "(chạm trần chi phí hoặc lỗi). Bấm \"Dịch tiếp\" để dịch tiếp.", "warn")
        else:
            self.toast("Chưa ghi được file nào vào game. " + (rep.messages[-1] if rep.messages else ""), "warn")
        self.btn_go.setText(("Dịch lại" if complete else "Dịch tiếp") if rep.files_written else "Dịch ngay")
        self.btn_go.show()
        self._refresh_restore(self.current())

    def fonts(self):
        """Đổi font sau khi đã Việt hóa: xem trước rồi thay (bản gốc đã sao lưu, khôi phục được)."""
        g = self.current()
        if not g:
            return

        def job(wk):
            pl = Pipeline(g.name, g.path, g.key, self.s, log=wk.log.emit)
            info, units = pl.scan()
            return pl, pl.game_fonts(info), next((u.source for u in units[:200] if 20 <= len(u.source) <= 90), "")

        def done(r):
            pl, fonts, sample = r
            if not fonts:
                QMessageBox.information(self, "Đổi font", "Không tìm thấy font của game để thay (font nằm trong gói dữ "
                                        "liệu). Nếu chữ có dấu bị lỗi, hãy bật \"Bỏ dấu\" rồi dịch lại (miễn phí nhờ "
                                        "bộ nhớ dịch).")
                return
            dlg = QDialog(self); dlg.setWindowTitle(f"Đổi font - {g.name}"); dlg.resize(760, 420)
            lay = QVBoxLayout(dlg)
            picker = FontPicker(); picker.set_fonts(fonts, sample, self.s.strip_diacritics)
            lay.addWidget(picker)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText("Áp dụng font này")
            bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject); lay.addWidget(bb)
            if dlg.exec() and picker.chosen_font():
                n = pl.apply_font(fonts, picker.chosen_font())
                self.toast(f"Đã thay {n} font (bản gốc đã sao lưu).", "ok")
                self._refresh_restore(g)

        self._run(job, done, "Đang đọc font của game...")

    def edit_glossary(self):
        g = self.current()
        if not g:
            return
        p = glossary_path(g.key)
        dlg = QDialog(self); dlg.setWindowTitle(f"Thuật ngữ - {g.name}")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Mỗi dòng một mục: Nguồn = Bản dịch (vd. Mana Potion = Bình Mana)"))
        ed = QPlainTextEdit(p.read_text(encoding="utf-8") if p.exists() else "")
        lay.addWidget(ed)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject); lay.addWidget(bb)
        if dlg.exec():
            p.write_text(ed.toPlainText(), encoding="utf-8")
            self.log("Đã lưu thuật ngữ. Bộ nhớ dịch cũ của game vẫn được dùng lại.")

    def restore(self):
        g = self.current()
        if not g:
            return
        if runtime.status(g.path) == "ours":
            if QMessageBox.question(self, "Gỡ chế độ dịch khi chạy",
                                    f"Gỡ plugin dịch (BepInEx + XUnity) khỏi {g.name}?\n\nGame trở về nguyên bản. Bản dịch "
                                    "vẫn nằm trong bộ nhớ dịch của app, cài lại không tốn phí.") != QMessageBox.Yes:
                return
            try:
                n = runtime.uninstall(g.path)
                self.toast(f"Đã gỡ chế độ dịch khi chạy khỏi {g.name} ({n} file).", "ok")
            except (runtime.RuntimeError_, OSError) as e:
                self.toast(f"Không gỡ được: {e}", "error")
            self._refresh_restore(g)
            return
        if QMessageBox.question(self, "Khôi phục ngôn ngữ gốc",
                                f"Trả {g.name} về ngôn ngữ gốc?\n\nBản dịch hiện tại vẫn được giữ lại để bạn kiểm tra "
                                "hoặc áp dụng lại sau (không tốn phí).") != QMessageBox.Yes:
            return

        def done(r):
            ok, skipped = r
            self._idle("Đã khôi phục ngôn ngữ gốc.")
            self.toast(f"Đã khôi phục {ok} file gốc của {g.name}. Bản dịch được giữ lại.", "ok")
            self._refresh_restore(g)

        self._run(lambda wk: Pipeline(g.name, g.path, g.key, self.s, log=wk.log.emit).restore(),
                  done, "Đang khôi phục ngôn ngữ gốc...")

    def reapply(self):
        g = self.current()
        if not g:
            return

        def done(n):
            self.toast(f"Đã áp dụng lại bản Việt hóa ({n} file).", "ok" if n else "warn")
            self._refresh_restore(g)

        self._run(lambda wk: Pipeline(g.name, g.path, g.key, self.s, log=wk.log.emit).reapply_translation(),
                  done, "Đang áp dụng lại bản dịch...")

    def open_translated(self):
        g = self.current()
        if not g:
            return
        snaps = BackupManager(g.key, g.path).snapshots()
        target = snaps[0] / "files" if snaps else BackupManager(g.key, g.path).translated_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ------------------------------------------------------------ cập nhật app
    def _bg_check(self):
        try:
            rel = updater.check()
        except Exception:
            return  # kiểm tra ngầm lúc mở app: lỗi mạng thì bỏ qua
        if rel:
            self.update_found.emit(rel)

    def update_app(self):
        if not updater.UPDATE_REPO:
            QMessageBox.information(self, "Cập nhật", "Bản app này chưa được gắn với kho phát hành trên GitHub.")
            return
        try:
            rel = updater.check()
        except Exception as e:
            QMessageBox.warning(self, "Cập nhật", f"Không kiểm tra được bản mới: {e}")
            return
        if rel is None:
            QMessageBox.information(self, "Cập nhật", f"Bạn đang dùng bản mới nhất ({__version__}).")
            return
        self._offer_update(rel)

    def _offer_update(self, rel):
        self.btn_update.set_dot(True)
        notes = (rel.notes or "").strip()[:1200]
        if QMessageBox.question(self, "Có bản mới", f"Có bản {rel.version} (bạn đang dùng {__version__}).\n\n"
                                f"{notes}\n\nCập nhật ngay? Cài đặt, API key và bộ nhớ dịch của bạn được giữ nguyên."
                                ) != QMessageBox.Yes:
            return

        def job(wk):
            wk.log.emit(f"Đang tải bản {rel.version}...")
            z = updater.download(rel)
            if updater.is_frozen():
                return ("frozen", z)
            changed = updater.install_source(z)
            if changed:
                wk.log.emit("Đang cài thêm thư viện cho bản mới...")
                updater.install_requirements()
            return ("source", z)

        def done(r):
            kind, z = r
            if kind == "frozen":
                QMessageBox.information(self, "Cập nhật", "App sẽ đóng lại, chép bản mới và tự mở lại.")
                updater.install_frozen_and_restart(z)
                QApplication.quit()
            else:
                if QMessageBox.question(self, "Cập nhật xong",
                                        f"Đã cập nhật lên bản {rel.version}. Mở lại app ngay?") == QMessageBox.Yes:
                    updater.restart_source_app()
                    QApplication.quit()

        self._run(job, done)

    def cancel(self):
        if self.pipeline:
            self.pipeline.cancel()
            self.log("Đang dừng sau các lô đang chạy...")


_crash_file = None


def install_crash_log():
    """Ghi lại mọi lỗi làm app văng vào logs/crash.log (app chạy bằng pythonw nên không có cửa sổ lỗi)."""
    global _crash_file
    import faulthandler
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / "crash.log"
    try:
        if path.exists() and path.stat().st_size > 2_000_000:
            path.unlink()
        _crash_file = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    _crash_file.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} GameVietsub {__version__} mở =====\n")
    faulthandler.enable(_crash_file, all_threads=True)           # văng do code native (Qt, UnityPy...)

    def log_exc(kind, et, ev, tb):
        _crash_file.write(f"--- {datetime.now():%H:%M:%S} {kind}\n" + "".join(traceback.format_exception(et, ev, tb)))

    sys.excepthook = lambda et, ev, tb: log_exc("Lỗi Python", et, ev, tb)
    threading.excepthook = lambda a: log_exc(f"Lỗi ở luồng {a.thread.name if a.thread else ''}",
                                             a.exc_type, a.exc_value, a.exc_traceback)

    def qt_msg(mode, ctx, msg):
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            _crash_file.write(f"--- {datetime.now():%H:%M:%S} Qt: {msg}\n")
    qInstallMessageHandler(qt_msg)


def place_window(w):
    """Cửa sổ vừa màn hình và nằm giữa màn hình đang có chuột (không lệch sang phải)."""
    from PySide6.QtGui import QCursor
    scr = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
    if scr is None:
        return
    area = scr.availableGeometry()
    fw = w.frameGeometry().width() - w.geometry().width()          # viền + thanh tiêu đề của Windows
    fh = w.frameGeometry().height() - w.geometry().height()
    width = min(WINDOW_W, area.width() - fw)
    if hasattr(w, "fit_header"):
        w.fit_header(width)                    # thu gọn thanh nút trước, để cửa sổ được phép hẹp bằng màn hình
    height = min(WINDOW_H, area.height() - fh)
    w.resize(width, height)
    fr = w.frameGeometry()
    fr.moveCenter(area.center())
    w.move(max(area.left(), fr.left()), max(area.top(), fr.top()))


def main():
    shortcut.set_app_id()   # thanh taskbar hiện logo của app thay vì biểu tượng Python
    install_crash_log()
    app = QApplication(sys.argv)
    app.setApplicationName("GameVietsub")
    app.setStyle("Fusion")
    app.setStyleSheet(theme.QSS)
    app.setWindowIcon(app_icon())
    w = MainWindow()
    place_window(w)
    w.show()
    QTimer.singleShot(0, lambda: place_window(w))      # lần 2: khi Windows đã tính xong viền cửa sổ
    fade_in(w.centralWidget(), 350)
    QTimer.singleShot(1500, shortcut.upgrade_existing_shortcut)   # lối tắt cũ: cập nhật logo
    QTimer.singleShot(4000, w.ensure_live)        # game đã bật chế độ dịch khi chạy: sẵn sàng nhận câu mới
    if not shortcut.shortcut_exists():
        QTimer.singleShot(1200, lambda: w.toast("Mẹo: bấm \"🖥 Lối tắt Desktop\" để mở app nhanh từ màn hình "
                                                "Desktop.", "info"))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
