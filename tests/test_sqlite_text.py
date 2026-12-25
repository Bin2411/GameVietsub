"""PHẦN TEST – tính năng: bộ đọc/ghi bảng chữ SQLite (Id -> Content), `vietsub/formats/sqlite_text.py`.
Sẽ xóa sau khi người dùng xác nhận tính năng đã hoàn chỉnh. Dữ liệu dựng giả, không gọi mạng, không cần game thật."""
import sqlite3
from contextlib import closing

import pytest

from conftest import FakeTranslator
from vietsub.config import Settings
from vietsub.detect import detect
from vietsub.formats.sqlite_text import SqliteTextHandler, has_text
from vietsub.pipeline import Pipeline
from vietsub.tm import TranslationMemory

ROWS = [("Quest_1_Title", "The Last Lighthouse"), ("Quest_1_Desc", "Speak to {0} near the old harbor."),
        ("UI_Start", "Start"), ("UI_Icon", "/Game/UI/icon.png"), ("Empty", ""), ("Null", None),
        ("Quest_2_Desc", "Return before <color=red>nightfall</color>.\nBring a lantern.")]


def make_db(path, script=None, rows=ROWS, table="MultiText"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as con, con:
        con.executescript(script or f"CREATE TABLE {table} (Id TEXT PRIMARY KEY, Content TEXT)")
        if rows:
            con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
    return path


def dump(path, sql="SELECT * FROM MultiText"):
    with closing(sqlite3.connect(path)) as con:
        return con.execute(sql).fetchall()


def test_extract_and_write_only_content(tmp_path):
    p = make_db(tmp_path / "lang_multi_text.db")
    before = p.read_bytes()
    h = SqliteTextHandler()
    units = h.extract(p)
    assert {u.key: u.source for u in units} == {
        f"MultiText|Content|{k}": v for k, v in ROWS if k.startswith(("Quest", "UI_Start"))}
    assert p.read_bytes() == before and [f.name for f in tmp_path.iterdir()] == [p.name]   # đọc không để lại gì
    assert h.write(p, units, {}) is False and p.read_bytes() == before
    tr = {"Start": "Bắt đầu", "The Last Lighthouse": "Ngọn hải đăng cuối cùng", "/Game/UI/icon.png": "HỎNG"}
    assert h.write(p, units, tr) is True
    assert dump(p) == [(k, v if k == "UI_Icon" else tr.get(v, v)) for k, v in ROWS]
    assert [f.name for f in tmp_path.iterdir()] == [p.name]


def test_quotes_and_odd_names(tmp_path):
    p = make_db(tmp_path / "text.db", 'CREATE TABLE "My ""Text" ("text id" TEXT PRIMARY KEY, Content TEXT) WITHOUT ROWID',
                [("a'b", "It's a trap; DROP TABLE x"), ("b", "Hello there"), ("c", "Good night")], '"My ""Text"')
    h = SqliteTextHandler()
    assert h.write(p, h.extract(p), {"It's a trap; DROP TABLE x": "Bẫy đấy; 'thật'"})
    assert dump(p, 'SELECT Content FROM "My ""Text" ORDER BY 1')[0] == ("Bẫy đấy; 'thật'",)


def test_language_columns_and_rows(tmp_path):
    cols = make_db(tmp_path / "a.db", "CREATE TABLE T (Id INTEGER PRIMARY KEY, FR TEXT, EN TEXT)",
                   [(1, "Bonjour", "Hello"), (2, "Partir", "Leave"), (3, "Rester", "Stay here")], "T")
    rows = make_db(tmp_path / "b.db", "CREATE TABLE T (Id TEXT, Lang TEXT, Content TEXT, PRIMARY KEY (Id, Lang))",
                   [(i, l, f"{w} {l}") for i, w in (("a", "Hello"), ("b", "Leave"), ("c", "Stay")) for l in ("en", "fr")], "T")
    h = SqliteTextHandler()
    assert [u.source for u in h.extract(cols)] == ["Hello", "Leave", "Stay here"]
    assert h.write(cols, [], {"Hello": "Xin chào", "Bonjour": "SAI"})
    assert dump(cols, "SELECT * FROM T")[0] == (1, "Bonjour", "Xin chào")
    assert [u.source for u in h.extract(rows)] == ["Hello en", "Leave en", "Stay en"]
    assert h.write(rows, [], {"Hello en": "Xin chào", "Hello fr": "SAI"})
    assert dump(rows, "SELECT * FROM T")[:2] == [("a", "en", "Xin chào"), ("a", "fr", "Hello fr")]


def test_ignores_non_text_databases(tmp_path):
    cfg = make_db(tmp_path / "config.db", "CREATE TABLE Config (Id TEXT PRIMARY KEY, Value TEXT)",
                  [("a", "Hello there"), ("b", "Good night"), ("c", "See you")], "Config")
    nums = make_db(tmp_path / "text.db", rows=[(str(i), f"/Game/Item_{i}") for i in range(20)] + [("x", "Hello")])
    fake = tmp_path / "fake.db"
    fake.write_bytes(b"encrypted or something else")
    assert not has_text(cfg) and not has_text(nums) and not has_text(fake)


def test_open_game_is_refused_and_wal_file_works(tmp_path):
    p = make_db(tmp_path / "lang.db")
    h = SqliteTextHandler()
    with closing(sqlite3.connect(p)) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("INSERT INTO MultiText VALUES ('new', 'Another line')")
        con.commit()
        with pytest.raises(ValueError, match="thoát game"):
            h.write(p, [], {"Start": "Bắt đầu"})
    assert h.write(p, h.extract(p), {"Start": "Bắt đầu"})
    assert dict(dump(p))["UI_Start"] == "Bắt đầu" and [f.name for f in tmp_path.iterdir()] == [p.name]


def test_failed_write_keeps_original(tmp_path):
    p = make_db(tmp_path / "lang.db", "CREATE TABLE MultiText (Id TEXT PRIMARY KEY, Content TEXT CHECK (length(Content) < 100))")
    before = p.read_bytes()
    with pytest.raises(sqlite3.IntegrityError):
        SqliteTextHandler().write(p, [], {"Start": "Bắt đầu", "The Last Lighthouse": "x" * 120})
    assert p.read_bytes() == before and [f.name for f in tmp_path.iterdir()] == [p.name]


def test_detect_unreal_layout(tmp_path):
    paks = tmp_path / "Client" / "Content" / "Paks"
    paks.mkdir(parents=True)
    (paks / "pakchunk0.pak").write_bytes(b"x")
    db = tmp_path / "Client" / "Content" / "Aki" / "ConfigDB"
    en = make_db(db / "en" / "lang_multi_text.db")
    make_db(db / "fr" / "lang_multi_text.db")
    make_db(tmp_path / "Client" / "Saved" / "chat_text.db")
    assert not any("chống gian lận" in w for w in detect(tmp_path).warnings)
    (tmp_path / "Client" / "Binaries" / "Win64" / "AntiCheatExpert").mkdir(parents=True)
    info = detect(tmp_path)
    assert info.engine == "Unreal Engine" and [t.path for t in info.targets] == [en]
    assert any("SQLite" in n for n in info.notes) and any("chống gian lận" in w for w in info.warnings)


def test_pipeline_update_and_restore(tmp_path):
    root = tmp_path / "game"
    p = make_db(root / "en" / "lang_multi_text.db")
    original = p.read_bytes()
    tm = TranslationMemory(tmp_path / "tm.sqlite")

    def run():
        pl = Pipeline("Game", root, "game", Settings(budget_usd=5), tm=tm, translator=FakeTranslator(),
                      log=lambda *_: None, backups_base=tmp_path / "bk")
        info, units = pl.scan()
        plan = pl.plan(info, units)
        pl.apply(plan, pl.translate(plan))
        return pl, plan

    pl, _ = run()
    first = dict(dump(p))
    assert first["Quest_1_Desc"] != dict(ROWS)["Quest_1_Desc"] and "{0}" in first["Quest_1_Desc"]
    assert first["UI_Icon"] == "/Game/UI/icon.png" and first["Null"] is None
    assert pl.restore() == (1, 0) and p.read_bytes() == original
    with closing(sqlite3.connect(p)) as con, con:        # game cập nhật: sửa một câu (giữ Id), thêm một câu
        con.execute("UPDATE MultiText SET Content = 'The First Lighthouse' WHERE Id = 'Quest_1_Title'")
        con.execute("INSERT INTO MultiText VALUES ('Quest_3', 'A stranger waits outside.')")
    _, plan = run()
    assert {it.core for _, b in plan.batches for it in b} == {"The First Lighthouse", "A stranger waits outside."}
    assert dict(dump(p))["Quest_1_Desc"] == first["Quest_1_Desc"]
