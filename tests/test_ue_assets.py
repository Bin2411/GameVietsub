"""FText nằm trong asset Unreal (DataTable...) và bản dịch qua Game.locres."""
import struct

from vietsub.formats import ue_assets as A
from vietsub.formats.unreal import Locres


def fstr(s):
    try:
        b = s.encode("ascii") + b"\0"
        return struct.pack("<i", len(b)) + b
    except UnicodeEncodeError:
        b = s.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(b) // 2)) + b


def ftext(ns, key, src, flags=0):
    return struct.pack("<i", flags) + b"\0" + fstr(ns) + fstr(key) + fstr(src)


def test_scan_finds_ftexts_in_datatable_bytes():
    data = (b"\x00\x03\x00\x00\x00\x00" + ftext("DT_Item", "ITEM_1", "Ring of Water Resistance")
            + b"\x04\x00\x00\x00\x02\x00\x00\x00\x00\x03\x00\x00\x00" + ftext("DT_Item", "ITEM_2", "Café — ổn"))
    assert A.scan_ftexts(data) == [("DT_Item", "ITEM_1", "Ring of Water Resistance"),
                                   ("DT_Item", "ITEM_2", "Café — ổn")]


def test_source_hash_matches_unreal_strcrc32():
    # giá trị tham chiếu: FCrc::StrCrc32 = CRC32 trên từng ký tự 4 byte
    import zlib
    assert A.source_hash("Hello") == zlib.crc32("Hello".encode("utf-32-le"))
    assert A.source_hash("") == 0


def test_pick_prefers_english_variant():
    class E:
        def __init__(self, p): self.path, self.uncompressed = p, 100
    es = [E("../../../Pal/Content/Pal/DataTable/Text/DT_ItemNameText.uexp"),
          E("../../../Pal/Content/L10N/en/Pal/DataTable/Text/DT_ItemNameText.uexp"),
          E("../../../Pal/Content/L10N/ja/Pal/DataTable/Text/DT_ItemNameText.uexp"),
          E("../../../Pal/Content/Pal/Texture/T_ItemText.uexp")]
    assert [e.path for e in A.pick_text_assets(es)] == [es[1].path]
    assert A.locres_path(es[1].path) == "../../../Pal/Content/Localization/Game/en/Game.locres"


def test_locres_v1_roundtrip():
    from vietsub.formats.unreal import LocEntry, LocNamespace
    loc = Locres(1, [LocNamespace("DT_Item", 0, [LocEntry("ITEM_1", 0, A.source_hash("Ring"), "Nhẫn")])])
    back = Locres.load(loc.dump())
    e = back.namespaces[0].entries[0]
    assert (back.version, e.key, e.text, e.source_hash) == (1, "ITEM_1", "Nhẫn", A.source_hash("Ring"))
