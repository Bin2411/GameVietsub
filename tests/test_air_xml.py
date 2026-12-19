"""Bảng dịch XML của game Adobe AIR và thêm chữ Việt vào font nhúng .swf (dữ liệu tự tạo, không cần game)."""
import struct
import zlib
from pathlib import Path

from vietsub.detect import detect
from vietsub.formats import air_xml, swf_font as sf

XML = ('<?xml version="1.0" encoding="UTF-8"?>\n<language><TRANSLATION name="a"><ENGLISH>Open the door &amp; run\\n'
       'now</ENGLISH><RUSSIAN>Открой</RUSSIAN></TRANSLATION>\n<TRANSLATION name="b"><ENGLISH>Hello</ENGLISH>'
       '<NEDERLANDS>Hallo</NEDERLANDS></TRANSLATION></language>\n')


def test_extract_and_write_english_and_slot_columns(tmp_path):
    p = tmp_path / "game-translations.xml"
    p.write_text(XML, encoding="utf-8", newline="\n")
    h = air_xml.AirXmlHandler()
    units = h.extract(p)
    assert [u.source for u in units] == ["Open the door & run\nnow", "Hello"]
    assert units[0].context == "a"
    assert h.write(p, units, {"Open the door & run\nnow": "Mở cửa & chạy\nngay", "Hello": "Xin <chào>"})
    out = p.read_text(encoding="utf-8")
    assert "<ENGLISH>Mở cửa &amp; chạy\\nngay</ENGLISH><RUSSIAN>Открой</RUSSIAN>" in out
    assert "<ENGLISH>Xin &lt;chào&gt;</ENGLISH><NEDERLANDS>Xin &lt;chào&gt;</NEDERLANDS>" in out


def test_detect_air_game_and_official_vietnamese(tmp_path):
    (tmp_path / "Game.swf").write_bytes(b"FWS")
    (tmp_path / "game-translations.xml").write_text(XML, encoding="utf-8")
    info = detect(tmp_path)
    assert info.engine.startswith("Adobe AIR") and len(info.targets) == 1 and "vi" not in info.flags
    rows = "".join(f'<TRANSLATION name="k{i}"><General>Hi</General><Vietnamese>Chào {i}</Vietnamese></TRANSLATION>'
                   for i in range(6))
    (tmp_path / "game-translations.xml").write_text(f"<language>{rows}</language>", encoding="utf-8")
    info = detect(tmp_path)
    assert "vi" in info.flags and not info.targets


# ------------------------------------------------------------------ .swf tự tạo: font Latin có a-z A-Z, à, ı
def _box(x0, y0, x1, y1):
    return (x0, y0, [("L", x1, y0), ("L", x1, y1), ("L", x0, y1), ("L", x0, y0)])


def _glyph(ch):
    if ch == "à":
        return [_box(100, -1000, 900, 0), _box(400, -1500, 600, -1200)]
    if ch in "ij":
        return [_box(400, -1000, 600, 0), _box(400, -1400, 600, -1200)]
    top = -1400 if ch.isupper() else -1000
    return [_box(100, top, 900, 0)]


def _swf(chars):
    codes = sorted(ord(c) for c in chars)
    f = sf.Font(sf.Tag(sf.DEFINE_FONT3, b""), 7, 0x80 | 0x04, 1, b"Test\0",
                [(_glyph(chr(c)), (0, 1)) for c in codes], codes, ascent=1800, descent=400, leading=0,
                advances=[1000] * len(codes), raw_shapes=[None] * len(codes))
    f.bounds = [(100, 900, -1500, 0)] * len(codes)
    f.tag.body = sf.font_write(f)
    # chữ tĩnh dùng chỉ số của chữ "b" và "z"
    w = sf.BitWriter(); w.ub(5, 0)
    rect = w.bytes()
    m = sf.BitWriter(); m.ub(1, 0); m.ub(1, 0); m.ub(5, 0)
    gi = [codes.index(ord("b")), codes.index(ord("z"))]
    g = sf.BitWriter()
    for i in gi:
        g.ub(8, i); g.sb(12, 1000)
    rec = bytes([0x88]) + struct.pack("<HH", 7, 240) + bytes([2]) + g.bytes()
    text = struct.pack("<H", 9) + rect + m.bytes() + bytes([8, 12]) + rec + b"\0"
    s = sf.Swf(b"CWS", 10, bytes([0]) + struct.pack("<HH", 0x1800, 1),
               [f.tag, sf.Tag(sf.DEFINE_TEXT, text), sf.Tag(0, b"")])
    return sf.swf_write(s), gi


def test_swf_round_trip_and_vietnamese_glyphs_added():
    letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZàı"
    data, _ = _swf(letters)
    s = sf.swf_read(data)
    assert sf.swf_write(s) == data[:8] + zlib.compress(zlib.decompress(data[8:]), 9)
    new, n = sf.patch_swf_bytes(data)
    assert n == 1
    f = sf.font_read(sf.swf_read(new).tags[0])
    assert f.codes == sorted(f.codes)
    for ch in "ệơưđĐắỹỊ":
        assert ord(ch) in f.codes, ch
    k = f.codes.index(ord("ệ"))
    cs = f.glyphs[k][0]
    assert len(cs) >= 3                      # e + mũ + chấm dưới
    bb = sf.bbox(cs)
    assert bb[1] < -1000 and bb[3] > 0       # dấu trên đầu và dưới chân chữ


