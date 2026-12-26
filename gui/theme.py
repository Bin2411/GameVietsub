"""Màu sắc và stylesheet của app (giao diện tối, nền trời sao, màu chủ đạo tím)."""
from __future__ import annotations

BG = "#060918"          # nền cửa sổ (tối hơn để các thẻ nổi lên)
SURFACE = "#10163a"     # thẻ (card)
SURFACE_2 = "#1b2352"   # ô nhập, ô số liệu
BORDER = "#36407c"
TEXT = "#f4f5ff"
MUTED = "#a9b1da"

# Hàng trong bảng game
ROW = "#0f1535"
ROW_ALT = "#131a40"
ROW_HOVER = "#20296a"
ROW_SELECTED = "#3a2a9c"   # tím: thấy ngay game đang chọn
GRID = "#232c5e"
ACCENT = "#7a4dff"      # tím (màu chủ đạo)
ACCENT_HOVER = "#9270ff"
ACCENT_2 = "#a78bff"    # tím nhạt: điểm cuối dải màu
RED = "#ef5a5f"         # chỉ dùng cho cảnh báo / lỗi
GOLD = "#f5b83d"        # vàng
GREEN = "#3fb950"
BLUE = "#4c8dff"
ORANGE = "#f0883e"
GRAY = "#98a1c8"

# Màu theo tình trạng tiếng Việt (dùng cho huy hiệu trong bảng và ô lọc)
VN_COLORS = {"steam": GREEN, "free": BLUE, "mod": ACCENT_2, "paid": ORANGE, "none": GRAY, "unknown": GRAY, "pending": MUTED}

