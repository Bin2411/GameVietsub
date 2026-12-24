"""Frostbite (mục lục nhị phân + cas): dữ liệu tổng hợp, không cần game thật."""
import hashlib
import io
import os
import struct
from pathlib import Path

import pytest

from vietsub.backup import BackupManager
from vietsub.formats import frostbite as fb

PKG = "streaminginstall/basepackage"


# ------------------------------------------------------------------ dựng dữ liệu giả
def _uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _db(v):
    """-> (kiểu, dữ liệu) DbObject."""
    if isinstance(v, dict):
        body = b"".join(bytes([t]) + k.encode() + b"\0" + d for k, (t, d) in ((k, _db(x)) for k, x in v.items()))
        body += b"\0"
        return 0x82, _uleb(len(body)) + body
    if isinstance(v, list):
        body = b"".join(bytes([t]) + d for t, d in map(_db, v)) + b"\0"
        return 0x81, _uleb(len(body)) + body
    if isinstance(v, bool):
        return 0x06, bytes([v])
    if isinstance(v, int):
        return 0x08, struct.pack("<i", v)
    s = v.encode() + b"\0"
    return 0x07, _uleb(len(s)) + s


def _signed(payload: bytes) -> bytes:
    return b"\x00\xd1\xce\x01" + b"\x5a" * (fb.TOC_START - 4) + payload


def _layout() -> bytes:
    t, d = _db({"superBundles": [{"name": "Win32/loctext/en"}],
                "installManifest": {"platform": "Win32",
                                    "installChunks": [{"name": PKG + "/fr", "persistentIndex": 3},
                                                      {"name": PKG, "persistentIndex": 7}]}})
    return _signed(bytes([t]) + d)


