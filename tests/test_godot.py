"""Godot: gói .pck (riêng hoặc gắn vào exe) và OptimizedTranslation."""
import struct

from vietsub.formats import godot as G


def opt_translation(locale, msgs):
    """Resource OptimizedTranslation tối thiểu: mỗi key một bucket, chuỗi không nén."""
    strings, bt, ht = bytearray(), [], []
    for h, s in msgs:
        b = s.encode() + b"\0"
        ht.append(len(bt))
        bt += [1, 0, h, len(strings), len(b), len(b)]
        strings += b
    pad = (-len(strings)) % 4
    loc = locale.encode() + b"\0"
    props = (struct.pack("<iii", 3, 5, len(loc)) + loc
             + struct.pack("<iii", 4, 32, len(ht)) + struct.pack(f"<{len(ht)}i", *ht)
             + struct.pack("<iii", 5, 32, len(bt)) + struct.pack(f"<{len(bt)}i", *bt)
             + struct.pack("<iii", 6, 31, len(strings)) + bytes(strings) + b"\0" * pad
             + struct.pack("<ii", 7, 1))
    return b"RSRC" + b"\0" * 40 + b"\x15\x00\x00\x00OptimizedTranslation\x00" + struct.pack("<i", 5) + props + b"RSRC"


def pck(files, embedded=False):
    """Gói v2; embedded=True: gắn sau một 'exe' giả kèm đuôi [cỡ][GDPC]."""
    prefix = b"MZ" + b"\0" * 62 if embedded else b""
    index = b""
    blobs = b""
    header_len = 4 + 16 + 12 + 64 + 4 + sum(4 + len(p.encode()) + 16 + 16 + 4 for p, _ in files)
    base = len(prefix) + header_len
    for p, d in files:
        index += struct.pack("<i", len(p.encode())) + p.encode() + struct.pack("<qq", len(blobs), len(d)) + b"\0" * 20
        blobs += d
    body = b"GDPC" + struct.pack("<4i", 2, 4, 1, 0) + struct.pack("<iq", 0, base) + b"\0" * 64 \
        + struct.pack("<i", len(files)) + index + blobs
    out = prefix + body
    if embedded:
        out += struct.pack("<q", len(body)) + b"GDPC"
    return out


def test_translation_roundtrip_in_embedded_pck(tmp_path):
    exe = tmp_path / "game.exe"
    en = opt_translation("EN", [(111, "START"), (222, "YOU ARE DEAD")])
    fr = opt_translation("FR", [(111, "COMMENCER")])
    exe.write_bytes(pck([("res://loc/sheet.EN.translation", en), ("res://loc/sheet.FR.translation", fr)],
                        embedded=True))
    h = G.GodotPckHandler()
    units = h.extract(exe)
    assert sorted(u.source for u in units) == ["START", "YOU ARE DEAD"]
    assert h.write(exe, units, {"START": "BẮT ĐẦU", "YOU ARE DEAD": "BẠN ĐÃ CHẾT"})
    p = G.read_pck(exe)
    got = {}
    for e in p.entries:
        t = G.parse_opt_translation(G.read_entry(p, e))
        got[t.locale] = dict(G.messages(t))
    assert got == {"EN": {111: "BẮT ĐẦU", 222: "BẠN ĐÃ CHẾT"}, "FR": {111: "COMMENCER"}}
    assert exe.read_bytes()[:2] == b"MZ"


def test_standalone_pck(tmp_path):
    f = tmp_path / "game.pck"
    f.write_bytes(pck([("res://t.en.translation", opt_translation("en", [(5, "Hello there")]))]))
    h = G.GodotPckHandler()
    assert [u.source for u in h.extract(f)] == ["Hello there"]
    assert h.write(f, [], {"Hello there": "Xin chào"})
    assert [u.source for u in h.extract(f)] == ["Xin chào"]
