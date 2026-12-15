"""Bộ nhớ dịch (translation memory) lưu bằng SQLite: chuỗi đã dịch không bao giờ trả tiền dịch lại."""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from pathlib import Path

from .paths import data_dir


def _h(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


class TranslationMemory:
    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / "translation_memory.sqlite")
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS tm (game TEXT, h TEXT, source TEXT, target TEXT, kind TEXT, model TEXT,"
            " created REAL, PRIMARY KEY (game, h))"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS tm_h ON tm(h)")
        self.db.commit()

    def get(self, source: str, game: str, kind: str = "long") -> str | None:
        h = _h(source)
        with self._lock:
            row = self.db.execute("SELECT target FROM tm WHERE game=? AND h=?", (game, h)).fetchone()
            if row:
                return row[0]
            if kind == "short":  # chuỗi giao diện ngắn ("OK", "Cancel"...) dùng chung giữa các game
                row = self.db.execute("SELECT target FROM tm WHERE h=? AND kind='short' LIMIT 1", (h,)).fetchone()
                return row[0] if row else None
        return None

    def put(self, source: str, target: str, game: str, kind: str, model: str) -> None:
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO tm VALUES (?,?,?,?,?,?,?)",
                            (game, _h(source), source, target, kind, model, time.time()))
            self.db.commit()

    def count(self, game: str | None = None) -> int:
        with self._lock:
            if game:
                return self.db.execute("SELECT COUNT(*) FROM tm WHERE game=?", (game,)).fetchone()[0]
            return self.db.execute("SELECT COUNT(*) FROM tm").fetchone()[0]

    def forget_game(self, game: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM tm WHERE game=?", (game,))
            self.db.commit()

    def export_game(self, game: str) -> list[tuple[str, str]]:
        with self._lock:
            return self.db.execute("SELECT source, target FROM tm WHERE game=? ORDER BY created", (game,)).fetchall()
