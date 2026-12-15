"""Thư mục dữ liệu của app (cấu hình, bộ nhớ dịch, bản sao lưu)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("GAMEVIETSUB_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def backups_dir() -> Path:
    p = data_dir() / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def tools_dir() -> Path:
    """Nơi người dùng tự đặt công cụ phụ (vd. repak.exe cho Unreal)."""
    p = data_dir() / "tools"
    p.mkdir(parents=True, exist_ok=True)
    return p
