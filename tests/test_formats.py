import json
from pathlib import Path

from vietsub import placeholders
from vietsub.formats import generic
from vietsub.formats.base import classify, is_translatable
from vietsub.formats.renpy import RenpyHandler
from vietsub.formats.rpgmaker import RpgMakerHandler
from vietsub.formats.unreal import Locres, LocEntry, LocNamespace, LocresHandler
from conftest import make_rpgmaker_mz


def test_placeholders_roundtrip():
    s = "Hello {0}, you have %d <color=red>gold</color> \\C[2]coins\\C[0] [player]!"
    prot, found = placeholders.protect(s)
    assert "{0}" not in prot and "%d" not in prot and "\\C[2]" not in prot and "[player]" not in prot
    assert placeholders.restore(prot, found) == s
    assert placeholders.restore(prot.replace("⟦1⟧", ""), found) is None


def test_strip_diacritics():
    assert placeholders.strip_vietnamese_diacritics("Đường đến Hà Nội") == "Duong den Ha Noi"


def test_filters():
    assert is_translatable("New Game")
    assert is_translatable("Cancel")
    assert not is_translatable("player_name")
    assert not is_translatable("ui/button.png")
    assert not is_translatable("12345")
    assert not is_translatable("Tiếp tục")
    assert classify("Options") == "short"
    assert classify("The forest is dangerous at night. Be careful out there.") == "long"


def test_json():
    text = json.dumps({"menu": {"start": "Start Game", "id": "btn_start"}, "lines": ["Hello there.", "ok_1"]},
                      indent=2)
    items = generic.extract_json(text)
    assert [s for _, s, _ in items] == ["Start Game", "Hello there."]
    out = json.loads(generic.apply_json(text, {"Start Game": "Bắt đầu", "Hello there.": "Xin chào."}))
    assert out["menu"]["start"] == "Bắt đầu" and out["menu"]["id"] == "btn_start"
    assert out["lines"][0] == "Xin chào."


def test_csv_with_vi_column_and_replace():
    text = "key,en,fr\nstart,Start Game,Commencer\nquit,Quit,Quitter\n"
    assert [s for _, s, _ in generic.extract_csv(text)] == ["Start Game", "Quit"]
    out = generic.apply_csv(text, {"Start Game": "Chơi mới"})
    assert "start,Chơi mới,Commencer" in out
    text2 = "key,English,Vietnamese\nstart,Start Game,\n"
    out2 = generic.apply_csv(text2, {"Start Game": "Chơi mới"})
    assert "start,Start Game,Chơi mới" in out2


def test_po():
    text = 'msgid ""\nmsgstr ""\n"Language: en\\n"\n\n#: main.gd\nmsgid "Start"\nmsgstr ""\n\nmsgid "Say \\"hi\\""\nmsgstr "Say \\"hi\\""\n'
    items = generic.extract_po(text)
    assert [s for _, s, _ in items] == ["Start", 'Say "hi"']
    out = generic.apply_po(text, {"Start": "Bắt đầu", 'Say "hi"': 'Nói "chào"'})
    assert 'msgstr "Bắt đầu"' in out and 'msgstr "Nói \\"chào\\""' in out
    assert 'msgid "Start"' in out and '"Language: en\\n"' in out


def test_xml_and_ini():
    xml = '<?xml version="1.0"?>\n<strings>\n  <string name="start">Start Game</string>\n  <item text="Open door"/>\n</strings>'
    assert {s for _, s, _ in generic.extract_xml(xml)} == {"Start Game", "Open door"}
    out = generic.apply_xml(xml, {"Start Game": "Chơi & thắng", "Open door": "Mở cửa"})
    assert ">Chơi &amp; thắng<" in out and 'text="Mở cửa"' in out
    ini = "[ui]\nstart = Start Game\nfile=icon_01\n; comment = Not this\n"
    assert [s for _, s, _ in generic.extract_ini(ini)] == ["Start Game"]
    assert "start = Bắt đầu" in generic.apply_ini(ini, {"Start Game": "Bắt đầu"})


def test_renpy(tmp_path):
    p = tmp_path / "script.rpy"
    p.write_text('label start:\n    play music "bgm.ogg"\n    e "Hello, [player]!"\n    "It was \\"cold\\"."\n'
                 '    menu:\n        "Go left":\n            jump left\n', encoding="utf-8")
    h = RenpyHandler()
    units = h.extract(p)
    assert [u.source for u in units] == ["Hello, [player]!", 'It was "cold".', "Go left"]
    h.write(p, units, {"Hello, [player]!": "Chào, [player]!", 'It was "cold".': 'Trời "lạnh".', "Go left": "Rẽ trái"})
    t = p.read_text(encoding="utf-8")
    assert 'e "Chào, [player]!"' in t and '"Trời \\"lạnh\\"."' in t and '"Rẽ trái":' in t and '"bgm.ogg"' in t


def test_rpgmaker(tmp_path):
    root = make_rpgmaker_mz(tmp_path / "g")
    h = RpgMakerHandler()
    m = root / "data" / "Map001.json"
    srcs = [u.source for u in h.extract(m)]
    assert "Welcome, \\N[1]!\nThe forest is dangerous at night." in srcs
    assert "Dark Forest" in srcs and "Tell me more" in srcs and "Elder" in srcs
    tr = {"Welcome, \\N[1]!\nThe forest is dangerous at night.": "Chào \\N[1]!\nKhu rừng\nrất nguy hiểm.",
          "Tell me more": "Kể thêm đi"}
    assert h.write(m, [], tr)
    data = json.loads(m.read_text(encoding="utf-8"))
    lst = data["events"][1]["pages"][0]["list"]
    assert [c["parameters"][0] for c in lst if c["code"] == 401] == ["Chào \\N[1]!", "Khu rừng", "rất nguy hiểm."]
    assert lst[4]["code"] == 102 and lst[4]["parameters"][0][0] == "Kể thêm đi"
    sysu = [u.source for u in h.extract(root / "data" / "System.json")]
    assert "Fight" in sysu and "There was no effect on %1!" in sysu


def test_locres_roundtrip(tmp_path):
    for version in (0, 1, 2, 3):
        loc = Locres(version, [LocNamespace("UI", 123, [LocEntry("Start", 1, 9, "Start Game"),
                                                        LocEntry("Quit", 2, 8, "Quit")]),
                               LocNamespace("", 5, [LocEntry("Dup", 3, 7, "Start Game")])])
        p = tmp_path / f"Game{version}.locres"
        p.write_bytes(loc.dump())
        again = Locres.load(p.read_bytes())
        assert again.version == version
        assert [e.text for ns in again.namespaces for e in ns.entries] == ["Start Game", "Quit", "Start Game"]
        h = LocresHandler()
        assert len(h.extract(p)) == 3
        h.write(p, [], {"Start Game": "Chơi mới"})
        final = Locres.load(p.read_bytes())
        assert [e.text for ns in final.namespaces for e in ns.entries] == ["Chơi mới", "Quit", "Chơi mới"]
        if version >= 2:
            assert final.namespaces[0].entries[0].key_hash == 1 and final.namespaces[0].name_hash == 123
