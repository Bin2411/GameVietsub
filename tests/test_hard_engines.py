"""Northlight (.rmdp/.bin, string_table, .binfnt), Naughty Dog (PSARC, text2), RE Engine (MSG), font TTF và sao lưu
kiểu "chỉ nối thêm" – dữ liệu tự tạo, không cần game."""
import hashlib
import io
import math
import struct
import zlib
from pathlib import Path

from vietsub.backup import BackupManager
from vietsub.formats import binfnt, naughtydog, northlight, psarc as ps, re_msg, ttf_vi


# ------------------------------------------------------------------ sao lưu "chỉ nối thêm"
def test_backup_tail_truncates_and_restores_head(tmp_path):
    g = tmp_path / "game"
    g.mkdir()
    f = g / "big.pak"
    f.write_bytes(b"HEAD" + b"x" * 100)
    bm = BackupManager("t", g, base=tmp_path / "bk")
    assert bm.backup_tail(f, head=4) == 104
    with open(f, "r+b") as h:
        h.write(b"NEW!")
        h.seek(0, 2)
        h.write(b"appended")
    bm.record_written(f)
    assert bm.restore(log=lambda m: None, keep_translation=False) == (1, 0)
    assert f.read_bytes() == b"HEAD" + b"x" * 100


# ------------------------------------------------------------------ Northlight
def _index(files: list[tuple[str, bytes]], tmp: Path) -> Path:
    """Gói .rmdp + .bin bản 9 tối thiểu: thư mục gốc > data > locale > en."""
    folders = ["", "data", "locale", "en"]
    names = bytearray()
    off = {}
    for n in folders[1:] + [p.rsplit("/", 1)[1] for p, _ in files]:
        off[n] = len(names)
        names += n.encode() + b"\0"
    head = bytearray(b"\0" + struct.pack("<III", 9, len(folders), len(files)) + struct.pack("<Q", 1)
                     + struct.pack("<I", len(names)) + bytes(128))
    recs = b""
    for i, n in enumerate(folders):
        par = i - 1
        no = off[n] if n else -1
        recs += struct.pack("<IqqIqqq", 0, -1, par, 0xCACACACA, no, i + 1 if i < 3 else -1, -1)
    data = bytearray()
    for k, (p, b) in enumerate(files):
        recs += struct.pack("<IqqIqqqIQ", k, -1, 3, 0, off[p.rsplit("/", 1)[1]], len(data), len(b), zlib.crc32(b), 0)
        data += b
    bin_ = tmp / "pack-en.bin"
    bin_.write_bytes(bytes(head) + recs + bytes(names))
    (tmp / "pack-en.rmdp").write_bytes(bytes(data))
    return bin_


def _table(items):
    return northlight.build_strings(struct.pack("<III", len(items), 0, 0), items)


def test_northlight_index_strings_and_append(tmp_path):
    items = [("MENU_START", "Start"), ("SUB_1", "[0.24-2.33]Yep, yep.[2.99-5.15]Now go."), ("KEY_ONLY", "KEY_ONLY")]
    b = _index([("data/locale/en/string_table.bin", _table(items))], tmp_path)
    es = northlight.read_index(b)
    assert es[0].path == "data/locale/en/string_table.bin"
    h = northlight.NorthlightHandler(tmp_path)
    units = h.extract(b)
    assert [u.source for u in units] == ["Start", "[0.24-2.33]Yep, yep.[2.99-5.15]Now go."]
    assert h.write(b, units, {"Start": "Bắt đầu"})
    bm = BackupManager("nl", tmp_path, base=tmp_path / "bk")
    size0 = (tmp_path / "pack-en.rmdp").stat().st_size
    h.finalize(bm, log=lambda m: None)
    e = northlight.read_index(b)[0]
    data = northlight.read_entry(b, e)
    assert e.crc == zlib.crc32(data) and e.off >= size0
    assert northlight.parse_strings(data)[1][0] == ("MENU_START", "Bắt đầu")
    bm.restore(log=lambda m: None, keep_translation=False)
    assert (tmp_path / "pack-en.rmdp").stat().st_size == size0
    assert northlight.parse_strings(northlight.read_entry(b, northlight.read_index(b)[0]))[1][0][1] == "Start"


def test_subtitle_timing_is_protected():
    from vietsub.placeholders import protect
    text, found = protect("[0.24-2.33]Yep.[2.99-5.15]Now {value}")
    assert found == ["[0.24-2.33]", "[2.99-5.15]", "{value}"]


