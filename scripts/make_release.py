"""Đóng gói một bản phát hành (chạy trong GitHub Actions khi đẩy tag vX.Y.Z).

Tạo trong thư mục release/:
  GameVietsub-src.zip      mã nguồn app (chỉ các file git đang theo dõi, không có dữ liệu người dùng)
  GameVietsub-windows.zip  bản .exe từ dist/GameVietsub (nếu đã build)
  SHA256SUMS.txt           mã kiểm tra để app xác minh file tải về
  NOTES.md                 ghi chú phát hành: mục của phiên bản này trong CHANGELOG.md (app hiện trước khi cập nhật)
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "release"


def set_repo(repo: str) -> None:
    p = ROOT / "vietsub" / "update_source.py"
    t = p.read_text(encoding="utf-8")
    p.write_text(re.sub(r'^UPDATE_REPO = ".*"$', f'UPDATE_REPO = "{repo}"', t, count=1, flags=re.M),
                 encoding="utf-8")


def check_version(tag: str) -> None:
    init = (ROOT / "vietsub" / "__init__.py").read_text(encoding="utf-8")
    ver = re.search(r'__version__ = "([^"]+)"', init).group(1)
    if tag.lstrip("vV") != ver:
        sys.exit(f"Tag {tag} không khớp __version__ = {ver} trong vietsub/__init__.py")


def release_notes(ver: str) -> str:
    """Phần thay đổi của phiên bản `ver` trong CHANGELOG.md."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(ver)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m or not m.group(1).strip():
        sys.exit(f"CHANGELOG.md chưa có thay đổi của bản {ver}")
    return m.group(1).strip() + "\n"


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f and not f.startswith((".github/", "tests/samples/big"))]


def zip_source() -> Path:
    z = OUT / "GameVietsub-src.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for rel in tracked_files():
            f.write(ROOT / rel, "game-vietsub/" + rel)
    return z


def zip_exe() -> Path | None:
    dist = ROOT / "dist" / "GameVietsub"
    if not dist.is_dir():
        return None
    if not any(dist.rglob("vietsub/data/en_words.txt")):
        sys.exit("Bản .exe thiếu thư mục vietsub/data (font, từ điển, hồ sơ game)")
    z = OUT / "GameVietsub-windows.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in dist.rglob("*"):
            if p.is_file():
                f.write(p, "GameVietsub/" + p.relative_to(dist).as_posix())
    return z


def main() -> None:
    tag = os.environ.get("GITHUB_REF_NAME", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("prepare", "all"):
        if tag:
            check_version(tag)
            release_notes(tag.lstrip("vV"))          # thiếu ghi chú thì dừng trước khi build
        if repo:
            set_repo(repo)
    if step in ("package", "all"):
        OUT.mkdir(exist_ok=True)
        if tag:
            (OUT / "NOTES.md").write_text(release_notes(tag.lstrip("vV")), encoding="utf-8")
        files = [zip_source()] + [p for p in [zip_exe()] if p]
        lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in files]
        (OUT / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))


if __name__ == "__main__":
    main()
