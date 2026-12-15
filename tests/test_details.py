"""Giờ chơi, thành tựu (dữ liệu Steam trên máy), khôi phục giữ lại bản dịch, font của game."""
import os
from pathlib import Path

import pytest

from vietsub.backup import BackupManager
from vietsub.steam import SteamUser, achievements, app_activity, library_images, parse_binary_kv


def _kv(d: dict) -> bytes:
    out = b""
    for k, v in d.items():
        name = k.encode() + b"\0"
        if isinstance(v, dict):
            out += b"\x00" + name + _kv(v) + b"\x08"
        elif isinstance(v, int):
            out += b"\x02" + name + v.to_bytes(4, "little", signed=True)
        else:
            out += b"\x01" + name + str(v).encode() + b"\0"
    return out


def _steam(tmp_path):
    root = tmp_path / "Steam"
    user = SteamUser("76561199473492613", "acc", "Người chơi", True)
    cfg = root / "userdata" / user.account_id / "config"
    cfg.mkdir(parents=True)
    (cfg / "localconfig.vdf").write_text('"UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" { '
                                         '"10" { "LastPlayed" "1797081862" "Playtime2wks" "2800" "Playtime" "6325" } '
                                         '} } } } }', encoding="utf-8")
    stats = root / "appcache" / "stats"
    stats.mkdir(parents=True)
    ach = lambda api, name, icon: {"name": api, "display": {"name": {"english": name, "token": "x"},
                                                            "desc": {"english": f"Do {name}"}, "hidden": 0,
                                                            "icon": icon, "icon_gray": "g.jpg"}}
    schema = {"10": {"stats": {"1": {"bits": {"0": ach("A", "First", "a.jpg"), "1": ach("B", "Second", "b.jpg"),
                                              "2": ach("C", "Third", "c.jpg")}},
                               "2": {"name": "kills", "type": 1}}}}
    (stats / "UserGameStatsSchema_10.bin").write_bytes(_kv(schema) + b"\x08")
    usr = {"cache": {"1": {"data": 0b101, "AchievementTimes": {"0": 1700000000, "2": 1790000000}}}}
    (stats / f"UserGameStats_{user.account_id}_10.bin").write_bytes(_kv(usr) + b"\x08")
    img = root / "appcache" / "librarycache" / "10" / "abc"
    img.mkdir(parents=True)
    (img / "library_hero.jpg").write_bytes(b"x")
    return root, user


def test_playtime_achievements_images(tmp_path):
    root, user = _steam(tmp_path)
    act = app_activity(root, user)["10"]
    assert act == {"last_played": 1797081862, "playtime": 6325, "playtime_2wks": 2800}
    a = achievements(root, user, "10")
    assert [(x.name, x.unlocked) for x in a] == [("Third", True), ("First", True), ("Second", False)]
    assert a[0].icon.endswith("/10/c.jpg") and a[0].time == 1790000000
    assert achievements(root, user, "999") is None
    assert library_images(root, "10")["hero"].name == "library_hero.jpg"
    assert parse_binary_kv(_kv({"x": {"y": 5}}) + b"\x08")[0] == {"x": {"y": 5}}


def test_restore_keeps_translation_and_reapply(tmp_path):
    game = tmp_path / "game"; game.mkdir()
    f = game / "lang.json"; f.write_text('{"a": "Hello"}', encoding="utf-8")
    bm = BackupManager("g", game, base=tmp_path / "bk")
    bm.backup(f); f.write_text('{"a": "Xin chào"}', encoding="utf-8"); bm.record_written(f)
    ok, skipped = bm.restore(log=lambda m: None)
    assert (ok, skipped) == (1, 0) and "Hello" in f.read_text(encoding="utf-8")
    snaps = bm.snapshots()
    assert len(snaps) == 1 and "Xin chào" in (snaps[0] / "files" / "lang.json").read_text(encoding="utf-8")
    assert not bm.has_backup()
    assert bm.reapply(snaps[0], log=lambda m: None) == 1
    assert "Xin chào" in f.read_text(encoding="utf-8") and bm.has_backup()
    bm.restore(log=lambda m: None)                  # khôi phục lần nữa vẫn đúng bản gốc
    assert "Hello" in f.read_text(encoding="utf-8")


def test_game_fonts_and_preview(tmp_path):
    from vietsub.fonts import collect_game_fonts, system_vietnamese_fonts
    sysf = system_vietnamese_fonts()
    if not sysf:
        pytest.skip("không có font hệ thống")
    f = tmp_path / "ui.ttf"; f.write_bytes(sysf[0].read_bytes())
    fonts = collect_game_fonts([f])
    assert fonts[0].kind == "file" and fonts[0].ok

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.details import FontPicker, fmt_hours
    p = FontPicker()
    p.set_fonts(fonts, "Hello there")
    assert p.chosen_font() is None and "đủ chữ tiếng Việt" in p.status.text()
    p.combo.setCurrentIndex(2)                       # font Windows đầu tiên (sau dấu phân cách)
    assert p.chosen_font() is not None
    assert fmt_hours(6325) == "105,4 giờ" and fmt_hours(30) == "30 phút"
