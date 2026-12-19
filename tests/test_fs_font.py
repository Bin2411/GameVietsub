"""Font Dark Souls (CCM bản DS1 + TPF/DDS DXT5): đọc/ghi, thêm chữ tiếng Việt, thêm trang ảnh khi hết chỗ."""
import io
import struct

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw  # noqa: E402

from vietsub.formats import fs_font as ff  # noqa: E402
from vietsub.formats.fromsoft import dcx_read  # noqa: E402

LINE = 16
BASE_CHARS = "aeiouydxHAEIOUYDl.?'’-"


def _draw(ch: str) -> Image.Image:
    """Chữ giả 10x16 trong ô dòng: chữ thường hàng 7..13, chữ hoa 3..13, dấu ở trên."""
    im = Image.new("RGBA", (10, LINE), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = (255, 255, 255, 255)
    if ch == ".":
        d.rectangle((3, 12, 4, 13), fill=w)
    elif ch in "'’":
        d.rectangle((3, 3, 4, 5), fill=w)
    elif ch == "-":
        d.rectangle((1, 9, 7, 9), fill=w)
    elif ch == "?":
        d.rectangle((2, 3, 6, 4), fill=w)
        d.rectangle((3, 12, 4, 13), fill=w)
    elif ch in "lI":
        d.rectangle((4, 3, 5, 13), fill=w)
    else:
        d.rectangle((1, 3 if ch.isupper() or ch in "d" else 7, 7, 13), outline=w)
    return im


def _dds(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "DDS", pixel_format="DXT5")
    return buf.getvalue()


def make_font(tex_size: int = 64):
    """CCM DS1 + TPF một trang: các chữ cơ sở xếp từ góc trên trái."""
    tex = Image.new("RGBA", (tex_size, tex_size), (0, 0, 0, 0))
    glyphs, codes = [], {}
    x = y = 0
    for i, ch in enumerate(BASE_CHARS):
        if x + 10 > tex_size:
            x, y = 0, y + LINE
        tex.alpha_composite(_draw(ch), (x, y))
        glyphs.append(struct.pack("<4f4h", x / tex_size, y / tex_size, (x + 10) / tex_size, (y + LINE) / tex_size,
                                  0, 10, 11, 0))
        codes[ord(ch)] = i
        x += 10
    c = ff.Ccm(b"", LINE, tex_size, tex_size)
    c.head = struct.pack("<iihhhhhhiiBBBB", ff.CCM_DS1, 0, LINE, tex_size, tex_size, 0x20, 0, 0, 0x20, 0,
                         1, 0, 1, 0)
    c.codes = codes
    c.glyphs = [ff.CcmGlyph(*struct.unpack("<4f4h", g)) for g in glyphs]
    ccm = ff.ccm_write(c)
    name = b"Font_0000\0"
    head = b"TPF\0" + struct.pack("<ii", 0, 1) + bytes([0, 3, 2, 0])
    entry = struct.pack("<IiBBBBIi", 0, 0, 5, 0, 0, 0, 0, 0)
    tpf = ff.tpf_write(head + entry + name + bytes(16), [ff.TpfTexture(entry, "Font_0000", _dds(tex))])
    return ccm, tpf


def test_ccm_tpf_roundtrip():
    ccm, tpf = make_font()
    c = ff.ccm_read(ccm)
    assert ff.ccm_write(c) == ccm and len(c.glyphs) == len(BASE_CHARS)
    head, texs = ff.tpf_read(tpf)
    assert ff.tpf_write(head, texs) == tpf and texs[0].name == "Font_0000"


def test_add_vietnamese_new_page_when_full():
    ccm, tpf = make_font(64)                      # trang 64x64 gần kín: chữ mới phải sang trang ảnh mới
    new_c, new_t, added, failed = ff.add_vietnamese_ccm(ccm, tpf)
    assert added > 100 and not failed
    c = ff.ccm_read(new_c)
    head, texs = ff.tpf_read(new_t)
    assert len(texs) > 1 and texs[1].name == "Font_0001" and new_c[0x1E] == len(texs)
    assert ff.tpf_write(head, texs) == new_t
    for ch in "ệƯĐđỗ":
        g = c.glyphs[c.codes[ord(ch)]]
        assert round((g.v2 - g.v1) * c.tex_h) == LINE                   # ô ký tự cao đúng một dòng
        cell = ff.dds_image(texs[g.tex].data).crop((round(g.u1 * 64), round(g.v1 * 64),
                                                     round(g.u2 * 64), round(g.v2 * 64)))
        assert cell.getchannel("A").getbbox()                            # có nét chữ
    assert [c.codes[k] for k in sorted(c.codes)] == list(range(len(c.glyphs)))   # ký tự theo thứ tự mã
    old = c.glyphs[c.codes[ord("H")]]
    assert ff.ccm_read(ccm).glyphs[ff.ccm_read(ccm).codes[ord("H")]] == old  # chữ cũ không đổi
    again = ff.add_vietnamese_ccm(new_c, new_t)
    assert again[2] == 0                                                  # đủ chữ rồi: không thêm nữa


def test_patch_fonts_in_game_folder(tmp_path):
    from vietsub.formats.fromsoft import dcx_write

    d = tmp_path / "font" / "english"
    d.mkdir(parents=True)
    ccm, tpf = make_font(256)
    head = bytearray(0x4C)
    head[:4], head[0x28:0x2C] = b"DCX\0", b"DFLT"
    (d / "Talk.ccm.dcx").write_bytes(dcx_write(bytes(head), ccm))
    (d / "Talk.tpf.dcx").write_bytes(dcx_write(bytes(head), tpf))

    class B:
        names: list = []

        def backup(self, p):
            self.names.append(p.name)

        def record_written(self, p):
            pass

    b = B()
    assert ff.patch_fonts(tmp_path, b) == 1 and b.names == ["Talk.ccm.dcx", "Talk.tpf.dcx"]
    c = ff.ccm_read(dcx_read((d / "Talk.ccm.dcx").read_bytes())[1])
    assert ord("ự") in c.codes
    assert len(ff.tpf_read(dcx_read((d / "Talk.tpf.dcx").read_bytes())[1])[1]) == 1   # còn chỗ: không thêm trang


def _with_symbols(n: int = 200):
    """Font giả có thêm n ký hiệu (Hy Lạp/Kirin...) như font Dark Souls: chỗ chứa chữ Việt."""
    ccm, tpf = make_font(256)
    c = ff.ccm_read(ccm)
    syms = [k for k in range(0x391, 0x391 + 3 * n) if ff._is_symbol(k)][:n]
    for i, k in enumerate(syms):                             # mỗi ký hiệu một ô riêng 12x16 từ hàng 80
        x, y = 12 * (i % 21), 80 + LINE * (i // 21)
        c.codes[k] = len(c.glyphs)
        c.glyphs.append(ff.CcmGlyph(x / 256, y / 256, (x + 12) / 256, (y + LINE) / 256, 0, 12, 13, 0))
    return ff.ccm_write(c), tpf, syms


def test_remap_draws_vietnamese_into_existing_codes():
    ccm, tpf, syms = _with_symbols()
    used = {chr(syms[0])}                                    # ký hiệu chữ của game đang dùng: không được lấy
    m = ff.plan_remap([ccm], used)
    assert m and chr(syms[0]) not in m.values() and "ệ" in m and "a" not in m
    new_c, new_t, added, failed = ff.add_vietnamese_ccm(ccm, tpf, remap=m)
    c, old = ff.ccm_read(new_c), ff.ccm_read(ccm)
    assert added >= len(m) and not failed
    assert set(c.codes) == set(old.codes) and len(c.glyphs) == len(old.glyphs)   # không thêm mã mới
    g, o = c.glyphs[c.codes[ord(m["ệ"])]], old.glyphs[old.codes[ord(m["ệ"])]]
    assert (g.u1, g.v1, g.u2, g.v2, g.tex) == (o.u1, o.v1, o.u2, o.v2, o.tex)     # vẽ đè đúng ô cũ
    box = (round(g.u1 * 256), round(g.v1 * 256), round(g.u2 * 256), round(g.v2 * 256))
    cell = ff.dds_image(ff.tpf_read(new_t)[1][0].data).crop(box)
    assert cell.getchannel("A").getbbox() and g.width <= 12
    assert c.glyphs[c.codes[syms[0]]] == old.glyphs[old.codes[syms[0]]]


def test_handler_writes_remapped_text_and_font(tmp_path):
    from tests.test_fromsoft import make_bnd3, make_fmg1
    from vietsub.formats.fromsoft import FmgBundleHandler, dcx_write

    d = tmp_path / "font" / "english"
    d.mkdir(parents=True)
    ccm, tpf, _ = _with_symbols()
    head = bytearray(0x4C)
    head[:4], head[0x28:0x2C] = b"DCX\0", b"DFLT"
    (d / "F.ccm.dcx").write_bytes(dcx_write(bytes(head), ccm))
    (d / "F.tpf.dcx").write_bytes(dcx_write(bytes(head), tpf))
    msg = tmp_path / "msg" / "ENGLISH"
    msg.mkdir(parents=True)
    p = msg / "item.msgbnd.dcx"
    p.write_bytes(dcx_write(bytes(head), make_bnd3([(10, "N:\\item.fmg", make_fmg1({1: "Estus Flask"}))])))

    class B:
        def backup(self, p):
            pass

        def record_written(self, p):
            pass

    h = FmgBundleHandler(tmp_path)
    units = h.extract(p)
    assert h.write(p, units, {"Estus Flask": "Bình Estus Việt"})
    assert h.finalize(B()) == 1
    m = h._remap()
    from vietsub.formats.fromsoft import bnd_read, dcx_read, fmg_read
    text = fmg_read(bnd_read(dcx_read(p.read_bytes())[1])[0]["data"])[1]
    assert text == "".join(m.get(ch, ch) for ch in "Bình Estus Việt") and m["ệ"] in text and (d / ff.MAP_FILE).exists()
    h2 = FmgBundleHandler(tmp_path)
    assert h2._remap() == m and h2.finalize(B()) == 0          # lần sau dùng lại bảng, font đã vẽ thì bỏ qua


def test_remap_patches_every_language_folder_and_skips_codes_used_anywhere(tmp_path):
    """Dark Souls Remastered vẽ chữ tiếng Anh bằng font/japanese: phải vẽ chữ Việt vào font của mọi thư mục ngôn
    ngữ, mã thay không được có trong chữ của ngôn ngữ nào, chữ font có sẵn (vd. À) cũng chép sang ô mã thay."""
    from tests.test_fromsoft import make_bnd3, make_fmg1
    from vietsub.formats.fromsoft import FmgBundleHandler, dcx_write

    head = bytearray(0x4C)
    head[:4], head[0x28:0x2C] = b"DCX\0", b"DFLT"
    ccm, tpf, syms = _with_symbols()
    for lang in ("english", "japanese"):
        d = tmp_path / "font" / lang
        d.mkdir(parents=True)
        (d / "F.ccm.dcx").write_bytes(dcx_write(bytes(head), ccm))
        (d / "F.tpf.dcx").write_bytes(dcx_write(bytes(head), tpf))
    for lang, text in (("ENGLISH", "Estus Flask"), ("JAPANESE", chr(syms[1]) * 3)):
        m_dir = tmp_path / "msg" / lang
        m_dir.mkdir(parents=True)
        (m_dir / "item.msgbnd.dcx").write_bytes(
            dcx_write(bytes(head), make_bnd3([(10, "N:\\item.fmg", make_fmg1({1: text}))])))

    class B:
        def backup(self, p):
            pass

        def record_written(self, p):
            pass

    assert [p.parent.name for p, _ in ff.font_pairs(tmp_path)] == ["english", "japanese"]
    h = FmgBundleHandler(tmp_path)
    m = h._remap()
    assert chr(syms[1]) not in m.values()                     # mã chữ tiếng Nhật đang dùng: không lấy
    assert h.finalize(B()) == 2
    for lang in ("english", "japanese"):
        c = ff.ccm_read(dcx_read((tmp_path / "font" / lang / "F.ccm.dcx").read_bytes())[1])
        t = ff.tpf_read(dcx_read((tmp_path / "font" / lang / "F.tpf.dcx").read_bytes())[1])[1]
        g = c.glyphs[c.codes[ord(m["ệ"])]]
        box = (round(g.u1 * 256), round(g.v1 * 256), round(g.u2 * 256), round(g.v2 * 256))
        assert ff.dds_image(t[0].data).crop(box).getchannel("A").getbbox()
    import json
    assert set(json.loads((tmp_path / "font" / "english" / ff.MAP_FILE).read_text("utf-8"))["fonts"]) == {
        "english/F.ccm.dcx", "japanese/F.ccm.dcx"}
