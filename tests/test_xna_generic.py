"""Bộ xử lý chung cho mọi game XNA/MonoGame/FNA (không theo tên game) + hồ sơ game."""
import json
import struct
from pathlib import Path

import pytest

from vietsub import detect, profiles
from vietsub.formats import xnb
from tests.test_xnb import _body, _lzx_stored, _xnb

INT_READER = ("Microsoft.Xna.Framework.Content.DictionaryReader`2[[System.Int32, mscorlib],"
              "[System.String, mscorlib]]")


def _int_body(d):
    from tests.test_xnb import _w7, _ws
    b = _w7(2) + _ws(INT_READER) + b"\0\0\0\0" + _ws("Microsoft.Xna.Framework.Content.StringReader") + b"\0\0\0\0"
    b += _w7(0) + _w7(1) + struct.pack("<i", len(d))
    for k, v in d.items():
        b += struct.pack("<i", k) + (_w7(0) if v is None else _w7(2) + _ws(v))
    return b


def test_write_string_dict_roundtrip_string_and_int_keys():
    d = {"a": "Hello there.", "b": "Keep me"}
    out = xnb.write_string_dict(_xnb(_body(d), _lzx_stored(_body(d))), {"a": "Xin chào."})
    assert out[5] & 0x80 == 0                                   # ghi không nén
    assert xnb.read_string_dict(out) == {"a": "Xin chào.", "b": "Keep me"}
    di = {1: "One item.", 7: None}
    out = xnb.write_string_dict(_xnb(_int_body(di)), {"1": "Một món."})
    assert xnb.read_string_dict(out) == {"1": "Một món.", "7": None}


def test_main_reader_reads_header_only():
    tmp = _xnb(_body({"a": "x"}), _lzx_stored(_body({"a": "x"})))
    import tempfile, os
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xnb") as f:
        f.write(tmp)
    try:
        assert "DictionaryReader" in xnb.main_reader(Path(f.name))
    finally:
        os.unlink(f.name)


def test_lz4_body():
    lz4 = pytest.importorskip("lz4.block")
    body = _body({"a": "Hello there, friend."})
    comp = lz4.compress(body, store_size=False)
    data = b"XNBw\x05\x41" + struct.pack("<II", 14 + len(comp), len(body)) + comp
    assert xnb.read_string_dict(data) == {"a": "Hello there, friend."}


def _pieces(d):
    r = xnb.XnbRules()
    return {k: dict(r.pieces(r.shape("Any/Asset", d), v)) for k, v in d.items()}


def test_heuristic_text_asset_skips_codes_and_commands():
    got = _pieces({"1": "Welcome to the village!", "2": "player_name", "3": "Cancel",
                   "4": "addCraftingRecipe Fairy Dust", "5": "Score: {0}"})
    assert got["1"] == {"w": "Welcome to the village!"} and got["3"] == {"w": "Cancel"}
    assert got["5"] == {"w": "Score: {0}"}
    assert got["2"] == {} and got["4"] == {}


def test_heuristic_records_translate_prose_columns_only():
    d = {str(i): f"Item{i}^Ship {i + 2} of each crop to the market.^true^-1^{i}" for i in range(6)}
    got = _pieces(d)
    assert got["0"] == {"f1": "Ship 2 of each crop to the market."}       # tên nội bộ, cờ, số giữ nguyên
    new = xnb.apply(d["0"], {"f1": "Giao 2 loại cây."}, "^")
    assert new == "Item0^Giao 2 loại cây.^true^-1^0"


def test_heuristic_scripts_only_quoted_dialogue():
    d = {f"e{i}": f'none/-100 -100/farmer {i} 5 0/speak Abigail "Nice to see you here, friend."/pause 500/jump Jas 8 true'
         for i in range(3)}
    got = _pieces(d)
    assert list(got["e0"].values()) == ["Nice to see you here, friend."]


def test_heuristic_letters_with_caret_line_breaks_stay_whole():
    d = {"m1": "Dear @,^I hope the farm is going well.^^-Mom", "m2": "Hi!^Come visit soon, we miss you.^-Dad",
         "m3": "Hello there, we have new seeds in stock today."}
    got = _pieces(d)
    assert got["m1"] == {"w": d["m1"]}


def _mkgame(tmp_path, files: dict, extra=()):
    for rel, d in files.items():
        p = tmp_path / "Content" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_xnb(_body(d)))
    for e in extra:
        (tmp_path / e).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / e).write_bytes(b"")
    return tmp_path


def test_detect_unknown_xna_game_uses_generic_inplace_writer(tmp_path, monkeypatch):
    root = _mkgame(tmp_path, {"Text/Dialogue.xnb": {"a": "Good morning, traveler!", "b": "See you later."},
                              "Text/Dialogue.fr-FR.xnb": {"a": "Bonjour."}}, extra=["MonoGame.Framework.dll"])
    info = detect.detect(root)
    assert info.engine == "XNA/MonoGame/FNA"
    assert [t.path.name for t in info.targets] == ["Dialogue.xnb"]
    t = info.targets[0]
    units = t.handler.extract(t.path)
    assert sorted(u.source for u in units) == ["Good morning, traveler!", "See you later."]
    assert t.handler.write(t.path, units, {"See you later.": "Hẹn gặp lại."})
    assert xnb.read_string_dict(t.path.read_bytes())["b"] == "Hẹn gặp lại."
    calls = []
    monkeypatch.setattr("vietsub.formats.xna_fonts.patch_fonts_inplace", lambda c, b, log=None: calls.append(c) or 1)
    assert t.handler.finalize(object()) == 1 and calls == [root / "Content"]


def test_profiles_match_by_files(tmp_path):
    sd = _mkgame(tmp_path / "sd", {"Strings/UI.xnb": {"a": "Hello there."}}, extra=["Stardew Valley.dll"])
    assert profiles.match(sd)["writer"] == "smapi_content_patcher"
    assert detect.detect(sd).engine.startswith("MonoGame (Stardew")
    tr = tmp_path / "tr"
    tr.mkdir()
    (tr / "Terraria.exe").write_bytes(b"")
    assert profiles.match(tr)["id"] == "terraria"
    assert profiles.match(tmp_path) is None


def test_every_profile_file_is_valid():
    allp = profiles.load_all()
    assert len(allp) == len(list(profiles.DIR.glob("*.json")))
    for p in allp:
        assert p["id"] and p["name"] and p["why"] and (p["match"].get("all") or p["match"].get("any"))
        if "xnb" in p:
            xnb.XnbRules.from_profile(p)
