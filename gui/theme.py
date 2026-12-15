"""Màu sắc và stylesheet của app (giao diện tối, điểm nhấn đỏ - vàng)."""
from __future__ import annotations

BG = "#0f1115"          # nền cửa sổ
SURFACE = "#171a21"     # thẻ (card)
SURFACE_2 = "#1f232c"   # ô nhập, hàng chọn
BORDER = "#2a2f3a"
TEXT = "#e8eaf0"
MUTED = "#8b93a7"
ACCENT = "#e5484d"      # đỏ
ACCENT_HOVER = "#f2555a"
GOLD = "#f5b83d"        # vàng
GREEN = "#3fb950"
BLUE = "#4c9aff"
ORANGE = "#f0883e"
GRAY = "#6e7687"

# Màu theo tình trạng tiếng Việt (dùng cho huy hiệu trong bảng và ô lọc)
VN_COLORS = {"steam": GREEN, "free": BLUE, "paid": ORANGE, "none": GRAY, "unknown": GRAY, "pending": MUTED}

QSS = f"""
* {{ font-family: "Segoe UI", "Segoe UI Variable", sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#central {{ background: {BG}; }}
QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel#appName {{ font-size: 15pt; font-weight: 700; }}
QLabel#appSub, QLabel#muted, QLabel#path {{ color: {MUTED}; }}
QLabel#gameTitle {{ font-size: 18pt; font-weight: 700; }}
QLabel#sectionTitle {{ color: {MUTED}; font-size: 9pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#emptyTitle {{ font-size: 15pt; font-weight: 600; color: {TEXT}; }}
QLabel#emptyText {{ color: {MUTED}; font-size: 10.5pt; }}

QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: #272c37; border-color: #3a4150; }}
QPushButton:pressed {{ background: #14171d; }}
QPushButton:disabled {{ color: #555c6b; background: #161920; border-color: #20242c; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; padding: 9px 18px; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: #5a2a2c; color: #b9a1a2; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; color: {MUTED}; }}
QPushButton#ghost:hover {{ background: {SURFACE_2}; color: {TEXT}; border-color: {BORDER}; }}
QPushButton#danger {{ color: #ff8b8f; }}
QPushButton#chip {{ background: transparent; border: 1px solid {BORDER}; border-radius: 14px; padding: 4px 12px;
                    color: {MUTED}; }}
QPushButton#chip:hover {{ color: {TEXT}; border-color: #3a4150; }}
QPushButton#chip:checked {{ background: rgba(229,72,77,0.16); border-color: {ACCENT}; color: {TEXT}; }}

QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER};
    border-radius: 8px; padding: 6px 10px; selection-background-color: {ACCENT}; }}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#search {{ padding: 8px 12px; border-radius: 10px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; selection-background-color: #2b3140; }}
QPlainTextEdit#log {{ background: #0c0e12; border-radius: 10px; font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 9pt; color: #b8bfcf; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #3a4150; background: {SURFACE_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QTableWidget {{ background: transparent; border: none; gridline-color: transparent; outline: 0;
    selection-background-color: transparent; }}
QTableWidget::item {{ padding: 0 8px; border-bottom: 1px solid #1d2028; }}
QTableWidget::item:hover {{ background: #1b1f27; }}
QTableWidget::item:selected {{ background: #232835; color: {TEXT}; }}
QHeaderView {{ background: {SURFACE}; border: none; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 8px; font-weight: 600; font-size: 9pt; }}

QProgressBar {{ background: {SURFACE_2}; border: none; border-radius: 4px; height: 8px; text-align: center;
    color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 {ACCENT}, stop:1 {GOLD}); }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2c313c; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4150; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2c313c; border-radius: 4px; min-width: 30px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSplitter::handle {{ background: transparent; width: 10px; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}
QMessageBox {{ background: {SURFACE}; }}
QLabel#toast {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-left: 4px solid {GOLD}; border-radius: 10px;
    padding: 12px 16px; font-size: 10pt; }}
"""
