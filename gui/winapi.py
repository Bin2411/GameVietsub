"""Các hàm Windows cho trợ lý trong game: phím tắt toàn cục, cửa sổ game đang mở, chụp màn hình.

Trên hệ điều hành khác các hàm trả về giá trị rỗng để app vẫn chạy (chỉ mở trợ lý bằng nút trong app).
"""
from __future__ import annotations

import sys
from pathlib import Path

IS_WIN = sys.platform == "win32"
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WDA_EXCLUDEFROMCAPTURE = 0x11

if IS_WIN:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.IsWindow.argtypes = (wintypes.HWND,)
    user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)


def foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0) if IS_WIN else 0


def window_title(hwnd: int) -> str:
    if not IS_WIN or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """(trái, trên, rộng, cao) theo điểm ảnh thật của màn hình."""
    if not IS_WIN or not hwnd:
        return None
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def window_process_path(hwnd: int) -> Path | None:
    """Đường dẫn file .exe của chương trình sở hữu cửa sổ (để biết đang chơi game nào)."""
    if not IS_WIN or not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return Path(buf.value)
    finally:
        kernel32.CloseHandle(h)
    return None


def focus_window(hwnd: int) -> bool:
    if not IS_WIN or not hwnd or not user32.IsWindow(hwnd):
        return False
    return bool(user32.SetForegroundWindow(hwnd))


def exclude_from_capture(hwnd: int) -> bool:
    """Cửa sổ trợ lý không lọt vào ảnh chụp màn hình (Windows 10 bản 2004 trở lên)."""
    if not IS_WIN or not hwnd:
        return False
    return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))


def register_hotkey(hwnd: int, hid: int, mods: int, vk: int) -> bool:
    if not IS_WIN:
        return False
    return bool(user32.RegisterHotKey(hwnd, hid, mods | MOD_NOREPEAT, vk))


def unregister_hotkey(hwnd: int, hid: int):
    if IS_WIN:
        user32.UnregisterHotKey(hwnd, hid)


def hotkey_id_of(message) -> int | None:
    """Mã phím tắt nếu thông điệp Windows là WM_HOTKEY."""
    if not IS_WIN:
        return None
    try:
        msg = wintypes.MSG.from_address(int(message))
    except (TypeError, ValueError):
        return None
    return int(msg.wParam) if msg.message == WM_HOTKEY else None


def game_for_exe(exe: Path | None, games) -> object | None:
    """Game trong thư viện có thư mục cài chứa file .exe đang chạy."""
    if exe is None:
        return None
    try:
        e = exe.resolve()
    except OSError:
        e = exe
    best = None
    for g in games:
        p = getattr(g, "path", None)
        if not p:
            continue
        try:
            e.relative_to(Path(p).resolve())
        except (ValueError, OSError):
            continue
        if best is None or len(str(p)) > len(str(best.path)):
            best = g
    return best


def monitor_of(hwnd: int) -> tuple[str, tuple[int, int, int, int]] | None:
    """(tên màn hình như "\\\\.\\DISPLAY1", (trái, trên, rộng, cao)) của màn hình chứa cửa sổ."""
    if not IS_WIN or not hwnd:
        return None

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.c_void_p)
    mon = user32.MonitorFromWindow(hwnd, 2)                      # MONITOR_DEFAULTTONEAREST
    info = MONITORINFOEX(); info.cbSize = ctypes.sizeof(MONITORINFOEX)
    if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return None
    r = info.rcMonitor
    return info.szDevice, (r.left, r.top, r.right - r.left, r.bottom - r.top)
