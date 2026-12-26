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

    def backup_tail(self, path: Path, head: int = 0) -> int:
        """Cho file lớn chỉ được NỐI THÊM dữ liệu vào cuối (gói .rmdp, .psarc...): không chép cả file, chỉ ghi lại
        kích thước gốc (và `head` byte đầu nếu bộ ghi sửa cả mục lục ở đầu file); khôi phục = cắt file về kích thước
        đó rồi chép lại phần đầu. Trả về kích thước gốc."""
        rel = self._rel(path)
        e = self.manifest["files"].get(rel)
        if e is None:
            e = {"existed": True, "time": time.time(), "tail_from": path.stat().st_size, "head": head}
            if head:
                dst = self.files_dir / (rel + ".head")
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "rb") as f:
                    dst.write_bytes(f.read(head))
            self.manifest["files"][rel] = e
            self._save()
        return e.get("tail_from", path.stat().st_size)

    def backup_ranges(self, path: Path, ranges: list[tuple[int, int]]) -> None:
        """Cho file lớn bị GHI ĐÈ TẠI CHỖ vài đoạn, cỡ file không đổi (cas của Frostbite): chỉ giữ các đoạn (vị trí,
        độ dài) gốc. Đoạn đã giữ từ lần trước thì không ghi đè; các đoạn phải trùng khít hoặc rời nhau."""
        rel = self._rel(path)
        e = self.manifest["files"].setdefault(rel, {"existed": True, "time": time.time(),
                                                     "size": path.stat().st_size, "ranges": {}})
        have = {(int(o), r["size"]) for o, r in e["ranges"].items()}
        with open(path, "rb") as f:
            for off, size in ranges:
                if (off, size) in have:
                    continue
                if any(off < o + n and o < off + size for o, n in have):
                    raise ValueError(f"đoạn sao lưu chồng nhau trong {rel}")
                f.seek(off)
                dst = self.files_dir / f"{rel}.{off}.part"
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(f.read(size))
                have.add((off, size))
                e["ranges"][str(off)] = {"size": size}
        self._save()

    @staticmethod
    def _range_sha(path: Path, off: int, size: int) -> str:
        with open(path, "rb") as f:
            f.seek(off)
            return hashlib.sha256(f.read(size)).hexdigest()

    def _restore_ranges(self, rel: str, e: dict, log) -> bool:
        target = self.root / rel
        parts = {int(o): (r, self.files_dir / f"{rel}.{o}.part") for o, r in e["ranges"].items()}
        same = target.exists() and target.stat().st_size == e["size"] and all(
            self._range_sha(target, o, r["size"]) in (r.get("written_sha"), hashlib.sha256(p.read_bytes()).hexdigest())
            for o, (r, p) in parts.items())
        if not same:
            at = None
            for o in parts:
                at = self._stale(f"{rel}.{o}.part", {**e["ranges"][str(o)], "offset": o})
            log(f"Bỏ qua {rel}: file đã thay đổi sau khi Việt hóa (có thể do game cập nhật). "
                f"Các đoạn gốc vẫn giữ tại {at}.")
            return False
        with open(target, "r+b") as f:
            for o, (_r, p) in parts.items():
                f.seek(o)
                f.write(p.read_bytes())
        return True

    def record_written(self, path: Path) -> None:
        rel = self._rel(path)
        if rel in self.manifest["files"]:
            e = self.manifest["files"][rel]
            if "ranges" in e:
                for o, r in e["ranges"].items():
                    r["written_sha"] = self._range_sha(path, int(o), r["size"])
            elif "tail_from" in e:
                e["written_size"] = path.stat().st_size
            else:
                e["written_sha"] = sha256(path) if path.exists() else None
            self._save()

    def _stale(self, rel: str, e: dict) -> Path:
        """Chuyển bản gốc của một file sang stale/<thời điểm>/ (kèm mục manifest) thay vì xóa."""
        dst_dir = self.dir / "stale" / time.strftime("%Y%m%d-%H%M%S")
        src = self.files_dir / rel
        if src.exists():
            dst = dst_dir / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        dst_dir.mkdir(parents=True, exist_ok=True)
        info = dst_dir / "manifest.json"
        old = json.loads(info.read_text(encoding="utf-8")) if info.exists() else {"game_root": str(self.root), "files": {}}
        old["files"][rel] = e
        info.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
        return dst_dir

    def has_backup(self) -> bool:
        return bool(self.manifest["files"])

    @property
    def translated_dir(self) -> Path:
        """Nơi giữ lại các file đã Việt hóa sau khi khôi phục bản gốc (để kiểm tra hoặc áp dụng lại)."""
        return self.dir / "translated"

    def restore(self, log=print, keep_translation: bool = True) -> tuple[int, int]:
        """Trả về (số file đã khôi phục, số file bỏ qua).
        keep_translation: chép bản đã Việt hóa sang translated/<thời điểm>/ trước khi trả file gốc về."""
        ok = skipped = 0
        snap = self.translated_dir / time.strftime("%Y%m%d-%H%M%S")
        kept = {}
        for rel, e in list(self.manifest["files"].items()):
            target = self.root / rel
            if "ranges" in e:                     # ghi đè tại chỗ: trả lại từng đoạn
                if self._restore_ranges(rel, e, log):
                    ok += 1
                else:
                    skipped += 1
                del self.manifest["files"][rel]
                continue
            if "tail_from" in e:                  # chỉ nối thêm vào cuối: cắt về kích thước gốc
                if not target.exists() or target.stat().st_size != e.get("written_size", target.stat().st_size):
                    kept_at = self._stale(rel + ".head", e) if e.get("head") else None
                    log(f"Bỏ qua {rel}: file đã thay đổi sau khi Việt hóa (có thể do game cập nhật)."
                        + (f" Phần đầu gốc vẫn giữ tại {kept_at}." if kept_at else ""))
                    skipped += 1
                else:
                    with open(target, "r+b") as f:
                        f.truncate(e["tail_from"])
                        if e.get("head"):
                            f.seek(0)
                            f.write((self.files_dir / (rel + ".head")).read_bytes())
                    ok += 1
                del self.manifest["files"][rel]
                continue
            written = e.get("written_sha", "missing")
            changed = target.exists() and written not in ("missing", None) and sha256(target) != written
            if changed or (target.exists() and written == "missing" and e.get("orig_sha")
                           and sha256(target) != e["orig_sha"]):
                # File đã thay đổi sau khi Việt hóa (Steam cập nhật, hoặc bị sửa ngoài app): không ghi đè bằng bản gốc
                # cũ, nhưng cũng KHÔNG xóa bản gốc đó – chuyển sang stale/ để còn lấy lại được.
                kept_at = self._stale(rel, e)
                log(f"Bỏ qua {rel}: file đã thay đổi sau khi Việt hóa (có thể do game cập nhật). "
                    f"Bản gốc cũ vẫn giữ tại {kept_at}.")
                skipped += 1
                del self.manifest["files"][rel]
                continue
            if keep_translation:
                if target.exists() and written not in ("missing", None):
                    dst = snap / "files" / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, dst)
                    kept[rel] = {"exists": True, "sha": written}
                elif written is None:          # app đã xóa file này khi Việt hóa (vd. .rpyc của Ren'Py)
                    kept[rel] = {"exists": False}
            if e.get("existed"):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.files_dir / rel, target)
            elif target.exists():
                target.unlink()
            ok += 1
            del self.manifest["files"][rel]
        self._save()
        if kept:
            snap.mkdir(parents=True, exist_ok=True)
            (snap / "manifest.json").write_text(json.dumps({"game_root": str(self.root), "time": time.time(),
                                                            "files": kept}, ensure_ascii=False, indent=1),
                                                encoding="utf-8")
            log(f"Đã giữ lại bản Việt hóa ({len(kept)} file) tại {snap} để kiểm tra hoặc áp dụng lại.")
            if not skipped:                       # bản mới đủ file thì mới bỏ các bản cũ hơn
                self._prune_snapshots(snap, log)
        if not self.manifest["files"]:
            shutil.rmtree(self.files_dir, ignore_errors=True)
            if all(p.name == "manifest.json" for p in self.dir.iterdir()):   # không còn gì giữ lại: bỏ cả thư mục
                shutil.rmtree(self.dir, ignore_errors=True)
        return ok, skipped

    def _prune_snapshots(self, keep: Path, log) -> None:
        """Mỗi game chỉ giữ một bản dịch cũ: mỗi bản là nguyên file game (có game gần 3 GB), để dồn sẽ đầy ổ."""
        old = [p for p in self.snapshots() if p.name < keep.name]
        for p in old:
            shutil.rmtree(p, ignore_errors=True)
        if old:
            log(f"Đã xóa {len(old)} bản dịch cũ hơn, chỉ giữ bản mới nhất.")

    def snapshots(self) -> list[Path]:
        """Các bản Việt hóa đã giữ lại, mới nhất trước."""
        d = self.translated_dir
        return sorted((p for p in d.iterdir() if (p / "manifest.json").exists()), reverse=True) if d.is_dir() else []

    def reapply(self, snap: Path, log=print) -> int:
        """Ghi lại bản Việt hóa đã giữ (sao lưu bản gốc trước như khi dịch). Trả về số file đã ghi."""
        m = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        n = 0
        for rel, e in m.get("files", {}).items():
            target = self.root / rel
            self.backup(target)
            if e.get("exists"):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(snap / "files" / rel, target)
            elif target.exists():
                target.unlink()
            self.record_written(target)
            n += 1
        log(f"Đã áp dụng lại bản Việt hóa ({n} file) từ {snap.name}.")
        return n
