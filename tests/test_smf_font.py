"""Font SMF3 (Santa Monica Studio): đọc/ghi, ghép chữ tiếng Việt vào font distance-field, ghi kèm khi dịch."""
import struct
from pathlib import Path

import pytest

from vietsub.formats import sms_wad as w
from vietsub.formats import smf_font as sf

from test_sms_wad import MSGS, _entry

# hình khối đơn giản (x0, y0, x1, y1) trong khung glyph (px), khung đặt sát nét
LOW = [(0, 0, 10, 14)]
UP = [(0, 0, 12, 20)]


def _accent(base, mark, upper=False):
    """Chữ có dấu: dấu (x0, x1, cao) đặt trên thân, cách 2 px; trả về (khối, cao khung)."""
    bh = 20 if upper else 14
    x0, x1, mh = mark
    shift = mh + 3
    return [(a, b + shift, c, d + shift) for a, b, c, d in base] + [(x0, 0, x1, mh)], bh + shift


def _w(c):            # mỗi chữ một bề rộng (font thật không có hai chữ cùng hình)
    return 8 + ord(c) % 7


SHAPES = {}
for c in "abcefghijklmnopqrstuvwxyz":
    SHAPES[c] = ([(0, 0, _w(c), 14)], 14, 0)
for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    SHAPES[c] = ([(0, 0, _w(c) + 2, 20)], 20, 0)
SHAPES["d"] = ([(7, 0, 10, 20), (0, 6, 10, 20)], 20, 0)
SHAPES["ı"] = ([(0, 0, 3, 14)], 14, 0)
SHAPES["Ð"] = (UP, 20, 0)
SHAPES["."] = ([(0, 0, 3, 3)], 3, 0)
SHAPES["-"] = ([(0, 0, 8, 2)], 7, -5)
SHAPES["’"] = ([(0, 0, 2, 4)], 14, -10)
for acc, base, mark in (("é", "e", (6, 10, 5)), ("ò", "o", (0, 4, 5)), ("ã", "a", (0, 10, 3)), ("č", "c", (2, 8, 4))):
    sh, h = _accent(SHAPES[base][0], mark)
    SHAPES[acc] = (sh, h, 0)
    sh, h = _accent(SHAPES[base.upper()][0], (mark[0] + 1, mark[1] + 2, mark[2]), True)
    SHAPES[acc.upper()] = (sh, h, 0)


def _field(px, W, x0, y0, rects, box_w, box_h, pad=8):
    for y in range(y0 - pad, y0 + box_h + pad):
        for x in range(x0 - pad, x0 + box_w + pad):
            best = 0
            for a, b, c, d in rects:
                cx, cy = x + 0.5 - x0, y + 0.5 - y0
                dx = max(a - cx, cx - c)
                dy = max(b - cy, cy - d)
                sd = -max(dx, dy) if dx <= 0 and dy <= 0 else -(max(dx, 0) ** 2 + max(dy, 0) ** 2) ** 0.5
                best = max(best, min(255, max(0, round(sf.E + sf.K * sd))))
            px[y * W + x] = max(px[y * W + x], best)


def _font(name="Test"):
    W, H = 512, 256
    px = bytearray(W * H)
    recs, x, y = [], 12, 12
    for ch, (rects, top, depth) in sorted(SHAPES.items(), key=lambda kv: ord(kv[0])):
        bw = max(r[2] for r in rects)
        bh = max(r[3] for r in rects)
        if x + bw + 12 > W:
            x, y = 12, y + 44
        _field(px, W, x, y, rects, bw, bh)
        recs.append((ord(ch), x * 8, y * 8, top * 8, (bh - top) * 8 if depth == 0 else depth * 8, 0, bw * 8,
                     (bw + 2) * 8))
        x += bw + 24
    kern = [(ord("a"), -10)]
    head = bytearray(sf.HEAD)
    head[:4] = b"SMF3"
    head[4:4 + len(name)] = name.encode()
    struct.pack_into("<HH", head, 0x48, W, H)
    smf = bytes(head)
    body = b""
    for code, gx, gy, top, bottom, lsb, gw, adv in recs:
        kc = 1 if code == ord("T") else 0
        body += struct.pack("<HHHhhHHHIHH", gx, gy, top, bottom, lsb, gw, adv, 0, code, kc, 0)
    smf = bytearray(smf + body + b"".join(struct.pack("<Hh", *k) for k in kern))
    struct.pack_into("<H", smf, 0x50, len(recs))
    struct.pack_into("<H", smf, 0x58, len(kern))
    tex = bytes(px) + bytes(12)
    desc = bytearray(0x100)
    struct.pack_into("<HH", desc, 0, len(desc), len(tex) >> 16)
    g = 4
    desc[g:g + 4] = b"GNF "
    struct.pack_into("<I", desc, g + 0x0c, W * H)
    struct.pack_into("<I", desc, g + 0x18, (W - 1) | ((H - 1) << 14) | 0x70000000)
    desc[g + 0x30:g + 0x34] = b"USER"
    desc[g + 0x38:g + 0x40] = b"\x01" * 8
    return bytes(smf), tex, bytes(desc)


