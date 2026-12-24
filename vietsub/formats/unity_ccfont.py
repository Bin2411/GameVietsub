"""Font ảnh SDF `CCFont` (gói Text Box của Catlike Coding, dùng trong game Unity cũ) và cách thêm chữ tiếng Việt.

Font là một MonoBehaviour: `asciiChars` (94 chữ từ "!"), `otherChars` (xếp theo mã chữ), rồi số đo dòng. Mỗi chữ:
    int id, float uMin uMax vMin vMax xOffset yOffset width height advance, int[] kerningIds, float[] kernings
(v tính từ đáy ảnh; yOffset là mép trên ô chữ so với chân dòng; đơn vị em). Ảnh là Texture2D Alpha8 tên
"<font>_0 distance map" nằm cùng file: 255 ở trong nét, 0 ở ngoài, mép chữ ở mức giữa.

Chữ Việt được ghép bằng bộ ghép SDF dùng chung (`binfnt`): giữ chữ gốc của font, thêm dấu lấy từ Noto Sans. Ảnh được
nới cao gấp đôi cho tới khi đủ chỗ, v của chữ cũ co lại theo.
"""
from __future__ import annotations

import math
import mmap
import struct
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import binfnt

HEAD = 28                                   # m_GameObject, m_Enabled, m_Script (PPtr 64 bit) trước m_Name
ASCII = struct.pack("<ii", 94, 33)          # asciiChars luôn bắt đầu bằng 94 chữ, chữ đầu là "!"
SUFFIX = "_0 distance map"
ALPHA8 = 1


@dataclass
class CCFont:
    head: bytes
    name: str
    ascii: list                             # [(id, [9 float], kerningIds, kernings)]
    other: list
    tail: bytes


def parse(r: bytes) -> CCFont:
    n = struct.unpack_from("<i", r, HEAD)[0]
    name = r[HEAD + 4:HEAD + 4 + n].decode("utf-8")
    start = p = HEAD + 4 + (n + 3 & ~3)
    lists = []
    for _ in range(2):
        count = struct.unpack_from("<i", r, p)[0]
        p += 4
        chars = []
        for _ in range(count):
            cid, *v = struct.unpack_from("<i9f", r, p)
            p += 40
            k = struct.unpack_from("<i", r, p)[0]
            ids = struct.unpack_from(f"<{k}i", r, p + 4)
            p += 4 + 4 * k
            k = struct.unpack_from("<i", r, p)[0]
            kerns = struct.unpack_from(f"<{k}f", r, p + 4)
            p += 4 + 4 * k
            chars.append((cid, v, ids, kerns))
        lists.append(chars)
    return CCFont(r[:start], name, lists[0], lists[1], r[p:])


def dump(f: CCFont) -> bytes:
    out = [f.head]
    for chars in (f.ascii, f.other):
        out.append(struct.pack("<i", len(chars)))
        for cid, v, ids, kerns in chars:
            out.append(struct.pack("<i9f", cid, *v))
            out.append(struct.pack(f"<i{len(ids)}i", len(ids), *ids))
            out.append(struct.pack(f"<i{len(kerns)}f", len(kerns), *kerns))
    return b"".join(out) + f.tail


def needs_vietnamese(f: CCFont) -> bool:
    """Font chữ Latin (có é) còn thiếu chữ Việt; font Nhật (có kana), Ả Rập... thì bỏ qua."""
    ids = {c[0] for c in f.other}
    return ord("é") in ids and ord("あ") not in ids and any(ord(c) not in ids for c in binfnt.VI)