def test_swf_static_text_glyph_indices_follow_new_order():
    letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZàı"
    data, _ = _swf(letters)
    new, _ = sf.patch_swf_bytes(data)
    s = sf.swf_read(new)
    f = sf.font_read(s.tags[0])
    body = s.tags[1].body
    # header: id(2) rect(1) matrix(1) gbits abits
    gbits, abits = body[4], body[5]
    r = sf.BitReader(body, 6 + 1 + 4 + 1)

    r = sf.BitReader(body, 6 + 1 + 4 + 1)
    idx = []
    for _ in range(2):
        idx.append(r.ub(gbits)); r.sb(abits)
    assert [chr(f.codes[i]) for i in idx] == ["b", "z"]


def test_font_without_latin_or_with_cjk_is_left_alone():
    data, _ = _swf("0123456789bz")
    assert sf.patch_swf_bytes(data)[1] == 0


def test_air_resign_after_edit(tmp_path):
    """Gói AIR có chữ ký: sửa file làm chữ ký sai, ký lại bằng khóa của app thì hợp lệ trở lại."""
    import base64
    import hashlib
    from vietsub.formats import air_sign
    root = tmp_path / "g"
    (root / "META-INF").mkdir(parents=True)
    (root / "a.xml").write_text("<x>Hello</x>", encoding="utf-8")
    (root / "mimetype").write_text("application/vnd.adobe.air-application-installer-package+zip", encoding="utf-8")
    refs = "".join(
        f'<Reference URI="{n}"><DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"></DigestMethod>'
        f'<DigestValue>{base64.b64encode(hashlib.sha256((root / n).read_bytes()).digest()).decode()}</DigestValue>'
        "</Reference>" for n in ("a.xml", "mimetype"))
    (root / air_sign.SIG).write_text(
        '<signatures>\n  <Signature xmlns="http://www.w3.org/2000/09/xmldsig#" Id="PackageSignature">\n'
        '    <SignedInfo>\n      <CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>\n'
        '      <Reference URI="#PackageContents">\n        <DigestValue>x</DigestValue>\n      </Reference>\n'
        '    </SignedInfo>\n    <SignatureValue Id="PackageSignatureValue">AA==</SignatureValue>\n'
        '    <KeyInfo><X509Data><X509Certificate>AA==</X509Certificate></X509Data></KeyInfo>\n'
        f'    <Object>\n      <Manifest Id="PackageContents">\n        {refs}\n      </Manifest>\n    </Object>\n'
        '    <Object xmlns:xades="http://uri.etsi.org/01903/v1.1.1#" ><x/></Object>\n  </Signature>\n</signatures>\n',
        encoding="utf-8")
    key = tmp_path / "key.json"
    air_sign.resign(root, key)
    assert air_sign.verify(root)
    (root / "a.xml").write_text("<x>Xin chào</x>", encoding="utf-8")
    assert not air_sign.verify(root)
    assert air_sign.resign(root, key) == 1
    assert air_sign.verify(root) and "xades" not in (root / air_sign.SIG).read_text(encoding="utf-8")


def test_air_license_locked_writes_plain(tmp_path):
    """Gói có giấy phép HARMAN (META-INF/AIR/license.txt): không sửa .swf, bản dịch ghi không dấu."""
    from vietsub.formats import air_xml
    from vietsub.formats.air_sign import program_locked
    (tmp_path / "META-INF" / "AIR").mkdir(parents=True)
    (tmp_path / "META-INF" / "AIR" / "license.txt").write_text("LIC00", encoding="utf-8")
    assert program_locked(tmp_path)
    x = tmp_path / "game-translations.xml"
    x.write_text('<root><TRANSLATION name="a"><ENGLISH>Hello</ENGLISH></TRANSLATION></root>', encoding="utf-8")
    h = air_xml.AirXmlHandler(tmp_path, plain=True)
    units = h.extract(x)
    assert h.write(x, units, {"Hello": "Xin chào, đường ơi"})
    assert "<ENGLISH>Xin chao, duong oi</ENGLISH>" in x.read_text(encoding="utf-8")


def test_air_writes_danish_slot(tmp_path):
    from vietsub.formats import air_xml
    x = tmp_path / "game-translations.xml"
    x.write_text('<root><TRANSLATION name="a"><ENGLISH>Hello</ENGLISH><DANISH>Hej</DANISH></TRANSLATION></root>',
                 encoding="utf-8")
    h = air_xml.AirXmlHandler(tmp_path)
    assert h.write(x, h.extract(x), {"Hello": "Xin chào"})
    t = x.read_text(encoding="utf-8")
    assert "<ENGLISH>Xin chào</ENGLISH>" in t and "<DANISH>Xin chào</DANISH>" in t