# ------------------------------------------------------------------ .binfnt
def _binfnt() -> bytes:
    """Font SDF tối thiểu: a-z A-Z, mỗi chữ một ô 16×24 px (hình chữ nhật đặc), atlas R16F."""
    chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    W, H = 16 * 26, 24 * 2
    atlas = [math.nan] * (W * H)
    verts, glyphs, cmap = [[0, 0, 0, 0]] * 4, [[0, 4, 0, 6] + [0.0] * 9], [0] * 65536
    for i, ch in enumerate(chars):
        cx, cy = (i % 26) * 16, (i // 26) * 24
        top = 6 if ch.isupper() else 10
        for y in range(24):
            for x in range(16):
                dx = max(4 - x, x - 11, 0)
                dy = max(top - y, y - 19, 0)
                inside = dx == 0 and dy == 0
                d = -min(x - 4, 11 - x, y - top, 19 - y) - 0.5 if inside else math.hypot(dx, dy) - 0.5
                atlas[(cy + y) * W + cx + x] = d if d < 8 else math.nan
        fv = len(verts)
        u0, u1, v0, v1 = cx / W, (cx + 16) / W, cy / H, (cy + 24) / H
        verts += [[0, -0.3, u0, v1], [0.6, -0.3, u1, v1], [0.6, 0.6, u1, v0], [0, 0.6, u0, v0]]
        glyphs.append([fv, 4, 0, 6, 0, 0, 0.0, 0.6, 0.0, 0.6, 0.9, 0, 0.9])
        cmap[ord(ch)] = len(glyphs) - 1
    head = bytearray(128)
    head[:4] = b"DDS "
    struct.pack_into("<IIII", head, 4, 124, 0x1007, H, W)
    struct.pack_into("<II", head, 76, 32, 4)
    struct.pack_into("<I", head, 84, 111)
    out = [struct.pack("<II", 7, len(verts))] + [struct.pack("<4f", *v) for v in verts]
    out.append(struct.pack("<I6H", 6, 0, 1, 2, 0, 2, 3))
    out.append(struct.pack("<I", len(glyphs)) + b"".join(struct.pack("<4H9f", *g) for g in glyphs))
    out.append(struct.pack("<65536H", *cmap) + struct.pack("<I", 0) + struct.pack("<II", 4, 128))
    out.append(bytes(head) + struct.pack(f"<{W * H}e", *atlas))
    return b"".join(out)


def test_binfnt_round_trip_and_vietnamese():
    from vietsub.vi_fonts import font_bytes
    b = _binfnt()
    f = binfnt.read(b)
    assert binfnt.write(f) == b
    added = binfnt.add_vietnamese(f, font_bytes(False), chars="ệâĐ")
    assert set(added) == {"ệ", "â", "Đ"}
    f2 = binfnt.read(binfnt.write(f))
    assert f2.h > 48 and binfnt.has_vietnamese(f2) is False      # chưa đủ ơ ư nên chưa "đủ chữ Việt"
    g = f2.glyphs[f2.cmap[ord("ệ")]]
    vs = f2.verts[g[0]:g[0] + 4]
    e = f2.glyphs[f2.cmap[ord("e")]]
    ve = f2.verts[e[0]:e[0] + 4]
    assert max(v[1] for v in vs) > max(v[1] for v in ve)          # ô chữ cao hơn (dấu mũ)
    assert min(v[1] for v in vs) < min(v[1] for v in ve)          # và thấp hơn (dấu nặng)


# ------------------------------------------------------------------ PSARC + text2
def _psarc(files: dict[str, bytes], path: Path, bs: int = 64) -> None:
    names = list(files)
    manifest = "\n".join(names).encode()
    blobs = [manifest] + [files[n] for n in names]
    md5s = [b"\0" * 16] + [hashlib.md5(n.encode()).digest() for n in names]
    blocks, chunks = [], []
    for b in blobs:
        for k in range(0, max(1, len(b)), bs):
            raw = b[k:k + bs]
            c = zlib.compress(raw)
            use = c if len(c) < len(raw) else raw
            chunks.append(use)
            blocks.append(0 if len(use) == bs else len(use))
    toclen = 32 + 30 * len(blobs) + 2 * len(blocks)
    entries, off, bi = b"", toclen, 0
    ci = 0
    for b, m in zip(blobs, md5s):
        n = max(1, -(-len(b) // bs))
        entries += m + struct.pack(">I", bi) + len(b).to_bytes(5, "big") + off.to_bytes(5, "big")
        off += sum(len(c) for c in chunks[ci:ci + n])
        ci += n
        bi += n
    head = struct.pack(">4sI4sIIIII", b"PSAR", 0x00010004, b"zlib", toclen, 30, len(blobs), bs, 0)
    path.write_bytes(head + entries + b"".join(b.to_bytes(2, "big") for b in blocks) + b"".join(chunks))


def test_text2_round_trip():
    items = [(5, "Hello"), (1, "Bye"), (9, "Hello")]
    b = ps.build_text(items, "UNKNOWN STRING!!!")
    assert ps.first_string(b) == "UNKNOWN STRING!!!"
    assert ps.parse_text(b) == sorted(items)


def test_naughtydog_patch_borrows_blocks_and_restores(tmp_path):
    root = tmp_path / "g"
    main = root / "build" / "pc" / "main"
    main.mkdir(parents=True)
    eng = {t: ps.build_text([(1, "Open the door"), (2, f"{t} line")], "UNKNOWN STRING!!!")
           for t in naughtydog.TYPES}
    th = {t: ps.build_text([(1, "ภาษาไทย " * 40), (2, "ข้อความ " * 40)], "UNKNOWN STRING!!!")
          for t in naughtydog.TYPES}
    files = {f"text2/eng.{t}": eng[t] for t in naughtydog.TYPES}
    files.update({f"text2/th.{t}": th[t] for t in naughtydog.TYPES})
    pak = main / "core.psarc"
    _psarc(files, pak)
    orig = pak.read_bytes()
    a = naughtydog.text_archive(root)
    assert a is not None and naughtydog.victim_language(a) == "th"
    h = naughtydog.NaughtyDogHandler(root)
    units = h.extract(pak)
    assert {u.source for u in units} >= {"Open the door"}
    assert h.write(pak, units, {"Open the door": "Mở cửa " * 20})
    bm = BackupManager("nd", root, base=tmp_path / "bk")
    assert h.finalize(bm, log=lambda m: None) == 3
    a2 = ps.Psarc(pak)
    assert dict(ps.parse_text(a2.read(a2.byname["text2/eng.common"])))[1] == "Mở cửa " * 20
    assert ps.parse_text(a2.read(a2.byname["text2/th.common"])) == ps.parse_text(eng["common"])
    bm.restore(log=lambda m: None, keep_translation=False)
    assert pak.read_bytes() == orig


# ------------------------------------------------------------------ RE Engine MSG
def _msg(english: str) -> bytes:
    nl, ne = 3, 1
    head = struct.pack("<I4sQ4I", 23, b"GMSG", 16, ne, 0, nl, 0)
    pool_strs = ["Name_0", "日本語", english, "Français"]
    entry_off = 72 + 8 * ne
    data_off = entry_off + 40 + 8 * nl
    pool, offs = b"", []
    for s in pool_strs:
        offs.append(data_off + len(pool))
        pool += s.encode("utf-16le") + b"\0\0"
    hdr2 = struct.pack("<5Q", data_off, 0, 0, 0, 0)
    entry = bytes(16) + struct.pack("<II", 0, 0) + struct.pack("<QQ", offs[0], 0) + struct.pack("<3Q", *offs[1:])
    return head + hdr2 + struct.pack("<Q", entry_off) + entry + re_msg.encrypt(pool)


def test_re_msg_decrypt_and_detect_vietnamese():
    assert re_msg.decrypt(re_msg.encrypt(b"abc\x00\x01")) == b"abc\x00\x01"
    es = re_msg.read_msg(_msg("Quay lại trò chơi"))
    assert es == [("Name_0", ["日本語", "Quay lại trò chơi", "Français"])]
    assert re_msg.english_is_vietnamese(es)
    assert not re_msg.english_is_vietnamese(re_msg.read_msg(_msg("Return to game")))


# ------------------------------------------------------------------ TTF
def test_ttf_add_vietnamese_to_latin_only_font():
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from vietsub.vi_fonts import font_bytes
    src = TTFont(io.BytesIO(font_bytes(False)))
    opts = subset.Options()
    sub = subset.Subsetter(opts)
    sub.populate(text="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZàáâãăÀÁÂÃĂÐıx ")
    sub.subset(src)
    buf = io.BytesIO()
    src.save(buf)
    data = buf.getvalue()
    assert "ệ" in ttf_vi.missing(data)
    new, added, failed = ttf_vi.add_vietnamese(data)
    assert not failed and {"ệ", "ơ", "Ư", "đ", "Đ"} <= set(added)
    assert ttf_vi.missing(new) == []


def test_godot_fontdata_rscc_and_vietnamese():
    """FontFile Godot (.fontdata, nén RSCC/zstd): tìm font nhúng, thêm chữ Việt, đóng gói lại đọc được."""
    import struct as st
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from vietsub.formats import godot as gd
    from vietsub.vi_fonts import font_bytes
    src = TTFont(io.BytesIO(font_bytes(False)))
    sub = subset.Subsetter(subset.Options())
    sub.populate(text="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ- ")
    sub.subset(src)
    buf = io.BytesIO(); src.save(buf); font = buf.getvalue()
    raw = (b"\0" * 40 + b"FontFile\0" + st.pack("<II", 2, 31) + st.pack("<I", len(font)) + font
           + b"\0" * ((-len(font)) % 4) + b"tail-props")
    packed = gd.rscc_compress(raw)
    assert gd.rscc_decompress(packed) == raw
    off, ln = gd.fontdata_font(raw)
    assert raw[off:off + ln] == font
    new, added, _ = ttf_vi.add_vietnamese(font)
    raw2 = gd.fontdata_replace(raw, new)
    off2, ln2 = gd.fontdata_font(raw2)
    assert raw2[off2:off2 + ln2] == new and raw2.endswith(b"tail-props") and ttf_vi.missing(new) == []


def test_restore_keeps_original_when_file_changed(tmp_path):
    """File game bị sửa ngoài app sau khi Việt hóa: không ghi đè, và KHÔNG xóa bản gốc (chuyển sang stale/)."""
    from vietsub.backup import BackupManager
    root = tmp_path / "game"
    root.mkdir()
    f = root / "data.bin"
    f.write_bytes(b"original")
    bm = BackupManager("x", root, base=tmp_path / "bk")
    bm.backup(f)
    f.write_bytes(b"translated")
    bm.record_written(f)
    f.write_bytes(b"changed outside")
    ok, skipped = BackupManager("x", root, base=tmp_path / "bk").restore(log=lambda m: None)
    assert (ok, skipped) == (0, 1) and f.read_bytes() == b"changed outside"
    kept = list((tmp_path / "bk").rglob("stale/*/files/data.bin"))
    assert kept and kept[0].read_bytes() == b"original"


def test_godot_shift_local_offsets_after_resize():
    """Resource nhị phân Godot: đổi cỡ dữ liệu font nhúng thì dời offset các tài nguyên con nằm sau."""
    import struct as st
    from vietsub.formats import godot as gd
    raw = (b"RSRC" + b"\0" * 20 + b"local://A\0" + st.pack("<Q", 100) + b"local://B\0" + st.pack("<Q", 500))
    out = gd._shift_local_offsets(raw, 300, 40)
    a = st.unpack_from("<Q", out, out.find(b"local://A\0") + 10)[0]
    b = st.unpack_from("<Q", out, out.find(b"local://B\0") + 10)[0]
    assert (a, b) == (100, 540)


def test_thicken_marks_keeps_composites():
    """Font đã có chữ Việt dựng ghép: làm dày nét dấu (diện tích tăng), chữ gốc giữ nguyên."""
    from fontTools.ttLib import TTFont
    from vietsub.vi_fonts import font_bytes
    data = font_bytes(False)
    new, done = ttf_vi.thicken_marks(data)
    if not done:                                         # font kèm theo không dựng ghép: không có gì để làm
        assert new == data
        return
    a, b = TTFont(io.BytesIO(data)), TTFont(io.BytesIO(new))
    m = done[0]
    area = lambda f: abs((f["glyf"][m].xMax - f["glyf"][m].xMin) * (f["glyf"][m].yMax - f["glyf"][m].yMin))
    assert area(b) > area(a)
    assert a["glyf"]["O"].getCoordinates(a["glyf"])[0] == b["glyf"]["O"].getCoordinates(b["glyf"])[0]


def test_charset_string_not_translated():
    """Chuỗi bảng ký tự của game (Naughty Dog: thứ tự ký tự của font) không được dịch."""
    from vietsub.formats.base import is_translatable
    assert not is_translatable('etoanirsldhucfmpgbyw.T><-AE"kSvI|CRPOL/MDN,:=H2UFBG_W')
    assert is_translatable("Change the language of spoken dialogue.")



def test_restore_removes_empty_backup_dir(tmp_path):
    """Khôi phục xong, không còn gì giữ lại (bản gốc cũ, bản dịch) thì không để lại thư mục chỉ có manifest rỗng."""
    from vietsub.backup import BackupManager
    game = tmp_path / "game"; game.mkdir()
    f = game / "text.txt"; f.write_text("gốc", encoding="utf-8")
    bm = BackupManager("123", game, base=tmp_path / "bk")
    bm.backup(f); f.write_text("dịch", encoding="utf-8"); bm.record_written(f)
    assert bm.restore(log=lambda m: None, keep_translation=False) == (1, 0)
    assert f.read_text(encoding="utf-8") == "gốc" and not bm.dir.exists()