def _slope(alpha: bytes) -> float:
    """Độ dốc ở mép chữ (mức xám mỗi pixel): trung vị chênh lệch giữa hai pixel kề nhau nằm hai bên mức giữa."""
    d = sorted(abs(a - b) for a, b in zip(alpha, alpha[1:]) if (a < 128) != (b < 128) and 0 < a < 255 and 0 < b < 255)
    return float(d[len(d) // 2]) if d else 42.0


def add_vietnamese(f: CCFont, alpha: bytes, w: int, h: int, donor_ttf: bytes) -> tuple[bytes, int, list[str]]:
    """Sửa `f` tại chỗ. `alpha`: ảnh Alpha8, hàng đầu là đáy ảnh. -> (ảnh mới, chiều cao mới, chữ đã thêm)."""
    slope = _slope(alpha)
    dist = [math.nan] + [(127.5 - a) / slope for a in range(1, 256)]
    atlas = [dist[a] for y in range(h - 1, -1, -1) for a in alpha[y * w:(y + 1) * w]]     # hàng đầu là đỉnh ảnh
    verts, glyphs, cmap = [], [[0] * 13], [0] * 65536
    for cid, v, _ids, _kerns in f.ascii + f.other:
        u0, u1, v0, v1, x, y, cw, ch, _adv = v
        cmap[cid] = len(glyphs)
        glyphs.append([len(verts), 4, 0, 6] + [0.0] * 9)
        verts += [[x, y - ch, u0, 1 - v0], [x + cw, y - ch, u1, 1 - v0], [x + cw, y, u1, 1 - v1], [x, y, u0, 1 - v1]]
    font = binfnt.BinFnt(0, verts, [], glyphs, cmap, b"", b"", bytearray(), w, h, atlas)
    made = binfnt.add_vietnamese(font, donor_ttf, spread=127.5 / slope)
    if not made:
        return alpha, h, []
    new_h = h
    while new_h < font.h:
        new_h *= 2
    byte = bytearray(w * new_h)                           # phần thêm nằm ở cuối mảng (v lớn), ảnh cũ giữ nguyên byte
    byte[:w * h] = alpha
    for y in range(h, font.h):
        row = font.atlas[y * w:(y + 1) * w]
        q = h + font.h - 1 - y                            # hàng ảnh từ trên xuống -> hàng mảng từ đáy lên
        byte[q * w:(q + 1) * w] = bytes(0 if math.isnan(d) else max(0, min(255, round(127.5 - d * slope)))
                                         for d in row)
    ratio = h / new_h
    for chars in (f.ascii, f.other):
        for _cid, v, _ids, _kerns in chars:
            v[2] *= ratio
            v[3] *= ratio
    base = {c[0]: c[1] for c in f.ascii + f.other}
    for ch in made:
        g = font.glyphs[font.cmap[ord(ch)]]
        vs = font.verts[g[0]:g[0] + 4]
        x0, x1 = vs[0][0], vs[1][0]
        y0, y1 = vs[0][1], vs[2][1]
        top, bottom = h + font.h - vs[2][3] * font.h, h + font.h - vs[0][3] * font.h
        b = base[ord(binfnt.base_of(ch))]
        hook = 0.4 * max(0.0, x1 - b[4] - b[6]) if unicodedata.normalize("NFD", ch)[1:2] == "\u031b" else 0.0   # móc ơ ư
        f.other.append((ord(ch), [vs[0][2], vs[1][2], bottom / new_h, top / new_h, x0, y1, x1 - x0, y1 - y0,
                                  b[8] + hook], (), ()))
    f.other.sort(key=lambda c: c[0])
    return bytes(byte), new_h, made


def with_mips(alpha: bytes, w: int, h: int) -> tuple[bytes, int]:
    """Ảnh kèm các mức thu nhỏ một nửa cho tới 1×1 (mipmap), và số mức."""
    from PIL import Image
    out, img = [alpha], Image.frombytes("L", (w, h), alpha)
    while w > 1 or h > 1:
        w, h = max(1, w // 2), max(1, h // 2)
        img = img.resize((w, h), Image.BOX)
        out.append(img.tobytes())
    return b"".join(out), len(out)


# ------------------------------------------------------------------ file .assets
def uses_ccfont(data_dir: Path) -> bool:
    dll = Path(data_dir) / "Managed" / "Assembly-CSharp.dll"
    return dll.is_file() and b"CCFont\0" in dll.read_bytes()


def font_files(data_dir: Path) -> list[Path]:
    out = []
    for f in sorted(Path(data_dir).glob("*.assets")):
        if f.stat().st_size < 4096:
            continue
        with open(f, "rb") as h, mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ) as m:
            if m.find(SUFFIX.encode()) >= 0 and m.find(ASCII) >= 0:
                out.append(f)
    return out


def patch_env(env, donor_ttf: bytes) -> list[str]:
    fonts, maps = [], {}
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            r = o.get_raw_data()
            if ASCII in r[:HEAD + 80]:
                try:
                    f = parse(r)
                except (struct.error, UnicodeDecodeError):
                    continue
                if dump(f) == r and needs_vietnamese(f):
                    fonts.append((o, f))
        elif o.type.name == "Texture2D":
            name = o.peek_name() or ""
            if name.endswith(SUFFIX):
                maps[name[:-len(SUFFIX)]] = o
    done = []
    for o, f in fonts:
        t = maps.get(f.name)
        if t is None:
            continue
        tree = t.read_typetree()
        if tree["m_TextureFormat"] != ALPHA8:
            continue
        w, h = tree["m_Width"], tree["m_Height"]
        alpha = bytes(tree["image data"]) or bytes(t.read().get_image_data())
        mips = len(alpha) > w * h
        if len(alpha) != (len(with_mips(alpha[:w * h], w, h)[0]) if mips else w * h):
            continue
        alpha, h, made = add_vietnamese(f, alpha[:w * h], w, h, donor_ttf)
        if not made:
            continue
        if mips:
            alpha, count = with_mips(alpha, w, h)
            if "m_MipCount" in tree:
                tree["m_MipCount"] = count
        tree["m_Height"], tree["m_CompleteImageSize"], tree["image data"] = h, len(alpha), alpha
        if "m_StreamData" in tree:                        # ảnh nằm ở file .resS: đưa vào trong file .assets
            tree["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
        t.save_typetree(tree)
        o.set_raw_data(dump(f))
        done.append(f"{f.name} ({len(made)} chữ)")
    return done


def patch_game(data_dirs: list[Path], backup, log=lambda m: None) -> int:
    """Thêm chữ Việt vào mọi font CCFont chữ Latin; sao lưu file trước khi ghi. -> số file đã sửa."""
    from .unity import UnityPy, _load, _save_env
    if not UnityPy:
        return 0
    n = 0
    for d in data_dirs:
        if not uses_ccfont(d):
            continue
        donor = (Path(__file__).parents[1] / "data" / "fonts" / "NotoSans-Regular.ttf").read_bytes()
        for f in font_files(d):
            try:
                env = _load(f)
                done = patch_env(env, donor)
                if not done:
                    continue
                backup.backup(f)
                _save_env(env, f)
                backup.record_written(f)
                n += 1
                log(f"Đã thêm chữ Việt vào font trong {f.name}: {', '.join(done)}")
            except Exception as e:
                log(f"Không sửa được font trong {f.name}: {e}")
    return n
