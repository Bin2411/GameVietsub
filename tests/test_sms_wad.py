"""Gói .wad Santa Monica Studio (God of War): đọc/ghi MSGS_TXT, dựng lại wad, khớp bản Việt theo file thoại."""
import struct
from pathlib import Path

from vietsub import detect
from vietsub.formats import sms_wad as w


def _entry(tag, name, data, flags=0):
    head = struct.pack("<HHI", tag, flags, len(data)) + b"\xaa" * 16 + name.encode().ljust(56, b"\0") + b"\0" * 16
    return head + data + bytes(-(len(head) + len(data)) % 16)


def _wad(msgs: bytes) -> bytes:
    b = _entry(21, "WAD_R_Lang", b"\0" * 8) + _entry(7, "MSGS_TXT", msgs)
    b += _entry(25, "autopad", bytes((-(len(b) + 0x60)) % w.PAD_ALIGN))
    return b + _entry(29, "font_en", b"\x11" * 64)


MSGS = ("3 2 207 9\n*24*\nRough Leather Tunic\n*100000*\n[[S:KRATOS:vo_a:0-10]]\nBoy.\nListen.\n"
        "*100001*\n[[S:::10-20]]\nStay close.\n").encode() + b"\0"


def test_wad_roundtrip_and_resize_keeps_alignment():
    b = _wad(MSGS)
    assert w.rebuild(b, {}) == b
    head, items = w.parse_msgs(w.entry_data(b, "MSGS_TXT"))
    assert w.dump_msgs(head, items) == MSGS
    big = w.dump_msgs(head, [(k, v + "x" * 70000) for k, v in items])
    nb = w.rebuild(b, {"MSGS_TXT": big})
    font = [e for e in w.entries(nb) if e.name == "font_en"][0]
    assert font.off % w.PAD_ALIGN == 0 and w.entry_data(nb, "MSGS_TXT") == big
    assert w.entry_data(nb, "font_en") == b"\x11" * 64


def _game(tmp_path, files):
    d = tmp_path / "exec" / "wad" / "pc_le"
    d.mkdir(parents=True)
    for n, m in files.items():
        (d / n).write_bytes(_wad(m))
    return tmp_path


def test_detect_extract_write_with_official_matched_by_voice_file(tmp_path):
    vi = ("3 2 207 9\n*24*\nÁo da thô\n*100005*\n[[S:KRATOS:vo_a:0-10]]\nNhóc.\nNghe đây.\n"
          "*100006*\n[[S:::10-20]]\nỞ gần ta.\n").encode() + b"\0"
    root = _game(tmp_path, {"r_lang_en.wad": MSGS, "r_lang_en-gb.wad": vi})
    # dữ liệu thử quá ít để coi là bản Việt hóa (ngưỡng 200 câu): đưa thẳng bản Việt vào handler
    h = w.SmsWadHandler(w.read_texts(root / "exec/wad/pc_le/r_lang_en-gb.wad"), "r_lang_en-gb.wad")
    path = root / "exec/wad/pc_le/r_lang_en.wad"
    units = {u.key: u for u in h.extract(path)}
    assert units["100000"].source == "Boy.\nListen." and units["100000"].context == "lời thoại của KRATOS"
    assert units["100001"].meta["official_vi"] == "Ở gần ta."             # mã khác nhau, khớp theo file thoại
    assert units["24"].meta["official_vi"] == "Áo da thô"
    assert h.write(path, list(units.values()), {"Stay close.": "Ở gần ta.", "Rough Leather Tunic": "Áo da thô"})
    items = dict(w.parse_msgs(w.entry_data(path.read_bytes(), "MSGS_TXT"))[1])
    assert items["100001"] == "[[S:::10-20]]\nỞ gần ta.\n" and items["24"] == "Áo da thô\n"
    assert detect.detect(root).engine == "Santa Monica Studio (WAD)"


def test_translation_cannot_forge_id_line(tmp_path):
    root = _game(tmp_path, {"r_lang_en.wad": MSGS})
    path = root / "exec/wad/pc_le/r_lang_en.wad"
    h = w.SmsWadHandler()
    us = h.extract(path)
    h.write(path, us, {"Rough Leather Tunic": "Áo\n*999*\nGiả"})
    keys = [k for k, _ in w.parse_msgs(w.entry_data(path.read_bytes(), "MSGS_TXT"))[1]]
    assert keys == ["24", "100000", "100001"]


REAL = Path("D:/SteamLibrary/steamapps/common/GodOfWar/exec/wad/pc_le/r_lang_en.wad")


def test_real_file_roundtrip():
    import pytest
    if not REAL.exists():
        pytest.skip("không có God of War trên máy")
    b = REAL.read_bytes()
    head, items = w.parse_msgs(w.entry_data(b, "MSGS_TXT"))
    assert w.rebuild(b, {"MSGS_TXT": w.dump_msgs(head, items)}) == b
