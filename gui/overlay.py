"""Cửa sổ trợ lý nổi trên game: bấm Ctrl+Shift+G khi đang chơi để hỏi, kèm ảnh chụp màn hình game;
Ctrl+Shift+T để dịch ngay chữ đang hiện trên màn hình game sang tiếng Việt.

Hoạt động với game chạy ở chế độ cửa sổ hoặc "toàn màn hình không viền" (Borderless / Windowed Fullscreen).
Game chạy "toàn màn hình độc quyền" (Exclusive Fullscreen) sẽ che mất mọi cửa sổ khác: đổi sang Borderless.
"""
from __future__ import annotations

import base64
import threading
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizeGrip, QVBoxLayout, QWidget)

from . import theme, winapi

MAX_SIDE = 1568            # cạnh dài tối đa của ảnh gửi cho AI (lớn hơn cũng bị thu nhỏ, chỉ tốn thêm tiền)
MAX_IMAGES = 4
HOTKEY_TEXT = "Ctrl+Shift+G"
TRANSLATE_HOTKEY_TEXT = "Ctrl+Shift+T"


# ---------------------------------------------------------------- chụp màn hình

def grab_window(hwnd: int) -> QImage | None:
    """Chụp vùng cửa sổ game (cả màn hình nếu không xác định được cửa sổ)."""
    screens = QGuiApplication.screens()
    if not screens:
        return None
    mon = winapi.monitor_of(hwnd) if hwnd else None
    screen = QGuiApplication.primaryScreen()
    if mon:
        screen = next((s for s in screens if s.name() == mon[0]), screen)
    pm = screen.grabWindow(0)
    if pm.isNull():
        return None
    img = pm.toImage()
    rect = winapi.window_rect(hwnd) if hwnd else None
    if mon and rect:
        mx, my, mw, mh = mon[1]
        k = img.width() / mw if mw else 1.0
        x, y, w, h = rect
        crop = QRect(round((x - mx) * k), round((y - my) * k), round(w * k), round(h * k)).intersected(img.rect())
        if crop.width() > 200 and crop.height() > 150:
            img = img.copy(crop)
    return img


def to_jpeg(img: QImage, max_side: int = MAX_SIDE, quality: int = 85) -> bytes:
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format_RGB888)
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPEG", quality)
    return bytes(ba)


# ---------------------------------------------------------------- phím tắt toàn cục

class GlobalHotkey(QWidget):
    """Đăng ký một phím tắt dùng được cả khi đang ở trong game (Windows)."""
    activated = Signal()

    def __init__(self, mods: int = winapi.MOD_CONTROL | winapi.MOD_SHIFT, vk: int = ord("G"), hid: int = 0xB17):
        super().__init__(None, Qt.Tool)
        self.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.hid, self.mods, self.vk = hid, mods, vk
        self.ok = False

    def register(self) -> bool:
        if not self.ok:
            self.ok = winapi.register_hotkey(int(self.winId()), self.hid, self.mods, self.vk)
        return self.ok

    def unregister(self):
        if self.ok:
            winapi.unregister_hotkey(int(self.winId()), self.hid)
            self.ok = False

    def nativeEvent(self, event_type, message):
        if winapi.hotkey_id_of(message) == self.hid:
            self.activated.emit()
            return True, 0
        return False, 0


# ---------------------------------------------------------------- khung chat