def test_parse_dump_roundtrip_and_gnf():
    smf, tex, desc = _font()
    s = sf.parse_smf(smf)
    assert sf.dump_smf(s) == smf and s.name == "Test" and s.size == (512, 256)
    assert s.kern[ord("T")] == [(ord("a"), -10)]
    assert sf.gnf_size(desc)[1:] == (512, 256)


def test_patch_font_adds_every_vietnamese_letter():
    smf, tex, desc = _font()
    r = sf.patch_font(smf, tex, desc)
    assert r is not None
    new_smf, new_tex, new_desc, added = r
    want = {c for c in sf.VI_CHARS if c not in SHAPES}
    assert set(added) == want
    s = sf.parse_smf(new_smf)
    W, H = s.size
    assert sf.gnf_size(new_desc)[1:] == (W, H) and len(new_tex) == W * H + 12
    assert new_desc[4 + 0x38:4 + 0x40] != b"\x01" * 8                    # hash nội dung đổi theo ảnh mới
    assert sf.dump_smf(s) == new_smf and list(s.glyphs) == sorted(s.glyphs)
    assert (ord("ấ"), -10) in s.kern[ord("T")]                           # kerning theo chữ gốc
    assert s.glyphs[ord("Đ")].x == s.glyphs[ord("Ð")].x                   # Đ dùng lại hình Ð
    # glyph cũ giữ nguyên ảnh
    from PIL import Image
    old = Image.frombytes("L", (512, 256), tex[:512 * 256])
    new = Image.frombytes("L", (W, H), new_tex[:W * H])
    g = s.glyphs[ord("e")]
    box = (g.x // 8, g.y // 8, (g.x + g.w) // 8, (g.y + g.top + g.bottom) // 8)
    assert old.crop(box).tobytes() == new.crop(box).tobytes()
    # ê: thân e + dấu phía trên, khung cao hơn e, nằm trong atlas và không chồng glyph mới khác
    e, ee = s.glyphs[ord("e")], s.glyphs[ord("ê")]
    assert ee.top > e.top and ee.adv == e.adv
    boxes = [s.glyphs[ord(c)].box() for c in added if c != "Đ"]
    for b in boxes:
        assert 0 <= b[0] and b[2] <= W and 0 <= b[1] and b[3] <= H
    x0, y0, x1, y1 = ee.box()
    assert new.getpixel((int((x0 + x1) / 2), int(y1) - 3)) > sf.E           # có thân chữ
    top_rows = new.crop((int(x0), int(y0), int(x1) + 1, int(y0) + 3))
    assert top_rows.getextrema()[1] > sf.E                                 # có dấu
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    assert sf.patch_font(new_smf, new_tex, new_desc) is None             # chạy lại: không thêm gì


def test_symbol_font_is_left_alone():
    smf, tex, desc = _font()
    s = sf.parse_smf(smf)
    del s.glyphs[ord("q")]
    assert sf.patch_font(sf.dump_smf(s), tex, desc) is None


def test_sdf_from_mask_matches_font_encoding():
    from PIL import Image, ImageDraw
    m = Image.new("L", (20 * sf.SS, 20 * sf.SS))
    ImageDraw.Draw(m).rectangle((5 * sf.SS, 5 * sf.SS, 15 * sf.SS - 1, 15 * sf.SS - 1), fill=255)
    f = sf.sdf_from_mask(m)
    assert abs(f.getpixel((10, 10)) - (sf.E + sf.K * 4.5)) <= 2           # giữa ô 10 px: cách biên 4.5-5 px
    assert abs(f.getpixel((5, 10)) - (sf.E + sf.K * 0.5)) <= 2
    assert abs(f.getpixel((0, 10)) - (sf.E - sf.K * 4.5)) <= 2           # ngoài nét: giảm dần về 0


def test_writer_adds_fonts_in_same_wad(tmp_path):
    smf, tex, desc = _font()
    b = _entry(21, "WAD_R_Lang", b"\0" * 8) + _entry(7, "MSGS_TXT", MSGS)
    b += _entry(25, "autopad", bytes((-(len(b) + 0x60)) % w.PAD_ALIGN))
    b += _entry(29, "test_en", tex, 0x80a1) + _entry(1, "test_en", desc, 0x8021) + _entry(7, "SMF_0", smf)
    d = tmp_path / "exec" / "wad" / "pc_le"
    d.mkdir(parents=True)
    path = d / "r_lang_en.wad"
    path.write_bytes(b)
    h = w.SmsWadHandler()
    assert h.write(path, h.extract(path), {"Stay close.": "Ở gần ta."})
    logs = []
    h.finalize(None, logs.append)
    assert logs and "Test" in logs[0]
    nb = path.read_bytes()
    s = sf.parse_smf(w.entry_data(nb, "SMF_0"))
    assert ord("ở") in s.glyphs
    es = {(e.name, e.tag): e for e in w.entries(nb)}
    assert es[("test_en", 29)].off % w.PAD_ALIGN == 0
    dd = nb[es[("test_en", 1)].off + w.HDR:][:es[("test_en", 1)].size]
    assert sf.gnf_size(dd)[1:] == s.size
    # chữ Việt game không tự viết hoa được -> mã thay thế, glyph của mã thay thế trỏ đúng ô chữ Việt
    al = sf.existing_aliases(s, sf.case_pairs(w.CASE_RANGES), sf.alias_candidates(w.CASE_RANGES))
    assert len(al) == 2 * len(sf.case_pairs(w.CASE_RANGES)) and "â" not in al and "ở" in al
    tb = str.maketrans(al)
    v = dict(w.parse_msgs(w.entry_data(nb, "MSGS_TXT"))[1])["100001"]
    assert v.endswith("Ở gần ta.\n".translate(tb)) and "Ở" not in v
    for ch in "Ởở":
        a, g = s.glyphs[ord(al[ch])], s.glyphs[ord(ch)]
        assert (a.x, a.y, a.w, a.adv) == (g.x, g.y, g.w, g.adv)
    assert al[ch].upper() == al[ch.upper()] and all(any(x <= ord(c) <= y for x, y in w.CASE_RANGES) for c in al.values())
    # ghi lần hai: dùng lại đúng bảng cũ, không thêm glyph
    assert "Ở gần ta." in w.read_texts(path).values()                       # đọc ngược mã thay thế về chữ Việt
    h2 = w.SmsWadHandler()
    assert h2.write(path, h2.extract(path), {"Rough Leather Tunic": "Áo da thô ở rừng"})
    assert "Áo da thô ở rừng" in w.read_texts(path).values()
    s2 = sf.parse_smf(w.entry_data(path.read_bytes(), "SMF_0"))
    assert sf.existing_aliases(s2, sf.case_pairs(w.CASE_RANGES), sf.alias_candidates(w.CASE_RANGES)) == al
    assert len(s2.glyphs) == len(s.glyphs)


def test_case_pairs_only_unmapped_letters():
    pairs = sf.case_pairs(w.CASE_RANGES)
    lows = "".join(a for a, _ in pairs)
    assert "ư" in lows and "ụ" in lows and "ơ" in lows
    assert not set("aâăđêôóòõúùũýàáãéèíì") & set(lows)              # Latin-1 / mở rộng A: game tự viết hoa
    free = sf.plan_aliases([], set(), w.CASE_RANGES)
    assert len(free) == 2 * len(pairs) and len(set(free.values())) == len(free)
    assert sf.plan_aliases([], {c for _, c in sf.alias_candidates(w.CASE_RANGES)}, w.CASE_RANGES) == {}


REAL = Path("D:/SteamLibrary/steamapps/common/GodOfWar/exec/wad/pc_le/r_lang_en.wad")


def test_real_fonts():
    if not REAL.exists():
        pytest.skip("không có God of War trên máy")
    b = REAL.read_bytes()
    if sf.font_replacements(b, w.entries(b))[0] == {}:
        pytest.skip("file trên máy đã được app ghi font")
    es = w.entries(b)
    for e in es:
        d = b[e.off + w.HDR:e.off + w.HDR + e.size]
        if d.startswith(b"SMF3"):
            assert sf.dump_smf(sf.parse_smf(d)) == d
    rep, log = sf.font_replacements(b, es)
    assert len(log) == 3 and all("116" in x for x in log)                # GodOfWar, Copperplate, Sony; bỏ Icons
    nb = w.rebuild(b, rep)
    assert sf.font_replacements(nb, w.entries(nb))[0] == {}
