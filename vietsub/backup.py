"""Sao lưu file gốc trước khi sửa và khôi phục lại khi cần."""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

from .paths import backups_dir


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class BackupManager:
    """Chỉ sao lưu bản GỐC đầu tiên của mỗi file; các lần chạy sau không ghi đè bản sao lưu."""

    def __init__(self, game_key: str, game_root: Path, base: Path | None = None):
        self.root = Path(game_root)
        self.dir = (base or backups_dir()) / game_key
        self.files_dir = self.dir / "files"
        self.manifest_path = self.dir / "manifest.json"
        self.manifest = {"game_root": str(self.root), "files": {}}
        if self.manifest_path.exists():
            self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _rel(self, path: Path) -> str:
        return Path(path).resolve().relative_to(self.root.resolve()).as_posix()

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    def backup(self, path: Path) -> None:
        rel = self._rel(path)
        if rel in self.manifest["files"]:
            return
        entry = {"existed": path.exists(), "time": time.time()}
        if path.exists():
            dst = self.files_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            entry["orig_sha"] = sha256(path)
        self.manifest["files"][rel] = entry
        self._save()

    def record_written(self, path: Path) -> None:
        rel = self._rel(path)
        if rel in self.manifest["files"]:
            self.manifest["files"][rel]["written_sha"] = sha256(path) if path.exists() else None
            self._save()

    def has_backup(self) -> bool:
        return bool(self.manifest["files"])

    def restore(self, log=print) -> tuple[int, int]:
        """Trả về (số file đã khôi phục, số file bỏ qua)."""
        ok = skipped = 0
        for rel, e in list(self.manifest["files"].items()):
            target = self.root / rel
            written = e.get("written_sha", "missing")
            if target.exists() and written not in ("missing", None) and sha256(target) != written:
                # File đã bị Steam cập nhật sau khi Việt hóa: không ghi đè bản mới bằng bản gốc cũ.
                log(f"Bỏ qua {rel}: file đã thay đổi sau khi Việt hóa (có thể do game cập nhật).")
                skipped += 1
                del self.manifest["files"][rel]
                continue
            if e.get("existed"):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.files_dir / rel, target)
            elif target.exists():
                target.unlink()
            ok += 1
            del self.manifest["files"][rel]
        self._save()
        if not self.manifest["files"]:
            shutil.rmtree(self.files_dir, ignore_errors=True)
        return ok, skipped