QSS = f"""
* {{ font-family: "Segoe UI", "Segoe UI Variable", sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#central {{ background: {BG}; }}
QFrame#card {{ background: rgba(16,22,58,0.80); border: 1px solid rgba(143,156,255,0.22); border-radius: 10px; }}
QFrame#filterPopup {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#header {{ background: rgba(8,9,34,0.78); border: none; border-bottom: 1px solid rgba(255,255,255,0.14); }}
QFrame#floating {{ background: {SURFACE}; border: 1px solid {ACCENT}; border-radius: 14px; }}
QPushButton#nav {{ background: transparent; border: none; border-radius: 0; padding: 16px 28px; color: #cfd4f2;
    font-size: 10.5pt; font-weight: 700; letter-spacing: 1px; }}
QPushButton#nav[compact="true"] {{ padding: 16px 18px; }}
QPushButton#nav:hover, QPushButton#nav:checked {{ color: #ffffff; }}
QPushButton#nav:focus {{ color: {ACCENT_2}; }}
QPushButton#back {{ background: rgba(16,22,58,0.80); border-radius: 7px; padding: 5px 14px; font-weight: 600; }}
QPushButton#back:hover {{ background: {ACCENT}; border-color: {ACCENT}; }}
QLabel {{ background: transparent; }}
QLabel#appName {{ font-size: 13pt; font-weight: 700; }}
QLabel#appSub, QLabel#muted, QLabel#path {{ color: {MUTED}; }}
QLabel#gameTitle {{ font-size: 18pt; font-weight: 700; }}
QLabel#sectionTitle {{ color: {MUTED}; font-size: 9pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#emptyTitle {{ font-size: 15pt; font-weight: 600; color: {TEXT}; }}
QLabel#emptyText {{ color: {MUTED}; font-size: 10.5pt; }}

QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: #28327a; border-color: #5563b8; }}
QPushButton:pressed {{ background: #121840; }}
QPushButton:disabled {{ color: #666fa0; background: #10163a; border-color: #232c5e; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; padding: 9px 18px; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: #33287a; color: #a49bd8; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; color: {MUTED}; }}
QPushButton#ghost:hover {{ background: {SURFACE_2}; color: {TEXT}; border-color: {BORDER}; }}
QPushButton#danger {{ color: #ff9a9e; }}
QPushButton#chip {{ background: transparent; border: 1px solid {BORDER}; border-radius: 14px; padding: 4px 12px;
                    color: {MUTED}; }}
QPushButton#chip:hover {{ color: {TEXT}; border-color: #5563b8; }}
QPushButton#chip:checked {{ background: rgba(122,77,255,0.18); border-color: {ACCENT}; color: {TEXT}; }}

QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER};
    border-radius: 8px; padding: 6px 10px; selection-background-color: {ACCENT}; }}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#search {{ padding: 5px 12px; border-radius: 7px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; selection-background-color: #3a2a9c; }}
QPlainTextEdit#log {{ background: #080c22; border-radius: 10px; font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 9pt; color: #bcc4e8; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #5563b8; background: {SURFACE_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QTableWidget {{ background: {ROW}; border: 1px solid {GRID}; border-radius: 8px; gridline-color: {GRID}; outline: 0;
    selection-background-color: transparent; }}
QTableWidget::item {{ padding: 0 10px; border: none; }}
QHeaderView {{ background: {SURFACE_2}; border: none; }}
QTableCornerButton::section {{ background: {SURFACE_2}; border: none; border-right: 1px solid {GRID};
    border-bottom: 2px solid {ACCENT}; }}
QHeaderView::section {{ background: {SURFACE_2}; color: {TEXT}; border: none; border-right: 1px solid {GRID};
    border-bottom: 2px solid {ACCENT}; padding: 9px 10px; font-weight: 700; font-size: 9.5pt; }}
QHeaderView::section:hover {{ background: #28327a; }}
QHeaderView::section:vertical {{ background: {ROW_ALT}; color: {MUTED}; border: none; border-right: 1px solid {GRID};
    border-bottom: 1px solid {GRID}; padding: 0; font-weight: 600; font-size: 9pt; }}
QLabel#filterLabel {{ color: {MUTED}; font-size: 9pt; font-weight: 600; }}
QComboBox#filter {{ padding: 6px 10px; min-width: 120px; }}
QComboBox#filter:hover {{ border-color: #5563b8; }}
QPushButton#filterBtn {{ padding: 5px 14px; border-radius: 7px; font-weight: 600; }}
QPushButton#filterBtn::menu-indicator {{ width: 0; image: none; }}
QPushButton#filterBtn[active="true"] {{ background: rgba(122,77,255,0.20); border-color: {ACCENT}; color: #ffffff; }}
QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 28px 7px 28px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ROW_SELECTED}; color: #ffffff; }}
QMenu::item:disabled {{ color: {ACCENT}; font-size: 8.5pt; font-weight: 700; padding-top: 9px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 8px; }}
QMenu::indicator:checked {{ image: none; background: {ACCENT}; border-radius: 7px; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 3px solid transparent; border-radius: 0;
    padding: 6px 14px 8px 14px; color: {MUTED}; font-size: 10.5pt; font-weight: 600; }}
QPushButton#tab:hover {{ color: {TEXT}; }}
QPushButton#tab:checked {{ color: #ffffff; border-bottom-color: {ACCENT}; }}
QPushButton#bell {{ background: transparent; border: 1px solid {BORDER}; border-radius: 10px; padding: 7px 14px;
    color: {MUTED}; }}
QPushButton#bell:hover {{ background: {SURFACE_2}; color: {TEXT}; }}
QPushButton#bell[hasNew="true"] {{ background: rgba(122,77,255,0.22); border-color: {ACCENT}; color: #ffffff;
    font-weight: 700; }}
QFrame#panel {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#panel QFrame#card {{ background: #141b48; border: 1px solid #36407c; }}
QFrame#panel QLabel#gameTitle {{ font-size: 15pt; }}

QProgressBar {{ background: {SURFACE_2}; border: none; border-radius: 4px; height: 8px; text-align: center;
    color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 {ACCENT}, stop:1 {ACCENT_2}); }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #46519c; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #5563b8; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #46519c; border-radius: 4px; min-width: 30px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}
QMessageBox {{ background: {SURFACE}; }}
QLabel#toast {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-left: 4px solid {GOLD}; border-radius: 10px;
    padding: 12px 16px; font-size: 10pt; }}
"""