class Bubble(QFrame):
    def __init__(self, role: str, text: str = "", images: list[QPixmap] | None = None):
        super().__init__()
        self.role = role
        mine = role == "user"
        self.setStyleSheet(f"QFrame {{ background: {theme.ACCENT if mine else theme.SURFACE_2};"
                           f" border-radius: 12px; }} QLabel {{ background: transparent; color: "
                           f"{'#ffffff' if mine else theme.TEXT}; }}")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 8, 12, 8); lay.setSpacing(6)
        if images:
            row = QHBoxLayout(); row.setSpacing(4)
            for pm in images:
                t = QLabel(); t.setPixmap(pm.scaled(120, 68, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                row.addWidget(t)
            row.addStretch(1)
            lay.addLayout(row)
        self.label = QLabel(); self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.MarkdownText)
        self.label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.label.setOpenExternalLinks(True)
        lay.addWidget(self.label)
        self.meta = QLabel(""); self.meta.setStyleSheet(f"color: {theme.MUTED}; font-size: 8pt;")
        self.meta.hide()
        lay.addWidget(self.meta)
        self.set_text(text)

    def set_text(self, text: str):
        self.label.setText(text)
        self.label.setVisible(bool(text))

    def set_meta(self, text: str):
        self.meta.setText(text); self.meta.setVisible(bool(text))


class HelperOverlay(QWidget):
    chunk = Signal(str)
    finished = Signal(object, str)           # HelperReply | None, lỗi
    retrying = Signal(int, str)              # lần thử lại, lỗi vừa gặp (mạng chập chờn: tự gửi lại câu hỏi)

    def __init__(self, settings, games=lambda: [], helper_factory=None, session_path=None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.s = settings
        self.games = games
        self.helper_factory = helper_factory
        self.helper = None
        if session_path is None:
            from vietsub.paths import data_dir
            session_path = data_dir() / "helper_session.json"
        self.session_path = session_path      # phiên trò chuyện lưu lại tới khi bấm "Kết thúc"
        self.shown: list[dict] = []           # tin hiện trong khung chat (vai, chữ, dòng phụ, ảnh thu nhỏ)
        self._saved: dict | None = None       # phiên đọc từ file, nạp vào trợ lý khi hỏi câu đầu tiên
        self.prev_hwnd = 0
        self.game_name = ""
        self.pending: list[tuple[bytes, QPixmap]] = []
        self._busy = False
        self._cancel = False
        self._answer = ""
        self._bubble: Bubble | None = None
        self._drag: QPoint | None = None
        self._placed = False
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("Trợ lý GameVietsub")
        self.resize(430, 600)
        self.setMinimumSize(340, 380)

        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame(); panel.setObjectName("overlay")
        panel.setStyleSheet(f"QFrame#overlay {{ background: rgba(14, 17, 23, 242); border: 1px solid {theme.BORDER};"
                            " border-radius: 14px; }")
        outer.addWidget(panel)
        lay = QVBoxLayout(panel); lay.setContentsMargins(12, 10, 12, 10); lay.setSpacing(8)

        # --- thanh tiêu đề (kéo để di chuyển)
        head = QHBoxLayout(); head.setSpacing(6)
        self.title = QLabel("🎮  Trợ lý chơi game"); self.title.setStyleSheet("font-size: 11pt; font-weight: 800;")
        self.sub = QLabel(""); self.sub.setStyleSheet(f"color: {theme.MUTED}; font-size: 8.5pt;")
        tcol = QVBoxLayout(); tcol.setSpacing(0); tcol.addWidget(self.title); tcol.addWidget(self.sub)
        head.addLayout(tcol, 1)
        self.btn_min = self._tool("—", f"Thu nhỏ: ẩn cửa sổ, giữ nguyên cuộc trò chuyện (Esc hoặc {HOTKEY_TEXT})",
                                  self.dismiss)
        self.btn_end = QPushButton("Kết thúc")
        self.btn_end.setToolTip("Kết thúc và xóa cuộc trò chuyện này (lần sau mở là cuộc mới)")
        self.btn_end.setCursor(Qt.PointingHandCursor); self.btn_end.setFixedHeight(26)
        self.btn_end.setStyleSheet(f"QPushButton {{ background: transparent; border: 1px solid {theme.BORDER};"
                                   f" border-radius: 8px; color: {theme.MUTED}; font-size: 8.5pt; padding: 0 10px;"
                                   f" min-width: 0; }} QPushButton:hover {{ color: #ffffff; border-color: {theme.RED};"
                                   f" background: {theme.RED}; }}")
        self.btn_end.clicked.connect(self.end_chat)
        head.addWidget(self.btn_end); head.addWidget(self.btn_min)
        lay.addLayout(head)

        # --- tin nhắn
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        box = QWidget(); self.msgs = QVBoxLayout(box); self.msgs.setContentsMargins(0, 0, 4, 0); self.msgs.setSpacing(8)
        self.msgs.addStretch(1)
        self.scroll.setWidget(box)
        lay.addWidget(self.scroll, 1)

        # --- ảnh đính kèm chờ gửi
        self.attach_row = QHBoxLayout(); self.attach_row.setSpacing(6)
        self.attach_box = QWidget(); self.attach_box.setLayout(self.attach_row); self.attach_box.hide()
        lay.addWidget(self.attach_box)

        # --- ô nhập
        self.input = QPlainTextEdit(); self.input.setPlaceholderText("Hỏi gì cũng được, vd: “làm sao mở cánh cửa này?”")
        self.input.setFixedHeight(64)
        self.input.setStyleSheet(f"QPlainTextEdit {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
                                 " border-radius: 10px; padding: 6px; }")
        self.input.installEventFilter(self)
        lay.addWidget(self.input)
        brow = QHBoxLayout(); brow.setSpacing(6)
        self.btn_shot = QPushButton("📷  Chụp màn hình"); self.btn_shot.setToolTip("Chụp màn hình game kèm câu hỏi")
        self.btn_img = QPushButton("🖼"); self.btn_img.setToolTip("Gửi ảnh có sẵn trên máy (hoặc Ctrl+V để dán ảnh)")
        self.btn_send = QPushButton("Gửi  ➤"); self.btn_send.setObjectName("primary")
        self.btn_tr = QPushButton("🌐  Dịch màn hình")
        self.btn_tr.setToolTip(f"Chụp màn hình game và dịch toàn bộ chữ đang hiện sang tiếng Việt "
                               f"({TRANSLATE_HOTKEY_TEXT} khi đang chơi)")
        for b in (self.btn_shot, self.btn_img, self.btn_send, self.btn_tr):
            b.setCursor(Qt.PointingHandCursor)
        self.btn_tr.clicked.connect(self.translate_screen)
        self.btn_shot.clicked.connect(self.capture_now)
        self.btn_img.clicked.connect(self.attach_file)
        self.btn_send.clicked.connect(self.send)
        self.btn_shot.setText("📷  Chụp")
        brow.addWidget(self.btn_tr); brow.addWidget(self.btn_shot); brow.addWidget(self.btn_img); brow.addStretch(1)
        brow.addWidget(self.btn_send)
        grip = QSizeGrip(self); grip.setFixedSize(14, 14)
        brow.addWidget(grip, 0, Qt.AlignBottom | Qt.AlignRight)
        lay.addLayout(brow)

        self.chunk.connect(self._on_chunk)
        self.finished.connect(self._on_finished)
        self.retrying.connect(self._on_retrying)
        self._flush = QTimer(self); self._flush.setInterval(70); self._flush.timeout.connect(self._render_answer)
        self._welcome()
        self._restore_session()
        # nạp sẵn thư viện gọi AI ở luồng nền (lần đầu mất vài giây) để câu hỏi đầu tiên trả lời nhanh
        threading.Thread(target=lambda: __import__("anthropic"), daemon=True).start()

    # ---------------------------------------------------------------- lưu / nạp phiên
    def _restore_session(self):
        from vietsub.helper import load_session
        d = load_session(self.session_path)
        if not d:
            return
        self._saved = d
        self.game_name = d.get("game", "") or self.game_name
        if self.game_name:
            self.sub.setText(f"Đang chơi: {self.game_name}")
        for it in d["shown"]:
            pms = []
            for b64 in it.get("thumbs", []):
                pm = QPixmap()
                pm.loadFromData(base64.b64decode(b64))
                pms.append(pm)
            b = Bubble(it.get("role", "assistant"), it.get("text", ""), pms)
            b.set_meta(it.get("meta", ""))
            self._add(b)
        self.shown = list(d["shown"])
        self._add(Bubble("assistant", "_Đã mở lại cuộc trò chuyện trước. Bấm **Kết thúc** để bắt đầu cuộc mới._"))

    def _remember(self, role: str, text: str, meta: str = "", pixmaps=()):
        thumbs = []
        for pm in pixmaps:
            buf = QBuffer(); buf.open(QIODevice.WriteOnly)
            pm.scaled(240, 135, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(buf, "JPEG", 70)
            thumbs.append(base64.b64encode(bytes(buf.data())).decode())
        self.shown.append({"role": role, "text": text, "meta": meta, "thumbs": thumbs})

    def _save_session(self):
        from vietsub.helper import save_session
        try:
            save_session(self.session_path, self.helper, self.shown, self.game_name)
        except (OSError, TypeError, ValueError):
            pass

    def _tool(self, text, tip, fn):
        b = QPushButton(text); b.setToolTip(tip); b.setFixedSize(30, 28); b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(f"QPushButton {{ background: transparent; border: none; color: {theme.MUTED};"
                        " font-size: 12pt; padding: 0; min-width: 0; } QPushButton:hover { color: #ffffff; }")
        b.clicked.connect(fn)
        return b

    def _welcome(self):
        self._add(Bubble("assistant", f"Chào bạn! Bị kẹt ở đâu cứ hỏi mình nhé. Khi đang chơi, bấm **{HOTKEY_TEXT}** "
                                      "để mở/ẩn cửa sổ này"
                                      + (" (mình sẽ tự chụp màn hình game để xem bạn đang ở đâu)."
                                         if self.s.helper_auto_screenshot else ".")
                                      + f"\n\nGame chưa có tiếng Việt? Bấm **{TRANSLATE_HOTKEY_TEXT}** hoặc nút "
                                        "**🌐 Dịch màn hình** để dịch ngay chữ đang hiện trong game."))

    # ---------------------------------------------------------------- hiện / ẩn
    def toggle(self):
        if self.isVisible() and self.isActiveWindow():
            self.dismiss()
        else:
            self.summon(from_hotkey=True)

    def summon(self, from_hotkey: bool = False):
        fg = winapi.foreground_window()
        own = {int(w.winId()) for w in QApplication.topLevelWidgets() if w.isVisible()}
        if fg and fg not in own:
            self.prev_hwnd = fg
            self._detect_game(fg)
            if from_hotkey and self.s.helper_auto_screenshot and not self._busy:
                self._attach_capture()
        self._place()
        self.show(); self.raise_(); self.activateWindow()
        winapi.exclude_from_capture(int(self.winId()))
        winapi.focus_window(int(self.winId()))
        self.input.setFocus()

    def dismiss(self):
        self.hide()
        if self.prev_hwnd:
            winapi.focus_window(self.prev_hwnd)                # trả bàn phím lại cho game

    def _place(self):
        if self._placed:
            return
        rect = winapi.window_rect(self.prev_hwnd) if self.prev_hwnd else None
        scr = QGuiApplication.primaryScreen().availableGeometry()
        if rect:
            dpr = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0
            s = QGuiApplication.screenAt(QPoint(int((rect[0] + rect[2] / 2) / dpr), int((rect[1] + rect[3] / 2) / dpr)))
            if s:
                scr = s.availableGeometry()
        self.move(scr.right() - self.width() - 24, scr.bottom() - self.height() - 24)
        self._placed = True

    def _detect_game(self, hwnd: int):
        g = winapi.game_for_exe(winapi.window_process_path(hwnd), self.games())
        name = getattr(g, "name", "") or winapi.window_title(hwnd)
        if name and name != self.game_name:
            if self.helper and self.helper.turns:
                self.new_chat()                                # đổi game: cuộc trò chuyện mới
            self.game_name = name
        self.sub.setText(f"Đang chơi: {self.game_name}" if self.game_name else "")

    # ---------------------------------------------------------------- ảnh
    def _attach(self, img: QImage | None):
        if img is None or img.isNull():
            return
        if len(self.pending) >= MAX_IMAGES:
            self.pending.pop(0)
        self.pending.append((to_jpeg(img), QPixmap.fromImage(img)))
        self._render_pending()

    def _attach_capture(self):
        self._attach(grab_window(self.prev_hwnd))

    def _capture_then(self, fn):
        """Chụp màn hình game rồi gọi fn(). Cửa sổ trợ lý không lọt vào ảnh; máy cũ thì tạm ẩn rồi chụp."""
        if winapi.exclude_from_capture(int(self.winId())) or not self.isVisible():
            self._attach_capture()
            fn()
            return
        self.hide()
        QTimer.singleShot(220, lambda: (self._attach_capture(), self.show(), self.activateWindow(), fn()))

    def translate_screen(self):
        """Dịch toàn bộ chữ đang hiện trên màn hình game (cho game chưa có bản Việt hóa)."""
        if self._busy:
            return
        if not self.prev_hwnd:
            self._add(Bubble("assistant", "Mở game lên rồi bấm **" + TRANSLATE_HOTKEY_TEXT + "** khi đang chơi để "
                                          "mình chụp và dịch chữ trên màn hình game nhé."))
            return
        self.pending = []
        self._render_pending()

        def go():
            if not self.pending:
                self._add(Bubble("assistant", "⚠ Không chụp được màn hình game. Thử chuyển game sang chế độ "
                                              "cửa sổ hoặc Borderless rồi bấm lại."))
                return
            from vietsub.helper import SCREEN_TRANSLATE
            self.send(SCREEN_TRANSLATE, shown="🌐 Dịch chữ trên màn hình")

        self._capture_then(go)

    def summon_translate(self):
        """Phím tắt dịch màn hình: hiện trợ lý (không tự chụp thêm) rồi dịch ngay."""
        self.summon(from_hotkey=False)
        self.translate_screen()

    def capture_now(self):
        """Nút "Chụp màn hình": cửa sổ trợ lý đã được loại khỏi ảnh chụp; máy cũ thì tạm ẩn rồi chụp."""
        if winapi.exclude_from_capture(int(self.winId())):
            self._attach_capture()
            return
        self.hide()
        QTimer.singleShot(220, lambda: (self._attach_capture(), self.show(), self.activateWindow()))

    def attach_file(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn ảnh", "", "Ảnh (*.png *.jpg *.jpeg *.webp *.bmp)")
        for p in paths[:MAX_IMAGES]:
            self._attach(QImage(p))

    def _render_pending(self):
        while self.attach_row.count():
            it = self.attach_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, (_, pm) in enumerate(self.pending):
            cell = QFrame(); cl = QHBoxLayout(cell); cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(0)
            t = QLabel(); t.setPixmap(pm.scaled(96, 54, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            x = QPushButton("✕"); x.setFixedSize(20, 20); x.setToolTip("Bỏ ảnh này")
            x.setStyleSheet(f"QPushButton {{ background: {theme.RED}; color: white; border: none; border-radius: 10px;"
                            " font-size: 8pt; font-weight: 800; padding: 0; min-width: 0; min-height: 0; }")
            x.clicked.connect(lambda _=False, k=i: self._drop_image(k))
            cl.addWidget(t); cl.addWidget(x, 0, Qt.AlignTop)
            self.attach_row.addWidget(cell)
        self.attach_row.addStretch(1)
        self.attach_box.setVisible(bool(self.pending))

    def _drop_image(self, i: int):
        if 0 <= i < len(self.pending):
            self.pending.pop(i)
            self._render_pending()

    # ---------------------------------------------------------------- bàn phím
    def eventFilter(self, obj, ev):
        if obj is self.input and ev.type() == ev.Type.KeyPress:
            if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not ev.modifiers() & Qt.ShiftModifier:
                self.send(); return True
            if ev.key() == Qt.Key_Escape:
                self.dismiss(); return True
            if ev.matches(QKeySequence.Paste):
                img = QApplication.clipboard().image()
                if not img.isNull():
                    self._attach(img); return True
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and ev.position().y() < 52:
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            self.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev):
        self._drag = None

    # ---------------------------------------------------------------- hỏi đáp
    def _add(self, w: QWidget):
        self.msgs.insertWidget(self.msgs.count() - 1, w)
        QTimer.singleShot(30, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def _ensure_helper(self) -> bool:
        if self.helper is not None:
            return True
        try:
            if self.helper_factory:
                self.helper = self.helper_factory()
            else:
                from vietsub.helper import GameHelper
                self.helper = GameHelper(self.s)
            self.helper.reset(self.game_name)
            if self._saved:                                   # hỏi tiếp cuộc trò chuyện đã lưu
                self.helper.messages = list(self._saved.get("messages") or [])
                self.helper.spent = float(self._saved.get("spent") or 0.0)
                self._saved = None
            return True
        except Exception as e:
            self._add(Bubble("assistant", f"⚠ Chưa kết nối được AI: {e}\n\nVào **Cài đặt** để nhập API key của Claude."))
            return False

    def send(self, text: str | None = None, shown: str | None = None):
        """Gửi câu hỏi trong ô nhập (hoặc text cho sẵn, vd. yêu cầu dịch màn hình; shown: chữ hiện trong khung chat)."""
        typed = text is None or isinstance(text, bool)          # bấm nút "Gửi" (clicked truyền vào bool)
        text = self.input.toPlainText().strip() if typed else text
        if self._busy or (not text and not self.pending):
            return
        if not self._ensure_helper():
            return
        images = [b for b, _ in self.pending]
        shown_text = text if typed or shown is None else shown
        self._add(Bubble("user", shown_text, [pm for _, pm in self.pending]))
        self._remember("user", shown_text, pixmaps=[pm for _, pm in self.pending])
        if typed:
            self.input.clear()
        self.pending = []; self._render_pending()
        self._bubble = Bubble("assistant", "")
        self._bubble.set_meta("Đang suy nghĩ…")
        self._add(self._bubble)
        self._answer = ""
        self._busy = True; self._cancel = False
        self.btn_send.setEnabled(False); self.btn_tr.setEnabled(False)
        self._flush.start()
        helper, game = self.helper, self.game_name

        def work():
            from vietsub import helper as hp
            attempt = 0
            while True:                       # mạng / máy chủ lỗi tạm thời: cứ 5 giây gửi lại câu hỏi tới khi có trả lời
                try:
                    rep = helper.ask(text, images, game, on_text=self.chunk.emit, cancelled=lambda: self._cancel)
                    self.finished.emit(rep, "")
                    return
                except (RuntimeError, TypeError) as e:
                    if "deleted" in str(e) or "Internal C++ object" in str(e):
                        return
                    err = e
                except Exception as e:
                    err = e
                if self._cancel or not hp.is_transient(err):
                    self._emit_error(err)
                    return
                attempt += 1
                try:
                    self.retrying.emit(attempt, friendly_error(err))
                except (RuntimeError, TypeError):
                    return
                end = time.monotonic() + hp.RETRY_DELAY
                while time.monotonic() < end and not self._cancel:
                    time.sleep(0.1)
                if self._cancel:
                    self._emit_error(err)
                    return

        threading.Thread(target=work, daemon=True).start()

    def _emit_error(self, e: Exception):
        try:
            self.finished.emit(None, friendly_error(e))
        except (RuntimeError, TypeError):
            pass

    def _on_chunk(self, t: str):
        self._answer += t
        if self._bubble and self._bubble.meta.text() != "Đang trả lời…":
            self._bubble.set_meta("Đang trả lời…")

    def _on_retrying(self, attempt: int, error: str):
        from vietsub.helper import RETRY_DELAY
        self._answer = ""                   # phần trả lời dở dang trước khi mất mạng: bỏ, chờ câu trả lời mới
        if self._bubble is not None:
            try:
                self._bubble.set_text("")
                self._bubble.set_meta(f"⚠ {error} Tự gửi lại sau {RETRY_DELAY} giây (lần {attempt})… "
                                      "Bấm Kết thúc để thôi.")
            except RuntimeError:
                pass

    def _render_answer(self):
        if self._bubble is not None and self._answer:
            self._bubble.set_text(self._answer)
            sb = self.scroll.verticalScrollBar(); sb.setValue(sb.maximum())

    def _on_finished(self, rep, error: str):
        self._flush.stop()
        self._busy = False
        self.btn_send.setEnabled(True); self.btn_tr.setEnabled(True)
        b = self._bubble
        if b is None or (rep is None and self._cancel):      # đã bấm Kết thúc: khung chat cũ đã xóa
            return
        if rep is None:
            b.set_text(self._answer + ("\n\n" if self._answer else "") + f"⚠ {error}")
            b.set_meta("")
            self._remember("assistant", b.label.text())
        else:
            b.set_text(rep.text or self._answer or "…")
            vnd = rep.usd * 26000
            meta = f"≈ {vnd:,.0f}₫".replace(",", ".") + (f" · tra web {rep.searches} lần" if rep.searches else "")
            b.set_meta(meta)
            self._remember("assistant", b.label.text(), meta)
            if self.helper and self.helper.turns >= 30:
                self._add(Bubble("assistant", "Cuộc trò chuyện đã khá dài, bấm **Kết thúc** để bắt đầu cuộc mới cho "
                                              "nhanh và đỡ tốn hơn."))
        self._save_session()
        sb = self.scroll.verticalScrollBar(); QTimer.singleShot(30, lambda: sb.setValue(sb.maximum()))

    def new_chat(self):
        """Xóa cuộc trò chuyện (cả bản đã lưu) và bắt đầu cuộc mới."""
        from vietsub.helper import clear_session
        if self._busy:
            self._cancel = True
        while self.msgs.count() > 1:
            it = self.msgs.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if self.helper:
            self.helper.reset(self.game_name)
        self.shown, self._saved = [], None
        clear_session(self.session_path)
        self._welcome()

    def end_chat(self):
        """Nút "Kết thúc": xóa phiên rồi ẩn cửa sổ (Thu nhỏ thì giữ phiên)."""
        self.new_chat()
        self.dismiss()


def friendly_error(e: Exception) -> str:
    try:
        import anthropic
    except ImportError:
        return str(e)
    if isinstance(e, anthropic.AuthenticationError):
        return "API key không hợp lệ hoặc chưa có. Vào Cài đặt để nhập API key của Claude."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "API key không có quyền dùng model này."
    if isinstance(e, anthropic.RateLimitError):
        return "Đang bị giới hạn số lượt gọi, thử lại sau ít phút."
    if isinstance(e, anthropic.APIConnectionError):
        return "Không kết nối được tới máy chủ AI, kiểm tra mạng."
    if isinstance(e, anthropic.APIStatusError):
        return f"Máy chủ AI báo lỗi ({e.status_code}): {getattr(e, 'message', e)}"[:300]
    if "api_key" in str(e).lower() or "credentials" in str(e).lower() or "auth" in str(e).lower():
        return "Chưa có API key của Claude. Vào Cài đặt để nhập."
    return str(e)[:300]
