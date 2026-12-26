"""PHẦN TEST cho tính năng "mỗi game chỉ giữ một bản dịch cũ gần nhất" (vietsub/backup.py).
Sẽ xóa sau khi người dùng xác nhận tính năng đã hoàn chỉnh. Không gọi mạng, không đụng game thật."""
from vietsub import backup as B


def _setup(tmp_path, monkeypatch):
    clock = iter(f"20261224-1800{i:02d}" for i in range(60))
    monkeypatch.setattr(B.time, "strftime", lambda *_a: next(clock))
    root = tmp_path / "game"; root.mkdir()
    for n in ("a", "b"):
        (root / n).write_text("goc " + n)
    return root


def _translate(root, base, text, key="1"):
    bm = B.BackupManager(key, root, base=base)
    for n in ("a", "b"):
        bm.backup(root / n); (root / n).write_text(text + n, encoding="utf-8"); bm.record_written(root / n)
    return bm


def test_only_latest_kept_and_reapply_works(tmp_path, monkeypatch):
    root, base = _setup(tmp_path, monkeypatch), tmp_path / "bk"
    other = _translate(root, base, "khác ", key="2"); other.restore(log=lambda m: None)
    for i in range(3):
        bm = _translate(root, base, f"dịch {i} ")
        assert bm.restore(log=lambda m: None) == (2, 0)
        assert (root / "a").read_text(encoding="utf-8") == "goc a" and len(bm.snapshots()) == 1
    bm.reapply(bm.snapshots()[0], log=lambda m: None)
    assert (root / "a").read_text(encoding="utf-8") == "dịch 2 a"
    assert len(B.BackupManager("2", root, base=base).snapshots()) == 1          # game khác không bị đụng


def test_incomplete_snapshot_does_not_replace_full_one(tmp_path, monkeypatch):
    root, base = _setup(tmp_path, monkeypatch), tmp_path / "bk"
    _translate(root, base, "đủ ").restore(log=lambda m: None)
    bm = _translate(root, base, "mới ")
    (root / "b").write_text("Steam vừa cập nhật", encoding="utf-8")
    assert bm.restore(log=lambda m: None) == (1, 1)
    assert len(bm.snapshots()) == 2


def test_restore_without_keeping_leaves_old_one(tmp_path, monkeypatch):
    root, base = _setup(tmp_path, monkeypatch), tmp_path / "bk"
    _translate(root, base, "cũ ").restore(log=lambda m: None)
    bm = _translate(root, base, "mới "); bm.restore(log=lambda m: None, keep_translation=False)
    assert len(bm.snapshots()) == 1