def _huffman(names):
    chars = sorted({c for n in names for c in n} | {"\0"})
    tree, codes = [], {}

    def build(cs, path):
        if len(cs) == 1:
            codes[cs[0]] = path
            return (~ord(cs[0])) & 0xFFFFFFFF
        h = len(cs) // 2
        left, right = build(cs[:h], path + [0]), build(cs[h:], path + [1])
        tree.append((left, right))
        return len(tree) - 1
    build(chars, [])
    # gốc phải là cặp cuối: build() thêm gốc sau cùng nên đã đúng
    bits, starts = [], []
    for n in names:
        starts.append(len(bits))
        for c in n + "\0":
            bits += codes[c]
    words = [0] * ((len(bits) + 31) // 32)
    for i, b in enumerate(bits):
        words[i >> 5] |= b << (i & 31)
    return [v for pair in tree for v in pair], words, starts


def _manifest(ebx, res):
    """ebx: [(tên, cỡ, dữ liệu lưu)], res: [(tên, cỡ, kiểu, rid, dữ liệu lưu)]."""
    names = b""
    offs = []
    for n in [e[0] for e in ebx] + [r[0] for r in res]:
        offs.append(len(names))
        names += n.encode() + b"\0"
    tot = len(ebx) + len(res)
    body = bytearray()
    body += b"".join(hashlib.sha1(x[-1]).digest() for x in ebx + res)
    for (n, c, _), o in zip(ebx, offs):
        body += struct.pack("<II", o, c)
    for (n, c, *_), o in zip(res, offs[len(ebx):]):
        body += struct.pack("<II", o, c)
    body += b"".join(struct.pack("<I", r[2]) for r in res)
    body += b"\0" * 16 * len(res)
    body += b"".join(struct.pack("<Q", r[3]) for r in res)
    head = struct.pack("<7I", tot, len(ebx), len(res), 0, 0, 0, 0)
    so = 4 + len(head) + len(body)
    head = struct.pack("<7I", tot, len(ebx), len(res), 0, so, 0, 0)
    m = struct.pack(">I", 0xD68E799D) + head + bytes(body) + names
    return struct.pack(">I", len(m)) + m


def _toc(bundles):
    """bundles: [(tên, [(cid, vị trí, cỡ)])] → toc nhị phân; mục thứ 2 trở đi cùng cas id dùng cờ 0."""
    tree, words, starts = _huffman([b[0] for b in bundles])
    nb = len(bundles)
    hmap = 0x3C
    bdata = hmap + 4 * nb
    names = bdata + 16 * nb
    treeo = names + 4 * len(words)
    blobs = treeo + 4 * len(tree)
    inline = bytearray()
    recs = []
    for (name, ents), st in zip(bundles, starts):
        eo = 0x20
        body = bytearray()
        flags = bytearray()
        prev = None
        for cid, o, z in ents:
            if cid != prev:
                body += bytes(cid)
                flags.append(1)
            else:
                flags.append(0)
            prev = cid
            body += struct.pack(">II", o, z)
        b = struct.pack(">8I", 0, 0, eo + len(body), len(ents), eo, eo, eo, 0) + body + flags
        recs.append((st, len(b) | fb.INLINE, blobs + len(inline)))
        inline += b
    h = struct.pack(">15I", hmap, bdata, nb, blobs, blobs, 0, blobs, blobs, names, blobs, 0, 4,
                    len(words), len(tree), treeo)
    p = bytearray(h)
    p += b"".join(struct.pack(">I", i) for i in range(nb))
    p += b"".join(struct.pack(">IIQ", *r) for r in recs)
    p += b"".join(struct.pack(">I", w) for w in words)
    p += b"".join(struct.pack(">I", v) for v in tree)
    p += inline
    return _signed(bytes(p))


def _loc(strings, ids=None):
    ids = ids or list(range(100, 100 + len(strings)))
    head = struct.pack("<11I", 0, 0x64, 0xA05CA46F, len(ids), 0, 0, len(strings), 0, 0, 0, 0)
    t = fb.LocTable(head, [(i, sid, 0) for i, sid in enumerate(ids)], list(strings))
    return fb.build_loc(t)


def _latin_font():
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from vietsub.vi_fonts import font_bytes
    src = TTFont(io.BytesIO(font_bytes(False)))
    sub = subset.Subsetter(subset.Options())
    sub.populate(text="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZàáâãăÀÁÂÃĂÐıx ")
    sub.subset(src)
    buf = io.BytesIO()
    src.save(buf)
    return buf.getvalue()


STRINGS = ["Find the Thermite", "Open the Hangar Door", "ID_CREDITS_TEAM", "Get to Safety"]


def make_game(root: Path, font: bytes | None = None, fr_ids=None, strings=STRINGS) -> Path:
    data = root / "Data"
    w = data / "Win32"
    (w / "loctext").mkdir(parents=True)
    (data / "layout.toc").write_bytes(_layout())
    cas_dir = w / PKG
    cas_dir.mkdir(parents=True)
    cid = (0, 0, 7, 2)
    cas = bytearray(b"\xEE" * 100)                    # dữ liệu khác của cas

    def put(b):
        o = len(cas)
        cas.extend(b)
        return o, len(b)
    loc = _loc(strings)
    stored = fb.compress_to(loc, len(fb.compress(loc)) + 400)      # ô có chỗ cho bản dịch
    m = _manifest([], [("game/localization/texttable/en/globalmaster", len(loc), 0x5E862E05, 0x99, stored)])
    mo = put(m)
    lo = put(stored)
    bundles = [("win32/loctext/en/text", [(cid, *mo), (cid, *lo)])]
    (w / "loctext" / "en.toc").write_bytes(_toc(bundles))
    if fr_ids:
        fr = _loc(["Texte"] * len(fr_ids), fr_ids)
        fs = fb.compress(fr)
        a = put(_manifest([], [("game/localization/texttable/fr/x", len(fr), 0x5E862E05, 0x98, fs)]))
        (w / "loctext" / "fr.toc").write_bytes(_toc([("win32/loctext/fr/text", [(cid, *a), (cid, *put(fs))])]))
    if font is not None:
        ebx = b"RIFF" + b"\0" * 60
        fs = fb.compress_to(font, len(fb.compress(font)) + 30000)
        m2 = _manifest([("game/ui/fonts/f", len(ebx), ebx)], [("game/ui/fonts/f", len(font), fb.FONT_RES, 7, fs)])
        a, b2, c = put(m2), put(ebx), put(fs)
        a2 = put(m2)
        (w / "ui.toc").write_bytes(_toc([(f"win32/game/ui/fontconfiguration_{n}", [(cid, *x), (cid, *b2), (cid, *c)])
                                         for n, x in (("english", a), ("french", a2))]))
    (cas_dir / "cas_02.cas").write_bytes(bytes(cas))
    return root


# ------------------------------------------------------------------ test
def test_huffman_names_and_detect(tmp_path):
    root = make_game(tmp_path / "g", font=_latin_font())
    assert fb.is_frostbite(root)
    assert not fb.is_frostbite(tmp_path)
    names = [b.name for b in fb.read_toc((root / "Data/Win32/ui.toc").read_bytes())]
    assert names == ["win32/game/ui/fontconfiguration_english", "win32/game/ui/fontconfiguration_french"]
    bs = fb.read_toc((root / "Data/Win32/loctext/en.toc").read_bytes())
    assert bs[0].name == "win32/loctext/en/text" and [e.cid for e in bs[0].entries] == [(0, 0, 7, 2)] * 2


def test_loc_roundtrip_and_extract(tmp_path):
    root = make_game(tmp_path / "g")
    b = _loc(STRINGS)
    t = fb.parse_loc(b)
    assert t.strings == STRINGS and fb.build_loc(t) == b
    h = fb.FrostbiteHandler(root)
    toc = fb.loc_tocs(h.lay)[0]
    units = h.extract(toc)
    assert [u.source for u in units] == ["Find the Thermite", "Open the Hangar Door", "Get to Safety"]
    assert units[0].context.endswith("#100")


def test_compress_blocks_roundtrip():
    import os
    raw = b"abc" * 50000 + os.urandom(70000)            # có khối không nén được
    assert fb.decompress(fb.compress(raw)) == raw


def test_compress_to_fills_slot_exactly():
    raw = "".join(f"Câu số {i} trong bảng chữ\n" for i in range(9000)).encode()
    need = len(fb.compress(raw, 22))
    for slot in (need + 8, need + 9, need + 5000, need + 150000):
        blob = fb.compress_to(raw, slot)
        assert len(blob) == slot and fb.decompress(blob) == raw
    with pytest.raises(fb.DoesNotFit):
        fb.compress_to(raw, need // 2)


def test_write_in_place_keeps_toc_and_restores(tmp_path):
    root = make_game(tmp_path / "g", font=_latin_font())
    w = root / "Data/Win32"
    toc, cas = w / "loctext/en.toc", w / PKG / "cas_02.cas"
    tocs = {p: p.read_bytes() for p in w.rglob("*.toc")}
    orig = cas.read_bytes()
    bk = BackupManager("fb", root, base=tmp_path / "bk")
    h = fb.FrostbiteHandler(root)
    units = h.extract(toc)
    assert h.write(toc, units, {u.source: "Việt " + u.source for u in units})
    logs = []
    assert h.finalize(bk, logs.append) == 2           # bảng chữ + 1 font
    assert {p: p.read_bytes() for p in tocs} == tocs  # toc có chữ ký: không đổi byte nào
    assert cas.stat().st_size == len(orig) and cas.read_bytes()[:100] == orig[:100]
    h2 = fb.FrostbiteHandler(root)
    r, t = h2.tables(toc)[0]
    assert t.strings == ["Việt Find the Thermite", "Việt Open the Hangar Door", "ID_CREDITS_TEAM",
                         "Việt Get to Safety"]
    assert r.man.res[0][1] == len(fb.build_loc(t))    # cỡ gốc trong bản kê đã cập nhật
    e = r.entry
    assert r.man.raw[36:56] == hashlib.sha1(fb.read_cas(cas, e.off, e.size)).digest()
    from vietsub.formats import ttf_vi
    refs = fb.font_res(h2.lay)
    assert len(refs) == 2                             # font dùng chung: bản kê của cả hai bundle đều được sửa
    for fr, _ in refs:
        data = fb.read_res(h2.lay, fr)
        assert ttf_vi.missing(data) == [] and fr.man.res[0][1] == len(data)
    assert bk.restore(lambda m: None) == (1, 0)
    assert cas.read_bytes() == orig


def test_too_long_translation_is_not_written(tmp_path):
    root = make_game(tmp_path / "g")
    cas = root / "Data/Win32" / PKG / "cas_02.cas"
    orig, logs = cas.read_bytes(), []
    h = fb.FrostbiteHandler(root)
    toc = fb.loc_tocs(h.lay)[0]
    units = h.extract(toc)
    h.write(toc, units, {u.source: os.urandom(900).hex() for u in units})
    assert h.finalize(BackupManager("fb", root, base=tmp_path / "bk"), logs.append) == 0
    assert cas.read_bytes() == orig and any("KHÔNG ghi" in m for m in logs)


def test_strings_missing_from_other_languages(tmp_path):
    """Câu không ngôn ngữ nào khác có: không dịch, và được bỏ trống khi bản dịch không vừa ô."""
    root = make_game(tmp_path / "g", fr_ids=[100, 101, 102])
    h = fb.FrostbiteHandler(root)
    toc = fb.loc_tocs(h.lay)[0]
    assert [u.source for u in h.extract(toc)] == ["Find the Thermite", "Open the Hangar Door"]
    (_r, t), = h.tables(toc)
    t.strings[3] = os.urandom(3000).hex()
    n, blob = h._fit_table(t, 600, lambda m: None)
    assert len(blob) == 600 and fb.parse_loc(fb.decompress(blob)).strings == STRINGS[:3] + [""]


def test_backup_ranges_skips_changed_file(tmp_path):
    f = tmp_path / "g" / "a.cas"
    f.parent.mkdir()
    f.write_bytes(bytes(range(100)))
    bm = BackupManager("k", f.parent, base=tmp_path / "bk")
    bm.backup_ranges(f, [(10, 5), (50, 4)])
    f.write_bytes(b"x" * 100)
    bm.record_written(f)
    f.write_bytes(b"y" * 100)                         # game cập nhật sau khi Việt hóa
    assert bm.restore(lambda m: None) == (0, 1)
    assert f.read_bytes() == b"y" * 100
    kept = sorted(p.read_bytes() for p in (bm.dir / "stale").rglob("*.part"))
    assert kept == [bytes(range(10, 15)), bytes(range(50, 54))]


def test_detect_frostbite(tmp_path):
    from vietsub import detect
    root = make_game(tmp_path / "Game")
    info = detect.detect(root)
    assert info.engine.startswith("Frostbite")
    assert [t.path.name for t in info.targets] == ["en.toc"]
    assert isinstance(info.targets[0].handler, fb.FrostbiteHandler)


def test_detect_already_vietnamese(tmp_path):
    from vietsub import detect
    root = make_game(tmp_path / "Game", strings=["Tìm thuốc nổ ở đây"] * 60)
    assert "vi" in detect.detect(root).flags
