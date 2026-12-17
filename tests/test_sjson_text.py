"""Supergiant SJSON (Hades II): đọc trường chữ theo Id, ghi tại chỗ giữ nguyên định dạng."""
from pathlib import Path

from vietsub import detect
from vietsub.formats import sjson_text as sj

SAMPLE = '''﻿{
/* Data Lookup Key
  {{Variable}} "not a string" = here */
  lang = "en"
  Texts = [
    {
      Id = "Hecate_0063"
      InheritFrom = "BaseSubtitle"
      DisplayName = "Death to {#Emph}Chronos{#Prev}."
      Speaker = "NPC_Hecate_01"
      Event = "NPC_Hecate_01.Greet"
    }
    // a comment with "quotes"
    {
      Id = "MetaCurrency_Details"
      DisplayNameMaxLength = 20
      Description ="""
      · Found after {$Keywords.EncounterPlural} in {#BoldFormat}Erebus {#Prev}and beyond.
      """
    }
    {
      Id = "Quote"
      DisplayName = "She said \\"run\\"."
    }
  ]
}
'''


def _write(tmp_path: Path) -> Path:
    d = tmp_path / "Content" / "Game" / "Text" / "en"
    d.mkdir(parents=True)
    p = d / "HelpText.en.sjson"
    p.write_bytes(SAMPLE.replace("\n", "\r\n").encode("utf-8"))
    (d / "PatchNotes.en.sjson").write_text('{ Texts = [ { Id = "P" DisplayName = "Fixed bugs" } ] }', encoding="utf-8")
    return p


def test_extract_fields_with_context(tmp_path):
    p = _write(tmp_path)
    units = sj.SjsonTextHandler().extract(p)
    assert [(u.key, u.source) for u in units] == [
        ("Hecate_0063|DisplayName", "Death to {#Emph}Chronos{#Prev}."),
        ("MetaCurrency_Details|Description",
         "· Found after {$Keywords.EncounterPlural} in {#BoldFormat}Erebus {#Prev}and beyond."),
        ("Quote|DisplayName", 'She said "run".'),
    ]
    assert units[0].context == "Nhân vật nói: NPC_Hecate_01"


def test_write_in_place_keeps_layout(tmp_path):
    p = _write(tmp_path)
    h = sj.SjsonTextHandler()
    tr = {u.source: "Việt " + u.source for u in h.extract(p)}
    assert h.write(p, [], tr)
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and b"\n\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    assert 'DisplayName = "Việt Death to {#Emph}Chronos{#Prev}."' in text
    assert '"""\n      · Việt · Found' not in text and "      Việt · Found after" in text
    assert 'DisplayName = "Việt She said \\"run\\"."' in text
    assert '{{Variable}} "not a string" = here */' in text and 'Speaker = "NPC_Hecate_01"' in text
    again = [u.source for u in h.extract(p)]
    assert again == []                                 # đã là tiếng Việt: không đọc lại


def test_detect_supergiant(tmp_path):
    _write(tmp_path)
    (tmp_path / "Content" / "Fonts").mkdir()
    (tmp_path / "Content" / "Fonts" / "x.xnb").write_bytes(b"XNBw")
    info = detect.detect(tmp_path)
    assert info.engine == "Supergiant (SJSON)"
    assert [t.path.name for t in info.targets] == ["HelpText.en.sjson"]   # bỏ ghi chú bản vá
    assert "vi" not in info.flags


def test_modded_english_skips_vietnamese_with_latin1_accents(tmp_path):
    """File en đã bị bản Việt hóa sửa: "Thoát" (chỉ có dấu kiểu Latin-1) không bị coi là tiếng Anh."""
    d = tmp_path / "en"
    d.mkdir()
    p = d / "MiscText.en.sjson"
    p.write_text('{ Texts = [ { Id = "Q" DisplayName = "Thoát" } { Id = "C" DisplayName = "Chơi" } '
                 '{ Id = "E" DisplayName = "Quit Game" } ] }', encoding="utf-8")
    assert [u.source for u in sj.SjsonTextHandler().extract(p)] == ["Thoát", "Quit Game"]
    assert [u.source for u in sj.SjsonTextHandler(modded=True).extract(p)] == ["Quit Game"]
