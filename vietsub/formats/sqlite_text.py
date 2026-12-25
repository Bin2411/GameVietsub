"""Bảng chữ lưu trong cơ sở dữ liệu SQLite: mỗi dòng một câu, dạng Id -> Content.

Ví dụ: `CREATE TABLE MultiText (Id TEXT PRIMARY KEY, Content TEXT)`. Nhận bảng theo CẤU TRÚC, không theo tên game:
- có cột mã câu (khóa chính một cột, hoặc cột tên id/key...) và cột chữ (content/text/string..., hoặc cột tiếng Anh
  khi mỗi ngôn ngữ một cột: `Id, EN, FR, DE`);
- tên cột quá chung (value, data) chỉ nhận khi tên bảng hoặc tên file gợi ý là chữ (text, lang, string...);
- có cột mã ngôn ngữ (lang/locale...) thì chỉ lấy các dòng tiếng Anh;
- phần lớn nội dung phải là câu chữ, để không nhầm với bảng cấu hình.

Đọc: chỉ đọc, không tạo file phụ cạnh file game. Ghi: sửa trên bản sao cùng thư mục, kiểm tra rồi mới thay file, nên lỗi
giữa chừng không làm hỏng file game. File có `-wal`/`-journal` còn dữ liệu (game đang mở) thì từ chối.
File SQLite mã hóa (SQLCipher) không có header chuẩn nên không được nhận.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from ..lang import VI_NOTE, language_of_name, looks_vietnamese
from .base import Handler, TextUnit, is_translatable, reading_vietnamese

MAGIC = b"SQLite format 3\0"
SQLITE_EXTS = {".db", ".db3", ".sqlite", ".sqlite3", ".bytes"}

_KEY_NAMES = {"id", "key", "textid", "textkey", "stringid", "stringkey", "msgid", "messageid", "locid", "lockey",
              "guid", "hash", "name"}
_TEXT_NAMES = ("content", "text", "string", "translation", "message", "caption", "subtitle", "dialogue")
_GENERIC_TEXT = ("value", "val", "data")
_LANG_NAMES = {"lang", "language", "locale", "culture", "langcode", "languagecode", "langid", "languageid"}
_TEXT_HINT = re.compile(r"lang|text|string|dialog|i18n|l10n|locali[sz]|translat|subtitle|message", re.I)
_SAMPLE = 2000
_MIN_ROWS = 3


@dataclass
class TextTable:
    name: str
    key: str                    # cột mã câu
    text: str                   # cột chữ tiếng Anh
    row_id: list[str]           # biểu thức SQL xác định đúng một dòng (rowid, hoặc các cột khóa chính)
    lang: str | None = None     # cột mã ngôn ngữ của dòng


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-]", "", name.lower())


def is_sqlite(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == MAGIC
    except OSError:
        return False


def _check_idle(path: Path) -> None:
    for suffix in ("-wal", "-journal"):
        side = path.with_name(path.name + suffix)
        if side.exists() and side.stat().st_size:
            raise ValueError(f"có {side.name} chưa ghi xong: hãy thoát game rồi thử lại")


def _decode(raw: bytes):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw                      # không phải chữ hợp lệ: để nguyên bytes, các bước sau bỏ qua


def _open_ro(path: Path) -> sqlite3.Connection:
    _check_idle(path)
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    con.text_factory = _decode
    return con


def _is_english(value) -> bool:
    return isinstance(value, str) and language_of_name(value) == "en"


def _rows(con: sqlite3.Connection, t: TextTable, limit: int | None = None):
    """(định danh dòng, mã câu, chữ) của các dòng tiếng Anh."""
    cols = [*t.row_id, _q(t.key), _q(t.text), *([_q(t.lang)] if t.lang else [])]
    sql = f"SELECT {', '.join(cols)} FROM {_q(t.name)}" + (f" LIMIT {limit}" if limit else "")
    n = len(t.row_id)
    for row in con.execute(sql):
        if isinstance(row[n + 1], str) and (not t.lang or _is_english(row[n + 2])):
            yield row[:n], row[n], row[n + 1]


def _describe(con: sqlite3.Connection, name: str, without_rowid: bool, hinted: bool) -> TextTable | None:
    # table_xinfo: (cid, tên, kiểu, notnull, mặc định, thứ tự trong khóa chính, hidden); hidden != 0 là cột tính toán
    info = [r for r in con.execute(f"PRAGMA table_xinfo({_q(name)})") if r[6] == 0]
    cols = [r[1] for r in info]
    pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    textual = [r[1] for r in info if not r[2] or re.search(r"CHAR|CLOB|TEXT|STRING", r[2], re.I)]
    lang = next((c for c in cols if _norm(c) in _LANG_NAMES), None)

    # mỗi ngôn ngữ một cột: phải có ít nhất một ngôn ngữ khác bên cạnh cột tiếng Anh
    by_lang = {c: language_of_name(c, strict=True) for c in textual if c not in pk}
    text = next((c for c, l in by_lang.items() if l == "en"), None)
    if text and not any(l in ("other", "vi") for l in by_lang.values()):
        text = None
    if text is None:
        names = {_norm(c): c for c in reversed(textual) if c not in pk}
        wanted = _TEXT_NAMES + (_GENERIC_TEXT if hinted or _TEXT_HINT.search(name) else ())
        text = next((names[w] for w in wanted if w in names), None)
    if text is None:
        return None

    rest = [c for c in pk if c != lang]
    key = rest[0] if len(rest) == 1 else next((c for c in cols if _norm(c) in _KEY_NAMES and c != text), None)
    if key is None:
        return None
    if without_rowid:
        row_id = [_q(c) for c in pk]
    else:
        lower = {c.lower() for c in cols}
        alias = next((a for a in ("rowid", "_rowid_", "oid") if a not in lower), None)
        if alias is None:
            return None
        row_id = [alias]
    return TextTable(name, key, text, row_id, lang)


def find_text_tables(con: sqlite3.Connection, hinted: bool = False) -> list[TextTable]:
    out = []
    tables = [(r[1], bool(r[4])) for r in con.execute("PRAGMA main.table_list")
              if r[2] == "table" and not str(r[1]).startswith("sqlite_")]
    for name, without_rowid in sorted(tables):
        t = _describe(con, name, without_rowid, hinted)
        if t is None:
            continue
        sample = [s for _, _, s in _rows(con, t, _SAMPLE) if s.strip()]
        with reading_vietnamese():          # file đã Việt hóa vẫn là bảng chữ
            good = sum(map(is_translatable, sample))
        if good >= _MIN_ROWS and good * 2 >= len(sample):
            out.append(t)
    return out


def _hinted(path: Path) -> bool:
    return bool(_TEXT_HINT.search(path.stem))


def has_text(path: Path) -> bool:
    """File là SQLite và có ít nhất một bảng chữ."""
    if not is_sqlite(path):
        return False
    try:
        with closing(_open_ro(path)) as con:
            return bool(find_text_tables(con, _hinted(path)))
    except (sqlite3.Error, OSError, ValueError):
        return False


class SqliteTextHandler(Handler):
    name = "sqlite"

    def __init__(self):
        self.notes: list[str] = []

    def extract(self, path: Path) -> list[TextUnit]:
        units, seen_vi = [], []
        with closing(_open_ro(path)) as con:
            for t in find_text_tables(con, _hinted(path)):
                for _, key, s in _rows(con, t):
                    if len(seen_vi) < 3000:
                        seen_vi.append(s)
                    if is_translatable(s):
                        units.append(TextUnit(path, f"{t.name}|{t.text}|{key}", s, context=str(key)))
        if looks_vietnamese("\n".join(seen_vi)) and VI_NOTE not in self.notes:
            self.notes.append(VI_NOTE)
        return units

    def write(self, path: Path, units: list[TextUnit], translations: dict[str, str]) -> bool:
        _check_idle(path)
        tmp = path.with_name(path.name + ".gvtmp")
        try:
            shutil.copyfile(path, tmp)     # không chép thuộc tính chỉ-đọc
            with closing(sqlite3.connect(tmp)) as con:
                con.text_factory = _decode
                changed = 0
                with con:                   # một giao dịch: lỗi thì hủy hết
                    for t in find_text_tables(con, _hinted(path)):
                        todo = [(translations[s], *rid) for rid, _, s in _rows(con, t)
                                if is_translatable(s) and translations.get(s, s) != s]
                        where = " AND ".join(f"{c} = ?" for c in t.row_id)
                        con.executemany(f"UPDATE {_q(t.name)} SET {_q(t.text)} = ? WHERE {where}", todo)
                        changed += len(todo)
                if not changed:
                    return False
                check = con.execute("PRAGMA quick_check(1)").fetchone()[0]
                if check != "ok":
                    raise ValueError(f"file sau khi ghi không hợp lệ: {check}")
            os.replace(tmp, path)
            return True
        finally:
            for suffix in ("", "-wal", "-shm", "-journal"):
                tmp.with_name(tmp.name + suffix).unlink(missing_ok=True)
