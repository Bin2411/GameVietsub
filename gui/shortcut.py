"""Tạo lối tắt (shortcut) mở app ngoài Desktop, kèm biểu tượng của app."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
from pathlib import Path

from vietsub.paths import data_dir

APP_ROOT = Path(__file__).resolve().parent.parent
SHORTCUT_NAME = "GameVietsub"


def desktop_dir() -> Path:
    """Thư mục Desktop thật của người dùng (kể cả khi OneDrive chuyển Desktop đi nơi khác)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:  # CSIDL_DESKTOPDIRECTORY
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Desktop"


ICON_VERSION = 2          # tăng khi đổi logo: tên file mới buộc Windows bỏ ảnh cũ trong bộ nhớ đệm


def _bmp_frame(img) -> bytes:
    """Một khung ảnh .ico dạng bitmap 32-bit (BGRA, dòng dưới lên trên) - mọi phần của Windows đều đọc được."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_ARGB32)          # trên máy little-endian: B, G, R, A
    n = img.width()
    rows = [bytes(img.constBits())[y * img.bytesPerLine(): y * img.bytesPerLine() + n * 4] for y in range(n)]
    head = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, n * n * 4, 0, 0, 0, 0)
    mask = b"\0" * (((n + 31) // 32) * 4 * n)                # độ trong suốt đã nằm trong kênh alpha
    return head + b"".join(reversed(rows)) + mask


def write_ico(path: Path, sizes=(16, 20, 24, 32, 40, 48, 64, 96, 128, 256)) -> Path:
    """Ghi file .ico nhiều kích thước từ biểu tượng vẽ bằng Qt: cỡ nhỏ dạng bitmap, cỡ 256 dạng PNG."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from .widgets import paint_logo
    frames = []
    for n in sizes:
        pm = paint_logo(n)
        if n >= 256:
            ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly)
            pm.save(buf, "PNG")
            frames.append((n, bytes(ba)))
        else:
            frames.append((n, _bmp_frame(pm.toImage())))
    head = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries, blobs = b"", b""
    for n, data in frames:
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head + entries + blobs)
    return path


def icon_path() -> Path:
    p = data_dir() / f"GameVietsub-{ICON_VERSION}.ico"
    if not p.exists() or p.stat().st_size < 1000:
        write_ico(p)
        for old in data_dir().glob("GameVietsub*.ico"):      # dọn file biểu tượng cũ
            if old != p:
                try:
                    old.unlink()
                except OSError:
                    pass
    return p


def refresh_shell_icons():
    """Báo cho Windows Explorer vẽ lại biểu tượng (không cần khởi động lại máy)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)   # SHCNE_ASSOCCHANGED
        except Exception:
            pass


def set_app_id():
    """Đặt mã ứng dụng riêng để thanh taskbar hiện logo GameVietsub thay vì biểu tượng Python."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameVietsub.App")
        except Exception:
            pass


def launch_target() -> tuple[str, str, str]:
    """(chương trình, tham số, thư mục làm việc) để mở app không hiện cửa sổ dòng lệnh."""
    if getattr(sys, "frozen", False):                        # bản .exe đóng gói
        exe = Path(sys.executable)
        return str(exe), "", str(exe.parent)
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    return str(pyw if pyw.exists() else py), f'"{APP_ROOT / "run_app.py"}"', str(APP_ROOT)


def create_desktop_shortcut(folder: Path | None = None, run=subprocess.run) -> Path:
    folder = Path(folder) if folder else desktop_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target, args, workdir = launch_target()
    if sys.platform == "win32":
        lnk = folder / f"{SHORTCUT_NAME}.lnk"
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:GV_LNK);"
              "$s.TargetPath=$env:GV_TARGET;$s.Arguments=$env:GV_ARGS;$s.WorkingDirectory=$env:GV_DIR;"
              "$s.IconLocation=$env:GV_ICON+',0';$s.Description='GameVietsub - Việt hóa game Steam';$s.Save()")
        env = {**os.environ, "GV_LNK": str(lnk), "GV_TARGET": target, "GV_ARGS": args, "GV_DIR": workdir,
               "GV_ICON": str(icon_path())}
        r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                env=env, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or (run is subprocess.run and not lnk.exists()):
            raise OSError((r.stderr or r.stdout or "không tạo được lối tắt").strip()[:300])
        refresh_shell_icons()
        return lnk
    # Linux: file .desktop; macOS: tạo script .command
    png = data_dir() / "GameVietsub.png"
    if not png.exists():
        from .widgets import paint_logo
        paint_logo(256).save(str(png))
    if sys.platform == "darwin":
        f = folder / f"{SHORTCUT_NAME}.command"
        f.write_text(f'#!/bin/sh\ncd "{workdir}"\n"{target}" {args}\n', encoding="utf-8")
    else:
        f = folder / f"{SHORTCUT_NAME}.desktop"
        f.write_text("[Desktop Entry]\nType=Application\nName=GameVietsub\nComment=Việt hóa game Steam\n"
                     f'Exec="{target}" {args}\nPath={workdir}\nIcon={png}\nTerminal=false\n', encoding="utf-8")
    f.chmod(0o755)
    return f


def shortcut_exists(folder: Path | None = None) -> bool:
    folder = Path(folder) if folder else desktop_dir()
    return any((folder / f"{SHORTCUT_NAME}{ext}").exists() for ext in (".lnk", ".desktop", ".command"))


def upgrade_existing_shortcut() -> bool:
    """Lối tắt tạo bởi bản cũ (biểu tượng cũ) thì tạo lại cho đúng logo mới. Trả về True nếu đã làm mới."""
    if sys.platform != "win32" or not shortcut_exists():
        return False
    if (data_dir() / f"GameVietsub-{ICON_VERSION}.ico").exists():
        return False
    try:
        create_desktop_shortcut()
        return True
    except Exception:
        return False
