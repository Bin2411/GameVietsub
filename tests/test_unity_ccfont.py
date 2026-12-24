"""PHẦN TEST - tính năng: thêm chữ Việt vào font ảnh SDF CCFont (Unity cũ, vd. Ori and the Blind Forest).
Sẽ xóa sau khi người dùng xác nhận tính năng đã hoàn chỉnh. Font mẫu được vẽ từ Noto Sans, không dùng dữ liệu game."""
import struct
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

from vietsub.formats import binfnt, unity_ccfont as cc

NOTO = Path(cc.__file__).parents[1] / "data" / "fonts" / "NotoSans-Regular.ttf"
W, H, EM, SLOPE, PAD = 512, 256, 40, 42.5, 3


def _raw(chars="HxaeiouydAEIOUYDéô", kana=False):
    """MonoBehaviour CCFont + ảnh Alpha8 (hàng đầu là đáy) chứa các chữ gốc."""
    font = ImageFont.truetype(str(NOTO), EM)
    top_down = bytearray(W * H)
    recs = {}
    x = y = 0
    for ch in dict.fromkeys(chars):
        l, t, r, b = font.getbbox(ch, anchor="ls")
        w, h = r - l + 2 * PAD, b - t + 2 * PAD
        if x + w > W:
            x, y = 0, y + 55
        img = Image.new("L", (w, h))
        ImageDraw.Draw(img).text((PAD - l, PAD - t), ch, font=font, fill=255, anchor="ls")
        for yy, row in enumerate(binfnt.sdf(binfnt._mask(img))):
            for xx, d in enumerate(row):
                top_down[(y + yy) * W + x + xx] = max(0, min(255, round(127.5 - d * SLOPE)))
        recs[ord(ch)] = (x / W, (x + w) / W, 1 - (y + h) / H, 1 - y / H, (l - PAD) / EM, (PAD - t) / EM, w / EM,
                         h / EM, font.getlength(ch) / EM)
        x += w
    alpha = b"".join(bytes(top_down[r * W:(r + 1) * W]) for r in range(H - 1, -1, -1))
    empty = (0.0,) * 9

    def block(ids):
        return struct.pack("<i", len(ids)) + b"".join(
            struct.pack("<i9fii", i, *recs.get(i, empty), 0, 0) for i in ids)
    other = sorted([i for i in recs if i > 126] + [0x25A1] + ([ord("あ")] if kana else []))
    raw = b"\1" * cc.HEAD + struct.pack("<i", 5) + b"mauABC"[:5] + b"\0" * 3
    return raw + block(range(33, 127)) + block(other) + struct.pack("<4f", 40, -.6, -.3, .2), alpha


def test_parse_dump_roundtrip():
    raw, _ = _raw()
    f = cc.parse(raw)
    assert f.name == "mauAB" and len(f.ascii) == 94 and cc.dump(f) == raw
    assert cc.needs_vietnamese(f)
    assert not cc.needs_vietnamese(cc.parse(_raw(kana=True)[0]))


def test_add_vietnamese_glyphs():
    raw, alpha = _raw()
    f = cc.parse(raw)
    before = {c[0]: list(c[1]) for c in f.ascii + f.other}
    out, h, made = cc.add_vietnamese(f, alpha, W, H, NOTO.read_bytes())
    assert "ệ" in made and "ữ" in made and "é" not in made
    assert h in (512, 1024, 2048) and len(out) == W * h and out[:W * H] == alpha     # ảnh cũ giữ nguyên
    ids = [c[0] for c in f.other]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    now = {c[0]: c[1] for c in f.ascii + f.other}
    assert abs(now[ord("a")][2] * h - before[ord("a")][2] * H) < 1e-2                # chữ cũ vẫn trỏ đúng chỗ

    def ink(ch):
        u0, u1, v0, v1, _x, yo, _w, gh, _a = now[ord(ch)]
        assert v0 < v1
        x0, x1, y0, y1 = round(u0 * W), round(u1 * W), round(v0 * h), round(v1 * h)
        rows = [y for y in range(y0, y1) if any(out[y * W + x] > 128 for x in range(x0, x1))]
        em = gh / (y1 - y0)
        return yo - (y1 - rows[-1] - 1) * em, yo - (y1 - rows[0]) * em               # mép trên, mép dưới theo em
    assert ink("ệ")[0] > ink("e")[0] + .1 and ink("ệ")[1] < ink("e")[1] - .08         # mũ ở trên, chấm ở dưới
    assert abs(ink("ế")[1] - ink("e")[1]) < .05                                       # vẫn đứng trên chân dòng
    assert now[ord("ơ")][8] >= now[ord("o")][8]


class _Obj:
    def __init__(self, kind, raw=b"", tree=None):
        self.type, self.raw, self.tree = SimpleNamespace(name=kind), raw, tree

    def get_raw_data(self):
        return self.raw

    def set_raw_data(self, raw):
        self.raw = raw

    def peek_name(self):
        return self.tree["m_Name"]

    def read_typetree(self):
        return dict(self.tree)

    def save_typetree(self, tree):
        self.tree = tree


def test_patch_env_keeps_mipmaps():
    """Ảnh font có mipmap (Sakkal Majalla của Ori) cũng phải được thêm chữ và dựng lại đủ các mức."""
    raw, alpha = _raw()
    data, count = cc.with_mips(alpha, W, H)
    assert count == 10 and len(data) > W * H
    o = _Obj("MonoBehaviour", raw)
    t = _Obj("Texture2D", tree={"m_Name": "mauAB" + cc.SUFFIX, "m_TextureFormat": 1, "m_MipMap": True, "m_Width": W,
                                "m_Height": H, "m_CompleteImageSize": len(data), "image data": data})
    assert cc.patch_env(SimpleNamespace(objects=[o, t]), NOTO.read_bytes())
    h, out = t.tree["m_Height"], t.tree["image data"]
    assert out == cc.with_mips(out[:W * h], W, h)[0] and t.tree["m_CompleteImageSize"] == len(out)
    assert ord("ệ") in {c[0] for c in cc.parse(o.raw).other}


def test_marks_follow_thin_strokes():
    """Font nét mảnh (lời kể của Ori): dấu phải mảnh theo, móc ơ không bị hở khỏi chữ."""
    raw, alpha = _raw("HxlaeouydAEOUYDé")
    thin = bytes(max(0, a - 30) for a in alpha)                # bớt khoảng 0,7 px mỗi bên nét

    def area(img, ch):
        f = cc.parse(raw)
        out, h, made = cc.add_vietnamese(f, img, W, H, NOTO.read_bytes())
        u0, u1, v0, v1 = next(c[1] for c in f.ascii + f.other if c[0] == ord(ch))[:4]
        box = [[out[y * W + x] > 128 for x in range(round(u0 * W), round(u1 * W))]
               for y in range(round(v0 * h), round(v1 * h))]
        return box
    dot = lambda box: min(len(c) for c in binfnt._components(box))
    assert 0 < dot(area(thin, "ẹ")) < 0.85 * dot(area(alpha, "ẹ"))
    parts = lambda ch: len(binfnt._components(area(thin, ch)))
    for ch in "ơđĐ":                                            # không thêm mảnh rời nào so với chữ gốc
        assert parts(ch) <= parts(binfnt.base_of(ch)), ch
