"""Giao diện launcher (PySide6/Qt)."""
from __future__ import annotations

import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSplitter, QVBoxLayout, QWidget)

from vietsub import __version__
from vietsub.config import PRESETS, Settings, load_settings, save_settings
from vietsub.fonts import system_vietnamese_fonts
from vietsub.paths import data_dir, tools_dir
from vietsub.pipeline import Pipeline, glossary_path
from vietsub import updater
from vietsub.steam import Game, fetch_store_info, find_steam_root, sync_library, watch_paths

MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
PRESET_NAMES = {"chat_luong": "Chất lượng (Haiku + Opus 5.5)", "can_bang": "Cân bằng (Haiku + Sonnet 5.5)",
                "tiet_kiem": "Tiết kiệm tối đa (chỉ Haiku 5.5)"}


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


class MainWindow(QMainWindow):
    update_found = Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"GameVietsub {__version__} - Việt hóa game Steam")
        self.resize(1100, 700)
        self.s = load_settings()
        self.games: list[Game] = []
        self.pipeline: Pipeline | None = None
        self._thread: QThread | None = None
        self._last_info = None

        top = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Tìm game...")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)
        for text, fn in (("Làm mới", self.load_games), ("Thêm game thủ công", self.add_manual),
                         ("Cài đặt", self.open_settings), ("Cập nhật app", self.update_app)):
            b = QPushButton(text); b.clicked.connect(fn); top.addWidget(b)

        self.account = QLabel("")
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._select)

        right = QVBoxLayout()
        self.title = QLabel("Chọn một game ở bên trái")
        f = QFont(); f.setPointSize(14); f.setBold(True); self.title.setFont(f)
        self.path = QLabel(""); self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.engine = QLabel("")
        right.addWidget(self.title); right.addWidget(self.path); right.addWidget(self.engine)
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
        ll.addWidget(self.account); ll.addWidget(self.list, 1)
        split = QSplitter(); split.addWidget(lw); split.addWidget(rw); split.setSizes([320, 780])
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

    def _filter(self, keep: Game | None = None):
        keep = keep if isinstance(keep, Game) else self.current()
        q = self.search.text().lower()
        self.list.blockSignals(True)
        self.list.clear()
        for g in self.games:
            if q in g.name.lower():
                tag = "  (thêm tay)" if g.source == "manual" else ("" if g.installed else "  (đang tải/cập nhật)")
                it = QListWidgetItem(g.name + tag)
                it.setData(Qt.UserRole, g)
                self.list.addItem(it)
                if keep and g.path == keep.path:
                    self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        if keep and self.current() is None:
            self._select(-1)

    def current(self) -> Game | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _select(self, _row):
        g = self.current()
        self._last_info = None
        self.pipeline = None
        if g:
            self.title.setText(g.name)
            self.path.setText(str(g.path))
            self.engine.setText("Bấm \"Quét game\" để nhận diện engine và file chữ.")
        self._busy(False)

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
        msg = (f"{len(plan.items)} chuỗi khác nhau, {plan.from_tm} chuỗi lấy từ bộ nhớ dịch (miễn phí).\n"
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
