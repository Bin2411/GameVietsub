"""Giao diện launcher (PySide6/Qt)."""
from __future__ import annotations

import sys
import threading
import traceback
from html import escape as html_escape
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from vietsub import __version__, community, safety
from vietsub.config import PRESETS, Settings, load_settings, save_settings
from vietsub.fonts import system_vietnamese_fonts
from vietsub.paths import data_dir, tools_dir
from vietsub.pipeline import Pipeline, glossary_path
from vietsub import updater
from vietsub.steam import Game, fetch_store_info, find_steam_root, sync_library, watch_paths

MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
PRESET_NAMES = {"chat_luong": "Chất lượng (Haiku + Opus 5.5)", "can_bang": "Cân bằng (Haiku + Sonnet 5.5)",
                "tiet_kiem": "Tiết kiệm tối đa (chỉ Haiku 5.5)"}

# Cột "Tiếng Việt" trong bảng chọn game: chữ ngắn, màu, và mục lọc tương ứng
VN_CATEGORY = {
    "steam": ("Steam có sẵn", "#2e7d32"),
    "free": ("Có bản miễn phí", "#1565c0"),
    "paid": ("Chỉ có bản trả phí", "#ef6c00"),
    "none": ("Chưa có", "#757575"),
    "unknown": ("Không rõ", "#9e9e9e"),
    "pending": ("Đang tra...", "#9e9e9e"),
}
VN_FILTERS = [("Tất cả game", None), ("Steam có sẵn tiếng Việt", {"steam"}),
              ("Có bản Việt hóa miễn phí", {"free"}), ("Chỉ có bản trả phí", {"paid"}),
              ("Chưa có bản Việt hóa nào", {"none"})]
LEVEL_ICON = {safety.SAFE: QMessageBox.Information, safety.CAUTION: QMessageBox.Warning,
              safety.DANGER: QMessageBox.Critical}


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
        s.preset = self.preset.currentData()
        s.model_short, s.model_long = self.m_short.currentText().strip(), self.m_long.currentText().strip()
        s.budget_usd = self.budget.value()
        s.batch_api, s.use_fallbacks = self.batch.isChecked(), self.fallback.isChecked()
        s.strip_diacritics, s.fetch_steam_genre = self.strip.isChecked(), self.genre.isChecked()
        s.custom_steam_path = self.steam.text().strip()
        s.check_updates = self.upd.isChecked()
        s.community_lookup = self.community.isChecked()
        s.virustotal_api_key = self.vt.text().strip()


