"""Unity Addressables (bundle tên băm) và bảng dữ liệu MonoBehaviour dạng "dòng = mã câu, cột = ngôn ngữ"."""
import base64
import json
import struct

from vietsub.formats import addressables as A
from vietsub.formats.unity import UnityAssetsHandler


def _catalog(aa, assets, crc=0):
    """assets: [(đường dẫn asset, tên bundle)] -> catalog.json tối thiểu."""
    ids, entries, buckets, extra = [], [], [], b""
    for asset, bundle in assets:
        bpath = "{UnityEngine.AddressableAssets.Addressables.RuntimePath}\\StandaloneWindows64\\" + bundle
        ids += [bpath, asset]
        opt = json.dumps({"m_Hash": "x", "m_Crc": crc}).encode("utf-16-le")
        bi = len(entries)
        entries.append((len(ids) - 2, 0, -1, 0, len(extra), 0, 0))
        extra += opt
        buckets.append([bi])
        entries.append((len(ids) - 1, 1, len(buckets) - 1, 0, -1, 0, 0))
    ed = struct.pack("<i", len(entries)) + b"".join(struct.pack("<7i", *e) for e in entries)
    bd = struct.pack("<i", len(buckets)) + b"".join(struct.pack("<ii", 0, len(b)) + struct.pack(f"<{len(b)}i", *b)
                                                   for b in buckets)
    (aa / "StandaloneWindows64").mkdir(parents=True)
    for _, bundle in assets:
        (aa / "StandaloneWindows64" / bundle).write_bytes(b"UnityFS")
    (aa / "catalog.json").write_text(json.dumps({
        "m_InternalIds": ids, "m_EntryDataString": base64.b64encode(ed).decode(),
        "m_BucketDataString": base64.b64encode(bd).decode(),
        "m_ExtraDataString": base64.b64encode(extra).decode(), "m_KeyDataString": ""}), encoding="utf-8")


def test_catalog_finds_text_bundles(tmp_path):
    aa = tmp_path / "aa"
    _catalog(aa, [("Assets/Excel/Auto/Texts/UIText.asset", "aaa111.bundle"),
                  ("Assets/Art/Fish/Tuna.png", "bbb222.bundle"),
                  ("Assets/Fonts/MainText_SDF.asset", "ccc333.bundle"),
                  ("Assets/Data/DialogText.asset", "ddd444.bundle")])
    found, crc = A.text_bundles(aa)
    assert sorted(p.name for p in found) == ["aaa111.bundle", "ddd444.bundle"] and crc == 0


def test_catalog_skips_crc_checked(tmp_path):
    aa = tmp_path / "aa"
    _catalog(aa, [("Assets/Texts/UIText.asset", "aaa111.bundle")], crc=12345)
    assert A.text_bundles(aa) == ([], 1)


def test_sheet_fields_detects_language_columns():
    tree = {"m_Name": "UIText", "SheetName": "x.xlsx",
            "dataArray": [{"name": "ok", "english": "OK", "korean": "확인", "french": "OK"}],
            "other": [{"value": 3}]}
    assert UnityAssetsHandler._sheet_fields(tree) == [("dataArray", "english", "name")]
    assert UnityAssetsHandler._sheet_fields({"rows": [{"id": 1, "text": "hi"}]}) == []


def test_raw_strings_english_only_and_splice():
    import struct
    from vietsub.formats.unity import _aligned_string, raw_strings

    def us(s):
        return _aligned_string(s)
    raw = (b"\0" * 8 + us("mistyWoodsTextMessageProvider") + struct.pack("<i", 1) + us("Misty Woods")
           + us("Bois brumeux") + us("Press any key to continue") + us("Appuie sur une touche pour continuer"))
    found = raw_strings(raw)
    assert [s for _, _, s in found] == ["Misty Woods", "Press any key to continue"]
    off, end, _ = found[0]
    new = raw[:off] + us("Rừng Sương Mù") + raw[end:]
    assert [s for _, _, s in raw_strings(new)] == ["Press any key to continue"]
    assert b"Bois brumeux" in new and len(new) % 4 == 0
