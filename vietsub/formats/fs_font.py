"""Font của game FromSoftware (Dark Souls / Remastered): font/<ngôn ngữ>/<tên>.ccm.dcx + <tên>.tpf.dcx.

CCM bản DS1 (0x10001): đầu 0x20 byte [phiên bản, cỡ file, chiều cao dòng i16, rộng/cao ảnh i16, ?, số nhóm mã i16,
số ký tự i16, vị trí nhóm mã i32, vị trí ký tự i32, ?, ?, số trang ảnh u8, 0]; nhóm mã 12 byte (mã đầu, mã cuối,
chỉ số ký tự đầu); ký tự 24 byte (u1, v1, u2, v2 số thực theo kích thước ảnh, khoảng trước, độ rộng, bước tiến,
trang ảnh). Ô ký tự cao đúng một dòng, game vẽ ô tại đỉnh dòng.

TPF: "TPF\\0", cỡ dữ liệu, số ảnh, nền tảng/cờ; mỗi ảnh 20 byte (vị trí, cỡ, định dạng, cubemap, mip, cờ, vị trí tên,
cờ 2) -> file DDS (DXT5 kèm mipmap). Chữ trắng trên nền trong suốt.

Thêm chữ tiếng Việt: chuyển CCM về mô hình font chung của vifont (ghép chữ có dấu từ chữ gốc của chính font),
đặt chữ mới vào chỗ trống của trang ảnh còn rộng nhất, chỉ nén lại dải ảnh có chữ mới ở mức gốc (chữ cũ giữ nguyên
từng byte), dựng lại mipmap; thêm mã mới vào bảng nhóm mã.
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .fromsoft import dcx_read, dcx_write

CCM_DS1 = 0x10001


# ------------------------------------------------------------------ CCM
@dataclass
class CcmGlyph:
    u1: float
    v1: float
    u2: float
    v2: float
    pre: int
    width: int
    advance: int
    tex: int


@dataclass
class Ccm:
    head: bytes                              # 0x20 byte đầu (giữ các trường chưa rõ)
    line: int
    tex_w: int
    tex_h: int
    codes: dict = field(default_factory=dict)        # mã ký tự -> chỉ số trong glyphs
    glyphs: list = field(default_factory=list)


def ccm_read(b: bytes) -> Ccm:
    ver, size, line, tw, th = struct.unpack_from("<iihhh", b, 0)
    if ver != CCM_DS1:
        raise ValueError(f"CCM phiên bản {ver:#x} chưa hỗ trợ")
    ngroups, nglyphs = struct.unpack_from("<hh", b, 0x10)
    goff, coff = struct.unpack_from("<ii", b, 0x14)
    c = Ccm(bytes(b[:0x20]), line, tw, th)
    for i in range(nglyphs):
        c.glyphs.append(CcmGlyph(*struct.unpack_from("<4f4h", b, coff + 24 * i)))
    for i in range(ngroups):
        first, last, idx = struct.unpack_from("<iii", b, goff + 12 * i)
        for k, code in enumerate(range(first, last + 1)):
            c.codes[code] = idx + k
    return c


def ccm_write(c: Ccm) -> bytes:
    """Ký tự xếp lại theo thứ tự mã (như mọi font gốc: game tìm ký tự dựa vào thứ tự này, chữ nối vào cuối bảng thì
    game bỏ qua), nhóm mã dựng lại từ bảng mã (mã liền nhau gộp một nhóm)."""
    order = sorted(c.codes)
    if [c.codes[k] for k in order] != list(range(len(c.glyphs))):
        c.glyphs = [c.glyphs[c.codes[k]] for k in order]
        c.codes = {k: i for i, k in enumerate(order)}
    groups: list[list[int]] = []
    for code in sorted(c.codes):
        idx = c.codes[code]
        if groups and code == groups[-1][1] + 1 and idx == groups[-1][2] + (code - groups[-1][0]):
            groups[-1][1] = code
        else:
            groups.append([code, code, idx])
    coff = 0x20 + 12 * len(groups)
    out = bytearray(c.head)
    out += b"".join(struct.pack("<iii", *g) for g in groups)
    out += b"".join(struct.pack("<4f4h", g.u1, g.v1, g.u2, g.v2, g.pre, g.width, g.advance, g.tex) for g in c.glyphs)
    struct.pack_into("<i", out, 4, len(out))
    struct.pack_into("<hh", out, 0x10, len(groups), len(c.glyphs))
    struct.pack_into("<ii", out, 0x14, 0x20, coff)
    return bytes(out)


# ------------------------------------------------------------------ TPF
@dataclass
class TpfTexture:
    entry: bytes                             # 20 byte mục gốc
    name: str
    data: bytes                              # file DDS


def tpf_read(b: bytes) -> tuple[bytes, list[TpfTexture]]:
    if b[:4] != b"TPF\0":
        raise ValueError("không phải TPF")
    n = struct.unpack_from("<i", b, 8)[0]
    if b[12] != 0:
        raise ValueError("TPF không phải bản PC")
    texs = []
    for i in range(n):
        e = b[0x10 + 20 * i:0x10 + 20 * (i + 1)]
        off, size = struct.unpack_from("<Ii", e, 0)
        noff = struct.unpack_from("<I", e, 12)[0]
        name = b[noff:b.index(b"\0", noff)].decode("shift_jis", "replace")
        texs.append(TpfTexture(bytes(e), name, bytes(b[off:off + size])))
    first = min(struct.unpack_from("<I", t.entry, 0)[0] for t in texs)
    return bytes(b[:first]), texs


def tpf_write(head: bytes, texs: list[TpfTexture]) -> bytes:
    """Dựng lại: đầu 16 byte, mục 20 byte, bảng tên, 16 byte 0 mỗi ảnh, dữ liệu ảnh nối liền (như file gốc)."""
    n = len(texs)
    names = b""
    entries = bytearray()
    name_base = 0x10 + 20 * n
    for t in texs:
        e = bytearray(t.entry)
        struct.pack_into("<I", e, 12, name_base + len(names))
        names += t.name.encode("shift_jis") + b"\0"
        entries += e
    data_base = name_base + len(names) + 16 * n
    out = bytearray(head[:16]) + entries + names + bytes(16 * n)
    assert len(out) == data_base
    for i, t in enumerate(texs):
        struct.pack_into("<Ii", out, 0x10 + 20 * i, len(out), len(t.data))
        out += t.data
    struct.pack_into("<ii", out, 4, len(out) - data_base, n)
    return bytes(out)


# ------------------------------------------------------------------ DDS (DXT5 + mipmap)
def _dds_info(dds: bytes) -> tuple[int, int, int, bytes]:
    if dds[:4] != b"DDS " or dds[84:88] != b"DXT5":
        raise ValueError("ảnh font không phải DDS DXT5")
    h, w = struct.unpack_from("<II", dds, 12)
    mips = max(1, struct.unpack_from("<I", dds, 28)[0])
    return w, h, mips, dds[:128]


def dds_image(dds: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(dds)).convert("RGBA")


def _dxt5(img) -> bytes:
    """Nén DXT5 (Pillow), trả dữ liệu khối không kèm đầu DDS."""
    from PIL import Image
    w, h = img.size
    if w % 4 or h % 4:                       # mức mip nhỏ hơn 4 điểm ảnh: một khối 4x4
        pad = Image.new("RGBA", (max(4, w), max(4, h)), (0, 0, 0, 0))
        pad.paste(img, (0, 0))
        img = pad
    buf = io.BytesIO()
    img.save(buf, "DDS", pixel_format="DXT5")
    return buf.getvalue()[128:]


def dds_new(like: bytes, img) -> bytes:
    """DDS cùng đầu (kích thước, số mip, DXT5) với ảnh mẫu, nén toàn bộ từ ảnh img."""
    from PIL import Image
    w, h, mips, head = _dds_info(like)
    out = bytearray(head) + _dxt5(img)
    cur = img
    for _ in range(1, mips):
        cur = cur.resize((max(1, cur.width // 2), max(1, cur.height // 2)), Image.LANCZOS)
        out += _dxt5(cur)
    return bytes(out)


def _next_name(texs: list[TpfTexture]) -> str:
    import re
    m = re.match(r"(.*?)(\d+)$", texs[-1].name)
    if not m:
        return texs[-1].name + "_vi"
    taken = {t.name for t in texs}
    k = int(m.group(2)) + 1
    while f"{m.group(1)}{k:0{len(m.group(2))}d}" in taken:
        k += 1
    return f"{m.group(1)}{k:0{len(m.group(2))}d}"


def dds_patch(dds: bytes, img, y0: int, y1: int) -> bytes:
    """DDS mới: mức gốc chỉ nén lại các hàng khối chứa [y0, y1); các mức mip dựng lại từ ảnh mới."""
    from PIL import Image
    w, h, mips, head = _dds_info(dds)
    y0, y1 = y0 // 4 * 4, min(h, (y1 + 3) // 4 * 4)
    row = (w // 4) * 16
    level0 = bytearray(dds[128:128 + row * (h // 4)])
    level0[y0 // 4 * row:y1 // 4 * row] = _dxt5(img.crop((0, y0, w, y1)))
    out = bytearray(head) + level0
    cur = img
    for _ in range(1, mips):
        cur = cur.resize((max(1, cur.width // 2), max(1, cur.height // 2)), Image.LANCZOS)
        out += _dxt5(cur)
    return bytes(out)


# ------------------------------------------------------------------ thêm chữ tiếng Việt
def _as_font(c: Ccm, images: dict, latin_only: bool = False):
    """Font chung của vifont: mỗi trang ảnh một Page, ô ký tự = cả dòng.
    latin_only: bỏ các mã ký hiệu/Kirin/Hy Lạp (có thể đã bị bản dịch khác vẽ đè thành chữ Việt: lấy dấu từ đó sẽ sai)."""
    from .spritefont import Font, Page, Texture
    pages = {}
    for code, i in sorted(c.codes.items()):
        if latin_only and _is_symbol(code):
            continue
        g = c.glyphs[i]
        if g.tex not in images:
            continue
        pg = pages.get(g.tex)
        if pg is None:
            img = images[g.tex]
            pg = pages[g.tex] = Page(Texture(img.width, img.height, img.tobytes()))
        x, y = round(g.u1 * c.tex_w), round(g.v1 * c.tex_h)
        w, h = round((g.u2 - g.u1) * c.tex_w), round((g.v2 - g.v1) * c.tex_h)
        pg.glyphs.append((x, y, w, h))
        pg.cropping.append((0, 0, w, h))
        pg.chars.append(chr(code))
        pg.kerning.append((float(g.pre), float(w), float(g.advance - g.pre - w)))
    return Font("spritefont", [], list(pages.values()), c.line, 0.0, "?")


def _fit_top(img, y: int, cap_top: int):
    """CCM không có độ dời dọc: ô ký tự bắt đầu ở đỉnh dòng. Phần dấu nhô lên trên đỉnh dòng (chữ hoa có dấu chồng
    như Ẩ, Ổ) thì ép thấp phần trên đỉnh chữ hoa cho vừa khoảng trống phía trên, thay vì bị cắt mất."""
    from PIL import Image
    if y >= 0:
        return img, y
    split = cap_top - y                              # hàng của đỉnh chữ hoa trong ảnh
    room = max(1, cap_top - 1)
    if split <= 0 or split >= img.height:
        return img.crop((0, -y, img.width, img.height)), 0
    upper = img.crop((0, 0, img.width, split)).resize((img.width, room), Image.LANCZOS)
    out = Image.new("RGBA", (img.width, room + img.height - split), (0, 0, 0, 0))
    out.alpha_composite(upper, (0, 0))
    out.alpha_composite(img.crop((0, split, img.width, img.height)), (0, room))
    return out, cap_top - room


def _used_rows(c: Ccm) -> dict[int, int]:
    used: dict[int, int] = {}
    for g in c.glyphs:
        used[g.tex] = max(used.get(g.tex, 0), round(g.v2 * c.tex_h))
    return used


def _is_symbol(code: int) -> bool:
    """Ký tự ngoài vùng chữ Latin/dấu câu thường (ký hiệu, Hy Lạp, Kirin, CJK...): dùng làm chỗ chứa chữ Việt."""
    import unicodedata
    if code < 0x250 or 0x2010 <= code <= 0x2027 or 0xD800 <= code <= 0xF8FF or code >= 0xFFF0:
        return False
    ch = chr(code)
    return not ch.isspace() and unicodedata.category(ch)[0] in "LSN"


def plan_remap(ccm_list: list[bytes], used: set[str], chars=None) -> dict[str, str]:
    """Game Dark Souls chỉ vẽ những mã đã có sẵn trong font gốc (thêm mã mới vào CCM thì game bỏ qua chữ đó).
    Chữ Việt font thiếu được gán vào một mã ký hiệu có sẵn trong mọi font mà chữ của game không dùng; khi ghi, chữ
    Việt đổi sang mã đó và ảnh chữ của mã đó được vẽ lại thành chữ Việt. -> {chữ Việt: mã thay}."""
    from .vifont import VIETNAMESE
    cs = [ccm_read(b) for b in ccm_list]
    have = set.intersection(*(set(c.codes) for c in cs)) if cs else set()
    need = [ch for ch in (chars or VIETNAMESE) if ord(ch) not in have]
    used_codes = {ord(x) for x in used}
    # Game không đọc vị trí ảnh chữ từ CCM (chỉ đọc khoảng cách chữ): chữ Việt phải vẽ đè đúng ô ảnh của mã thay, nên
    # chọn mã có ô cao đúng một dòng và đủ rộng; chữ rộng nhất nhận ô rộng nhất.
    def rect_w(c, k):
        g = c.glyphs[c.codes[k]]
        return round((g.u2 - g.u1) * c.tex_w)

    def full_line(c, k):
        g = c.glyphs[c.codes[k]]
        return round((g.v2 - g.v1) * c.tex_h) == c.line

    donors = [k for k in sorted(have) if _is_symbol(k) and k not in used_codes and all(full_line(c, k) for c in cs)]
    if len(donors) < len(need):
        raise ValueError(f"font không đủ ký hiệu trống để chứa chữ Việt ({len(donors)}/{len(need)})")
    donors.sort(key=lambda k: -min(rect_w(c, k) for c in cs))

    def need_w(ch):
        import unicodedata
        base = {"đ": "d", "Đ": "D"}.get(ch, unicodedata.normalize("NFD", ch)[0])
        w = max((c.glyphs[c.codes[ord(base)]].width for c in cs if ord(base) in c.codes), default=0)
        return w * (1.4 if ch in "ơưƠƯớờởỡợứừửữựỚỜỞỠỢỨỪỬỮỰ" else 1.0)

    order = sorted(need, key=lambda ch: -need_w(ch))
    pick = dict(zip(order, donors))
    return {ch: chr(pick[ch]) for ch in need}


def add_vietnamese_ccm(ccm_b: bytes, tpf_b: bytes, chars=None,
                       remap: dict[str, str] | None = None) -> tuple[bytes, bytes, int, list[str]]:
    """-> (CCM mới, TPF mới, số chữ thêm, chữ không dựng được). Không thiếu chữ nào thì trả lại dữ liệu cũ.
    remap: chữ Việt font thiếu -> mã có sẵn để vẽ đè (không thêm mã mới); không có thì thêm mã mới vào bảng."""
    from PIL import Image
    from .vifont import VIETNAMESE, build_missing
    c = ccm_read(ccm_b)
    head, texs = tpf_read(tpf_b)
    images = {i: dds_image(t.data) for i, t in enumerate(texs)}
    font = _as_font(c, images, latin_only=remap is not None)
    made, failed, _bad = build_missing(font, chars or VIETNAMESE)
    if remap is not None:
        made = {ch: g for ch, g in made.items() if ord(ch) in c.codes or ch in remap}
        from .vifont import Glyph
        for ch in remap:                             # font này có sẵn chữ (vd. À) nhưng chữ của game dùng mã thay:
            if ch not in made and ord(ch) in c.codes:    # chép chữ có sẵn sang ô của mã thay
                og = c.glyphs[c.codes[ord(ch)]]
                x, y = round(og.u1 * c.tex_w), round(og.v1 * c.tex_h)
                w, h = round((og.u2 - og.u1) * c.tex_w), round((og.v2 - og.v1) * c.tex_h)
                made[ch] = Glyph(images[og.tex].crop((x, y, x + w, y + h)), 0, 0, (og.pre, w, og.advance - og.pre - w))
    else:
        made = {ch: g for ch, g in made.items() if ord(ch) not in c.codes}
    if not made:
        return ccm_b, tpf_b, 0, failed
    line = c.line
    pad = 2
    from .vifont import Composer
    cap_top = Composer(font).cap_top()
    used = _used_rows(c)
    tex = min(range(len(texs)), key=lambda i: used.get(i, 0))
    x, y = pad, used.get(tex, 0) + pad + 2
    touched: dict[int, list[int]] = {}               # trang -> [hàng đầu, hàng cuối] đã vẽ thêm
    fresh: set[int] = set()                          # trang mới thêm
    placed = []
    if remap is not None:                            # vẽ đè đúng ô ảnh có sẵn của mã (game không đọc vị trí ảnh mới)
        for ch, g in made.items():
            code = ord(remap[ch]) if ch in remap else ord(ch)     # chữ của game đã đổi sang mã thay: vẽ vào đó
            old = c.glyphs[c.codes[code]]
            bx, by = round(old.u1 * c.tex_w), round(old.v1 * c.tex_h)
            bw, bh = round((old.u2 - old.u1) * c.tex_w), round((old.v2 - old.v1) * c.tex_h)
            cell_x = min(0, g.x)
            w = max(g.img.width + g.x, 1) - cell_x
            cell = Image.new("RGBA", (w, line), (0, 0, 0, 0))
            gi, gy = _fit_top(g.img, g.y, cap_top)
            cell.alpha_composite(gi.crop((0, 0, gi.width, min(gi.height, line - gy))), (g.x - cell_x, gy))
            if w > bw:                               # ô hẹp hơn chữ: ép ngang cho vừa
                cell = cell.resize((bw, line), Image.LANCZOS)
            cell = cell.crop((0, 0, cell.width, bh))
            img = images[old.tex]
            img.paste((255, 255, 255, 0), (bx, by, bx + bw, by + bh))
            img.alpha_composite(cell, (bx, by))
            r = touched.setdefault(old.tex, [by, by + bh])
            r[0], r[1] = min(r[0], by), max(r[1], by + bh)
            a, b, cc = g.kern
            scale = min(1.0, bw / w)
            old.pre, old.width = round((round(a) + cell_x) * scale), min(w, bw)
            old.advance = round(old.pre + old.width + cc) if scale < 1 else round(a + b + cc)
            placed.append(ch)
        made = {}
    for ch, g in made.items():
        cell_x = min(0, g.x)                         # ô = cả dòng; phần ảnh lấn ra trái thì nới ô
        w = max(g.img.width + g.x, 1) - cell_x
        if x + w + pad > c.tex_w:
            x, y = pad, y + line + pad
        if y + line + pad > c.tex_h:                 # hết chỗ: thêm một trang ảnh trống cùng kiểu
            tex = len(texs)
            texs.append(TpfTexture(texs[0].entry, _next_name(texs), texs[0].data))
            images[tex] = Image.new("RGBA", (c.tex_w, c.tex_h), (0, 0, 0, 0))
            fresh.add(tex)
            x, y = pad, pad
        cell = Image.new("RGBA", (w, line), (0, 0, 0, 0))
        gi, gy = _fit_top(g.img, g.y, cap_top)
        cell.alpha_composite(gi.crop((0, 0, gi.width, min(gi.height, line - gy))), (g.x - cell_x, gy))
        images[tex].alpha_composite(cell, (x, y))
        r = touched.setdefault(tex, [y, y])
        r[0], r[1] = min(r[0], y), max(r[1], y + line)
        a, b, cc = g.kern
        placed.append((ch, tex, x, y, w, round(a) + cell_x, round(a + b + cc)))
        x += w + pad
    for ch, t, px, py, w, pre, adv in (p for p in placed if isinstance(p, tuple)):
        g = CcmGlyph(px / c.tex_w, py / c.tex_h, (px + w) / c.tex_w, (py + line) / c.tex_h, pre, w, adv, t)
        code = ord(ch) if ord(ch) in c.codes or remap is None else ord(remap[ch])
        if code in c.codes:                          # vẽ đè mã có sẵn (chữ lệch dấu, hoặc mã thay)
            c.glyphs[c.codes[code]] = g
        else:
            c.codes[code] = len(c.glyphs)
            c.glyphs.append(g)
    for t, (y0, y1) in touched.items():
        texs[t].data = dds_new(texs[t].data, images[t]) if t in fresh else dds_patch(texs[t].data, images[t], y0, y1)
    if fresh:
        head = bytearray(head)
        c.head = c.head[:0x1E] + bytes([len(texs)]) + c.head[0x1F:]     # số trang ảnh trong CCM
    return ccm_write(c), tpf_write(bytes(head), texs), len(placed), failed


def font_pairs(root: Path) -> list[tuple[Path, Path]]:
    """Cặp (ccm, tpf) của mọi thư mục font/<ngôn ngữ>/*.ccm.dcx (+ .tpf.dcx cùng tên), font/english trước.
    Phải vẽ vào font của mọi ngôn ngữ: Dark Souls Remastered chạy chữ tiếng Anh vẫn vẽ bằng font/japanese (thử trong
    game: chữ vẽ vào font/english không hiện, mã thay hiện đúng hình gốc của font/japanese)."""
    base = Path(root) / "font"
    dirs = sorted((d for d in base.iterdir() if d.is_dir()),
                  key=lambda d: (d.name.lower() != "english", d.name.lower())) if base.is_dir() else []
    out = []
    for d in dirs:
        for ccm in sorted(d.glob("*.ccm.dcx")):
            tpf = ccm.with_name(ccm.name.replace(".ccm.dcx", ".tpf.dcx"))
            if tpf.exists():
                out.append((ccm, tpf))
    return out


def _font_key(root: Path, ccm: Path) -> str:
    return ccm.relative_to(Path(root) / "font").as_posix()


MAP_FILE = "gamevietsub-vi-map.json"


def load_remap(root: Path, used_texts) -> dict[str, str]:
    """Bảng chữ Việt -> mã thay cho font của game: đọc lại bảng đã dùng (font đã vẽ), chưa có thì lập mới.
    used_texts: mọi chữ hiện có trong file chữ của game, mọi ngôn ngữ (font của mọi ngôn ngữ đều bị vẽ đè, nên mã thay
    không được có trong chữ của ngôn ngữ nào; kể cả bản dịch khác)."""
    import json
    f = Path(root) / "font" / "english" / MAP_FILE
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))["map"]
    pairs = font_pairs(root)
    if not pairs:
        return {}
    used = set()
    for t in used_texts:
        used.update(t)
    return plan_remap([dcx_read(c.read_bytes())[1] for c, _ in pairs], used)


def patch_fonts(root: Path, backup, log=lambda m: None, remap: dict[str, str] | None = None) -> int:
    """remap: vẽ chữ Việt vào các mã thay (lưu bảng cạnh font để lần ghi sau dùng lại, khôi phục thì xóa theo)."""
    import json
    mf = Path(root) / "font" / "english" / MAP_FILE
    done = {}
    if remap is not None and mf.exists():
        done = json.loads(mf.read_text(encoding="utf-8")).get("fonts", {})
    n = 0
    for ccm_p, tpf_p in font_pairs(root):
        try:
            key = _font_key(root, ccm_p)
            if done.get(key) == _sha(ccm_p):                  # font đã vẽ theo bảng này
                continue
            ch, cdata = dcx_read(ccm_p.read_bytes())
            th, tdata = dcx_read(tpf_p.read_bytes())
            new_c, new_t, added, failed = add_vietnamese_ccm(cdata, tdata, remap=remap)
            if not added:
                continue
            for p in (ccm_p, tpf_p):
                backup.backup(p)
            ccm_p.write_bytes(dcx_write(ch, new_c))
            tpf_p.write_bytes(dcx_write(th, new_t))
            for p in (ccm_p, tpf_p):
                backup.record_written(p)
            done[key] = _sha(ccm_p)
            n += 1
            log(f"Font {key.split('.')[0]}: thêm {added} chữ tiếng Việt"
                + (f", chưa dựng được: {''.join(failed)}" if failed else ""))
        except Exception as e:                  # font lạ: bỏ qua, chữ vẫn hiện nhưng có thể thiếu dấu
            log(f"Không thêm được chữ có dấu vào font {ccm_p.name}: {e}")
    if remap is not None and done:
        backup.backup(mf)
        mf.write_text(json.dumps({"map": remap, "fonts": done}, ensure_ascii=False, indent=1), encoding="utf-8")
        backup.record_written(mf)
    return n


def _sha(p: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()
