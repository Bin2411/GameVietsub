import json
import struct
from pathlib import Path

import pytest

from vietsub.formats import xnb
from vietsub.formats.lzx import xnb_decompress

DICT_READER = ("Microsoft.Xna.Framework.Content.DictionaryReader`2[[System.String, mscorlib],"
               "[System.String, mscorlib]]")


def _w7(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _ws(s):
    b = s.encode("utf-8")
    return _w7(len(b)) + b


def _body(d):
    b = _w7(2) + _ws(DICT_READER) + b"\0\0\0\0" + _ws("Microsoft.Xna.Framework.Content.StringReader") + b"\0\0\0\0"
    b += _w7(0) + _w7(1) + struct.pack("<i", len(d))
    for k, v in d.items():
        b += _w7(2) + _ws(k) + _w7(2) + _ws(v)
    return b


def _xnb(body, compressed=None):
    if compressed is None:
        return b"XNBw\x05\x01" + struct.pack("<I", 10 + len(body)) + body
    return b"XNBw\x05\x81" + struct.pack("<II", 14 + len(compressed), len(body)) + compressed


def _lzx_stored(data: bytes) -> bytes:
    """Một frame LZX chỉ gồm block không nén (kiểu 3)."""
    bits = "0" + "011" + format(len(data), "024b")
    bits += "0" * (-len(bits) % 16)
    words = b"".join(struct.pack("<H", int(bits[i:i + 16], 2)) for i in range(0, len(bits), 16))
    block = words + struct.pack("<III", 1, 1, 1) + data + (b"\0" if len(data) & 1 else b"")
    assert len(data) <= 0x8000
    return bytes([0xFF, len(data) >> 8, len(data) & 0xFF, len(block) >> 8, len(block) & 0xFF]) + block


SAMPLE = {
    "Mon": "Hello there, farmer.$h",
    "Event1": 'none/-100 -100/farmer 5 5 0/speak Abigail "Nice to see you here."/pause 500/end',
}


def test_read_uncompressed_and_lzx_stored():
    body = _body(SAMPLE)
    assert xnb.read_string_dict(_xnb(body)) == SAMPLE
    assert xnb_decompress(_lzx_stored(body), 0, len(_lzx_stored(body)), len(body)) == body
    assert xnb.read_string_dict(_xnb(body, _lzx_stored(body))) == SAMPLE


def test_pieces_and_apply_on_event_script():
    v = SAMPLE["Event1"]
    got = dict(xnb.pieces("Data/Events/Town", v))
    assert list(got.values()) == ["Nice to see you here."]
    loc = next(iter(got))
    out = xnb.apply(v, {loc: "Rất vui gặp bạn."})
    assert out == v.replace("Nice to see you here.", "Rất vui gặp bạn.")
    assert dict(xnb.pieces("Characters/Dialogue/Sam", "Hi!$h")) == {"w": "Hi!$h"}


def test_handler_writes_content_patcher_pack(tmp_path):
    content = tmp_path / "Content"
    (content / "Data" / "Events").mkdir(parents=True)
    (content / "Characters" / "Dialogue").mkdir(parents=True)
    (content / "Data" / "Events" / "Town.xnb").write_bytes(_xnb(_body({"Event1": SAMPLE["Event1"]})))
    (content / "Characters" / "Dialogue" / "Sam.xnb").write_bytes(_xnb(_body({"Mon": SAMPLE["Mon"]})))
    (content / "Characters" / "Dialogue" / "Sam.fr-FR.xnb").write_bytes(_xnb(_body({"Mon": "Bonjour."})))
    h = xnb.XnbContentPatcherHandler(content)
    out = tmp_path / "Mods" / "[CP] GameVietsub" / "content.json"
    units = h.extract(out)
    assert sorted(u.source for u in units) == ["Hello there, farmer.$h", "Nice to see you here."]
    assert h.write(out, units, {"Nice to see you here.": 'Rất "vui" gặp bạn.', "Hello there, farmer.$h": "Chào bác nông dân.$h"})
    d = json.loads(out.read_text(encoding="utf-8"))
    by = {c["Target"]: c["Entries"] for c in d["Changes"]}
    assert by["Characters/Dialogue/Sam"] == {"Mon": "Chào bác nông dân.$h"}
    assert "speak Abigail \"Rất 'vui' gặp bạn.\"" in by["Data/Events/Town"]["Event1"]
    assert json.loads((out.parent / "manifest.json").read_text(encoding="utf-8"))["ContentPackFor"]


REAL = Path("D:/SteamLibrary/steamapps/common/Stardew Valley/Content/Strings/UI.xnb")


@pytest.mark.skipif(not REAL.exists(), reason="không có Stardew Valley trên máy")
def test_real_lzx_file():
    d = xnb.read_string_dict(REAL.read_bytes())
    assert d and len(d) > 100