class MainWindow(QMainWindow):
    update_found = Signal(object)
    vn_status = Signal(str, object)    # khóa game, VNStatus (từ luồng tra cứu nền)
    vn_done = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"GameVietsub {__version__} - Việt hóa game Steam")
        self.resize(1280, 760)
        self.s = load_settings()
        self.games: list[Game] = []
        self.pipeline: Pipeline | None = None
        self._thread: QThread | None = None
        self._last_info = None
        self.vn: dict[str, community.VNStatus] = {}
        self._vn_running = False
        self.vn_status.connect(self._on_vn_status)
        self.vn_done.connect(self._on_vn_done)

        top = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Tìm game...")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)
        self.vn_filter = QComboBox()
        for text, _cats in VN_FILTERS:
            self.vn_filter.addItem(text)
        self.vn_filter.currentIndexChanged.connect(self._filter)
        top.addWidget(self.vn_filter)
        for text, fn in (("Làm mới", self.load_games), ("Thêm game thủ công", self.add_manual),
                         ("Kiểm tra file Việt hóa...", self.check_file),
                         ("Cài đặt", self.open_settings), ("Cập nhật app", self.update_app)):
            b = QPushButton(text); b.clicked.connect(fn); top.addWidget(b)

        self.account = QLabel("")
        self.list = QTableWidget(0, 3)
        self.list.setHorizontalHeaderLabels(["Game", "Tiếng Việt", "Bản Việt hóa (nhóm)"])
        self.list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.verticalHeader().setVisible(False)
        self.list.setWordWrap(False)
        hh = self.list.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        self.list.setColumnWidth(1, 150)
        self.list.setColumnWidth(2, 200)
        self.list.setSortingEnabled(True)
        self.list.sortByColumn(0, Qt.AscendingOrder)
        self.list.itemSelectionChanged.connect(lambda: self._select(self.list.currentRow()))
        self.vn_summary = QLabel("")

        right = QVBoxLayout()
        self.title = QLabel("Chọn một game ở bên trái")
        f = QFont(); f.setPointSize(14); f.setBold(True); self.title.setFont(f)
        self.path = QLabel(""); self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.engine = QLabel("")
        self.vn_box = QLabel("")
        self.vn_box.setWordWrap(True)
        self.vn_box.setTextFormat(Qt.RichText)
        self.vn_box.setOpenExternalLinks(True)
        self.vn_box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        right.addWidget(self.title); right.addWidget(self.path); right.addWidget(self.vn_box)
        right.addWidget(self.engine)
        row = QHBoxLayout()
        self.btn_scan = QPushButton("Quét game")
        self.btn_go = QPushButton("Ước tính và Việt hóa")
        self.btn_font = QPushButton("Thay font...")
        self.btn_gloss = QPushButton("Thuật ngữ...")
        self.btn_restore = QPushButton("Khôi phục bản gốc")
        self.btn_cancel = QPushButton("Dừng")
        for b, fn in ((self.btn_scan, self.scan), (self.btn_go, self.start), (self.btn_font, self.fonts),
                      (self.btn_gloss, self.edit_glossary), (self.btn_restore, self.restore),
                      (self.btn_cancel, self.cancel)):
            b.clicked.connect(fn); row.addWidget(b)
        right.addLayout(row)
        self.bar = QProgressBar(); right.addWidget(self.bar)
        self.logbox = QPlainTextEdit(); self.logbox.setReadOnly(True); right.addWidget(self.logbox, 1)
        rw = QWidget(); rw.setLayout(right)

        lw = QWidget(); ll = QVBoxLayout(lw); ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.account); ll.addWidget(self.list, 1); ll.addWidget(self.vn_summary)
        split = QSplitter(); split.addWidget(lw); split.addWidget(rw); split.setSizes([620, 660])
        root = QVBoxLayout(); root.addLayout(top); root.addWidget(split, 1)
        w = QWidget(); w.setLayout(root); self.setCentralWidget(w)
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

    # ------------------------------------------------------------ danh sách game
    def load_games(self, quiet: bool = False):
        root = find_steam_root(self.s.custom_steam_path)
        keep = self.current()
        before = {g.appid or str(g.path) for g in self.games}
        games, user = sync_library(root, self.s.extra_library_paths)
        games += [Game(name=m["name"], path=Path(m["path"]), source="manual") for m in self.s.manual_games
                  if Path(m["path"]).is_dir()]
        self.games = games
        self.account.setText(f"Thư viện Steam của {user.persona or user.account}" if user
                             else "Thư viện Steam" if root else "Không thấy Steam")
        self._filter(keep)
        self._rewatch(root)
        self.lookup_vietnamese()
        if quiet:
            added = [g.name for g in games if (g.appid or str(g.path)) not in before]
            if added:
                self.log("Steam vừa có thêm: " + ", ".join(added))
            return
        self.log(f"Steam: {root or 'không tìm thấy (có thể thêm game thủ công)'} - {len(self.games)} game"
                 + (f", tài khoản {user.persona or user.account}." if user else "."))
        if not self.s.resolved_api_key():
            self.log("Chưa có API key: mở Cài đặt để nhập (hoặc đặt biến môi trường ANTHROPIC_API_KEY).")

    def _rewatch(self, root):
        old = self.watcher.files() + self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        paths = [str(p) for p in watch_paths(root, self.s.extra_library_paths) if p.exists()]
        if paths:
            self.watcher.addPaths(paths)

    def _category(self, g: Game) -> str:
        st = self.vn.get(g.key)
        if st is None:
            return "pending" if self._vn_running else "unknown"
        return st.category

    def _filter(self, keep: Game | None = None):
        keep = keep if isinstance(keep, Game) else self.current()
        q = self.search.text().lower()
        cats = VN_FILTERS[max(0, self.vn_filter.currentIndex())][1]
        self.list.blockSignals(True)
        self.list.setSortingEnabled(False)
        self.list.setRowCount(0)
        for g in self.games:
            if q not in g.name.lower() or (cats and self._category(g) not in cats):
                continue
            row = self.list.rowCount()
            self.list.insertRow(row)
            tag = "  (thêm tay)" if g.source == "manual" else ("" if g.installed else "  (đang tải/cập nhật)")
            it = QTableWidgetItem(g.name + tag)
            it.setData(Qt.UserRole, g)
            self.list.setItem(row, 0, it)
            self.list.setItem(row, 1, QTableWidgetItem())
            self.list.setItem(row, 2, QTableWidgetItem())
            self._paint_row(row, g)
            if keep and g.path == keep.path:
                self.list.selectRow(row)
        self.list.setSortingEnabled(True)
        self.list.blockSignals(False)
        if keep and self.current() is None:
            self._select(-1)
        self._update_summary()

    def _paint_row(self, row: int, g: Game):
        cat = self._category(g)
        text, color = VN_CATEGORY[cat]
        st = self.vn.get(g.key)
        c1, c2 = self.list.item(row, 1), self.list.item(row, 2)
        c1.setText(text)
        c1.setForeground(QBrush(QColor(color)))
        c1.setData(Qt.UserRole, list(VN_CATEGORY).index(cat))
        groups = ""
        if st and st.matches:
            names = []
            for m in st.matches:
                n = m.translation.group_name + ("" if m.translation.free is not False else " ($)")
                if n not in names:
                    names.append(n)
            groups = ", ".join(names)
        c2.setText(groups or ("—" if st else ""))
        c2.setToolTip(st.summary() if st else "")
        c1.setToolTip(st.summary() if st else "")

    def _row_of(self, key: str) -> int:
        for r in range(self.list.rowCount()):
            it = self.list.item(r, 0)
            if it and it.data(Qt.UserRole).key == key:
                return r
        return -1

    def _update_summary(self):
        if not self.games:
            self.vn_summary.setText("")
            return
        counts = {k: 0 for k in VN_CATEGORY}
        for g in self.games:
            counts[self._category(g)] += 1
        parts = [f"{counts['steam']} có sẵn trên Steam", f"{counts['free']} có bản miễn phí",
                 f"{counts['paid']} chỉ có bản trả phí", f"{counts['none']} chưa có"]
        if counts["pending"]:
            parts.append(f"đang tra {counts['pending']}")
        self.vn_summary.setText("Tiếng Việt: " + " · ".join(parts))

    def current(self) -> Game | None:
        row = self.list.currentRow()
        it = self.list.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _select(self, _row):
        g = self.current()
        self._last_info = None
        self.pipeline = None
        if g:
            self.title.setText(g.name)
            self.path.setText(str(g.path))
            self.engine.setText("Bấm \"Quét game\" để nhận diện engine và file chữ.")
        self._show_vn(g)
        self._busy(False)

    # ------------------------------------------------------------ tiếng Việt có sẵn / bản Việt hóa cộng đồng
    def lookup_vietnamese(self, refresh: bool = False):
        if not self.s.community_lookup or self._vn_running:
            return
        games = [g for g in self.games if refresh or g.key not in self.vn]
        if not games:
            return
        self._vn_running = True
        self._filter()

        def work():
            try:
                cat = community.Catalog.load(refresh=refresh, log=lambda m: self.vn_status.emit("", m))
            except Exception as e:
                cat = None
                self.vn_status.emit("", f"Không tải được danh sách bản Việt hóa: {e}")
            for g in games:
                try:
                    st = community.status_for(g.name, g.appid, cat)
                except Exception:
                    st = community.VNStatus()
                self.vn_status.emit(g.key, st)
            n = len(cat.items) if cat else 0
            self.vn_done.emit(f"Đã tra tiếng Việt cho {len(games)} game ({n} bản Việt hóa từ "
                              f"{', '.join(g.name for g in community.GROUPS.values())}).")

        threading.Thread(target=work, daemon=True).start()

    def _on_vn_status(self, key: str, st):
        if not key:
            self.log(str(st))
            return
        self.vn[key] = st
        r = self._row_of(key)
        if r >= 0:
            g = self.list.item(r, 0).data(Qt.UserRole)
            self.list.setSortingEnabled(False)
            self._paint_row(r, g)
            self.list.setSortingEnabled(True)
        cur = self.current()
        if cur and cur.key == key:
            self._show_vn(cur)
        self._update_summary()

    def _on_vn_done(self, msg: str):
        self._vn_running = False
        self.log(msg)
        self._filter()
        self.list.resizeColumnToContents(1)

    def _show_vn(self, g: Game | None):
        if not g:
            self.vn_box.setText("")
            return
        st = self.vn.get(g.key)
        if st is None:
            self.vn_box.setText("<i>Đang tra tiếng Việt...</i>" if self._vn_running else
                                "<i>Chưa tra tình trạng tiếng Việt (bật trong Cài đặt).</i>")
            return
        text, color = VN_CATEGORY[st.category]
        lines = [f"<b style='color:{color}'>{html_escape(st.summary())}</b>"]
        if st.official is None and g.appid:
            lines.append("Chưa tra được ngôn ngữ trên Steam (lỗi mạng?).")
        for m in st.matches:
            t = m.translation
            grp = community.GROUPS.get(t.group)
            price = {True: "miễn phí", False: "trả phí/VIP", None: "chưa rõ phí"}[t.free]
            maybe = "" if m.exact else " <i>(trùng tên gần đúng, có thể là phiên bản khác)</i>"
            lines.append(f"• <a href='{html_escape(t.url)}'>{html_escape(t.title)}</a> — "
                         f"{html_escape(t.group_name)}, {price}{maybe}"
                         + (f"<br>&nbsp;&nbsp;<small>{html_escape(grp.note)}</small>" if grp else ""))
        if st.matches:
            lines.append("<small>Chỉ tải từ trang chính thức của nhóm. Tải xong có thể bấm "
                         "\"Kiểm tra file Việt hóa...\" để quét virus trước khi cài.</small>")
        self.vn_box.setText("<br>".join(lines))

    def check_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file Việt hóa đã tải về", "",
                                              "File Việt hóa (*.zip *.rar *.7z *.exe *.msi *.pak *.dll);;Mọi file (*)")
        if not path:
            return
        url, ok = QInputDialog.getText(self, "Nguồn tải (không bắt buộc)",
                                       "Dán link trang bạn đã tải file này (để kiểm tra độ uy tín của nguồn):")
        if not ok:
            return
        self.log(f"Đang kiểm tra {Path(path).name}...")

        def job(wk):
            return safety.scan_file(Path(path), url.strip(), self.s.virustotal_api_key)

        def done(rep):
            self.log(f"Kiểm tra {rep.path.name}: {safety.LEVEL_TEXT[rep.level]}")
            box = QMessageBox(LEVEL_ICON[rep.level], "Kết quả kiểm tra file", rep.text(), QMessageBox.Ok, self)
            box.exec()

        self._run(job, done)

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
            self.load_games()

    # ------------------------------------------------------------ chạy nền
    def log(self, msg: str):
        self.logbox.appendPlainText(msg)

    def _busy(self, busy: bool):
        has = self.current() is not None
        for b in (self.btn_scan, self.btn_go, self.btn_font, self.btn_gloss, self.btn_restore):
            b.setEnabled(has and not busy)
        self.btn_cancel.setEnabled(busy)

    def _run(self, fn, on_done):
        self._busy(True)
        th = QThread(self)
        wk = Worker(fn)
        wk.moveToThread(th)
        wk.log.connect(self.log)
        wk.progress.connect(lambda d, t: (self.bar.setMaximum(max(t, 1)), self.bar.setValue(d)))
        wk.done.connect(lambda r: (on_done(r), self._busy(False)))
        wk.failed.connect(lambda e: (self.log("Lỗi: " + e), QMessageBox.warning(self, "Lỗi", e[:800]),
                                     self._busy(False)))
        for sig in (wk.done, wk.failed):
            sig.connect(th.quit)
        th.started.connect(wk.run)
        th.finished.connect(wk.deleteLater)
        self._thread, self._worker = th, wk
        th.start()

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
    def scan(self):
        g = self.current()
        if not g:
            return

        def job(wk):
            pl = self._make_pipeline(wk, g)
            info, units = pl.scan()
            pl.check_fonts(info)
            return pl, info, units

        def done(r):
            self.pipeline, info, units = r
            self._last_info = info
            self.engine.setText(f"Engine: {info.engine} - {len(units)} chuỗi trong "
                                f"{len({u.file for u in units})} file - {len(info.fonts)} font rời")

        self._run(job, done)

    def start(self):
        g = self.current()
        if not g:
            return
        if not self.s.resolved_api_key():
            QMessageBox.information(self, "Thiếu API key", "Hãy nhập Claude API key trong phần Cài đặt trước.")
            return

        def job(wk):
            pl = self._make_pipeline(wk, g)
            info, units = pl.scan()
            return pl, pl.plan(info, units)

        self._run(job, self._confirm)

    def _confirm(self, r):
        pl, plan = r
        self.pipeline, self._last_info = pl, plan.info
        e = plan.estimate
        if not plan.batches:
            if plan.from_tm:
                if QMessageBox.question(self, "Không tốn phí", f"Tất cả {plan.from_tm} chuỗi đã có bản dịch trong "
                                        "bộ nhớ. Ghi bản dịch vào game?") == QMessageBox.Yes:
                    self._run(lambda wk: pl.apply(plan), self._finished)
            else:
                QMessageBox.information(self, "Không có gì để dịch", "Không tìm thấy chuỗi nào cần dịch.")
            return
        detail = "\n".join(f"   {m}: ~${c:.2f}" for m, c in e.by_model.items())
        warn = ""
        if e.usd > self.s.budget_usd:
            warn = (f"\n\nƯớc tính vượt trần ${self.s.budget_usd:.2f}: app sẽ dừng khi chạm trần, phần đã dịch "
                    "vẫn được lưu và chạy lại lần sau sẽ dịch tiếp.")
        mode = "Batch API (rẻ 50%, có thể chờ tới 24 giờ)" if self.s.batch_api else "dịch trực tiếp"
        g = self.current()
        st = self.vn.get(g.key) if g else None
        note = ""
        if st and st.category in ("steam", "free"):
            note = (f"LƯU Ý: {st.summary()}. Bạn có thể dùng bản đó thay vì trả tiền dịch bằng AI.\n\n")
        msg = (f"{note}{len(plan.items)} chuỗi khác nhau, {plan.from_tm} chuỗi lấy từ bộ nhớ dịch (miễn phí).\n"
               f"Cần dịch: {e.items} chuỗi (~{e.chars:,} ký tự), {len(plan.batches)} lô, chế độ {mode}.\n"
               f"Token ước tính: ~{e.input_tokens:,} vào, ~{e.output_tokens:,} ra.\n"
               f"Chi phí ước tính: ~${e.usd:.2f}\n{detail}\nTrần chi phí: ${self.s.budget_usd:.2f}{warn}\n\n"
               "File gốc sẽ được sao lưu trước khi ghi. Tiếp tục?")
        if QMessageBox.question(self, "Xác nhận chi phí", msg) != QMessageBox.Yes:
            self.log("Đã hủy trước khi dịch, chưa tốn phí.")
            return

        def job(wk):
            rep = pl.translate(plan)
            return pl.apply(plan, rep)

        self._run(job, self._finished)

    def _finished(self, rep):
        self.log(f"Xong: dịch {rep.translated} chuỗi, lỗi {rep.failed}, chưa dịch vì trần chi phí "
                 f"{rep.skipped_budget}, ghi {rep.files_written} file, tốn ${rep.spent_usd:.4f}.")
        if rep.font_problems:
            if QMessageBox.question(self, "Font thiếu chữ tiếng Việt",
                                    f"{len(rep.font_problems)} font của game thiếu ký tự tiếng Việt. "
                                    "Thay bằng font khác ngay?") == QMessageBox.Yes:
                self.fonts()

    def fonts(self):
        if not self.pipeline or not self._last_info:
            QMessageBox.information(self, "Cần quét trước", "Bấm \"Quét game\" trước để tìm font.")
            return
        bad = [p["path"] for p in self.pipeline.check_fonts(self._last_info)]
        if not bad:
            QMessageBox.information(self, "Font", "Không tìm thấy font rời nào thiếu chữ tiếng Việt. Nếu game vẫn "
                                    "hiện ô vuông, font nằm trong gói dữ liệu: hãy bật \"Bỏ dấu\" trong Cài đặt.")
            return
        start = str(system_vietnamese_fonts()[0]) if system_vietnamese_fonts() else ""
        src, _ = QFileDialog.getOpenFileName(self, "Chọn font có tiếng Việt (TTF/OTF)", start,
                                             "Font (*.ttf *.otf)")
        if src:
            n = self.pipeline.replace_fonts(bad, Path(src))
            QMessageBox.information(self, "Font", f"Đã thay {n} font (bản gốc đã sao lưu).")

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
        if QMessageBox.question(self, "Khôi phục", f"Khôi phục toàn bộ file gốc của {g.name}?") != QMessageBox.Yes:
            return
        self._run(lambda wk: Pipeline(g.name, g.path, g.key, self.s, log=wk.log.emit).restore(),
                  lambda r: None)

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


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("GameVietsub")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
