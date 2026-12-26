"""Tự cập nhật app từ GitHub Releases.

- Chỉ tải từ github.com qua HTTPS, kiểm tra SHA-256 với file SHA256SUMS.txt của cùng bản phát hành.
- Chỉ thay mã app trong thư mục cài app. Không động tới %APPDATA%\\GameVietsub (cài đặt, API key,
  bộ nhớ dịch, bản sao lưu), nên cập nhật không làm mất dữ liệu của người dùng.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .paths import data_dir
from .update_source import ASSET_SOURCE, ASSET_SUMS, ASSET_WINDOWS, UPDATE_REPO

_ALLOWED_HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com",
                  "release-assets.githubusercontent.com", "codeload.github.com"}
# Những gì bản mã nguồn được phép ghi đè trong thư mục app
_SOURCE_ITEMS = ("vietsub", "gui", "run_app.py", "requirements.txt", "requirements-dev.txt", "README.md", "CHANGELOG.md",
                 "run.bat", "build_exe.bat", ".gitignore")


def parse_version(v: str) -> tuple[int, ...]:
    v = v.strip().lstrip("vV")
    parts = []
    for p in v.split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    return Path(sys.executable).parent if is_frozen() else Path(__file__).resolve().parents[1]


@dataclass
class Release:
    version: str
    notes: str
    asset_url: str
    asset_name: str
    sums_url: str | None


def _get(url: str, timeout: float = 30.0) -> bytes:
    host = urllib.parse.urlparse(url).hostname or ""
    if urllib.parse.urlparse(url).scheme != "https" or host not in _ALLOWED_HOSTS:
        raise ValueError(f"Địa chỉ cập nhật không hợp lệ: {host}")
    req = urllib.request.Request(url, headers={"User-Agent": f"GameVietsub/{__version__}",
                                               "Accept": "application/octet-stream, application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = urllib.parse.urlparse(r.geturl()).hostname or ""
        if final not in _ALLOWED_HOSTS:
            raise ValueError(f"Bị chuyển hướng tới máy chủ lạ: {final}")
        return r.read()


def check(repo: str = UPDATE_REPO) -> Release | None:
    """Trả về bản mới hơn bản đang chạy, hoặc None."""
    if not repo:
        raise RuntimeError("App chưa được cấu hình kho cập nhật (UPDATE_REPO).")
    data = json.loads(_get(f"https://api.github.com/repos/{repo}/releases/latest"))
    tag = data.get("tag_name", "")
    if parse_version(tag) <= parse_version(__version__):
        return None
    want = ASSET_WINDOWS if is_frozen() else ASSET_SOURCE
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    if want not in assets:
        raise RuntimeError(f"Bản {tag} chưa có file {want}.")
    return Release(tag.lstrip("vV"), data.get("body", "") or "", assets[want], want, assets.get(ASSET_SUMS))


def _expected_sha(sums: bytes, name: str) -> str | None:
    for line in sums.decode("utf-8", errors="replace").splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    return None


def download(rel: Release, progress=None) -> Path:
    if not rel.sums_url:
        raise RuntimeError("Bản phát hành thiếu SHA256SUMS.txt nên không thể kiểm tra an toàn.")
    expected = _expected_sha(_get(rel.sums_url), rel.asset_name)
    if not expected:
        raise RuntimeError("SHA256SUMS.txt không có mã kiểm tra cho file cập nhật.")
    blob = _get(rel.asset_url, timeout=300)
    if hashlib.sha256(blob).hexdigest() != expected:
        raise RuntimeError("File tải về không khớp mã kiểm tra, đã hủy cập nhật.")
    d = data_dir() / "updates" / rel.version
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    z = d / rel.asset_name
    z.write_bytes(blob)
    return z


def _safe_extract(zip_path: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for m in z.infolist():
            target = (dest / m.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise RuntimeError("File cập nhật chứa đường dẫn không an toàn.")
        z.extractall(dest)
    # bỏ một cấp thư mục bọc ngoài nếu có
    kids = [p for p in dest.iterdir()]
    return kids[0] if len(kids) == 1 and kids[0].is_dir() else dest


def install_source(zip_path: Path, target: Path | None = None) -> bool:
    """Ghi đè mã nguồn của app. Trả về True nếu danh sách thư viện thay đổi (cần cài thêm)."""
    target = target or app_dir()
    staging = _safe_extract(zip_path, zip_path.parent / "staging")
    old_req = (target / "requirements.txt").read_text(encoding="utf-8") if (target / "requirements.txt").exists() else ""
    for item in _SOURCE_ITEMS:
        src = staging / item
        if not src.exists():
            continue
        dst = target / item
        if src.is_dir():
            tmp = target / (item + ".new")
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.rmtree(dst, ignore_errors=True)
            tmp.rename(dst)
        else:
            shutil.copy2(src, dst)
    new_req = (target / "requirements.txt").read_text(encoding="utf-8") if (target / "requirements.txt").exists() else ""
    return old_req != new_req


def install_requirements(target: Path | None = None) -> bool:
    target = target or app_dir()
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(target / "requirements.txt")],
                       capture_output=True, text=True)
    return r.returncode == 0


def install_frozen_and_restart(zip_path: Path) -> None:
    """Bản .exe không tự ghi đè được khi đang chạy: tạo script chờ app thoát, chép bản mới rồi mở lại."""
    staging = _safe_extract(zip_path, zip_path.parent / "staging")
    target = app_dir()
    exe = Path(sys.executable).name
    script = Path(tempfile.gettempdir()) / "gamevietsub_update.bat"
    script.write_text(
        "@echo off\r\n"
        f"set PID={os.getpid()}\r\n"
        ":wait\r\n"
        'tasklist /FI "PID eq %PID%" | find "%PID%" >nul && (timeout /t 1 >nul & goto wait)\r\n'
        f'robocopy "{staging}" "{target}" /E /NFL /NDL /NJH /NJS >nul\r\n'
        f'start "" "{target / exe}"\r\n'
        'del "%~f0"\r\n',
        encoding="ascii", errors="ignore")
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)


def restart_source_app() -> None:
    subprocess.Popen([sys.executable, str(app_dir() / "run_app.py")], close_fds=True)
