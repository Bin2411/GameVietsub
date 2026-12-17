import struct

from vietsub.formats import ue_iostore as io
from vietsub.formats.ue_assets import scan_lang_rows


def _fs(s: str) -> bytes:
    if s.isascii():
        b = s.encode() + b"\0"
        return struct.pack("<i", len(b)) + b
    b = s.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(b) // 2)) + b


def _fs_raw(s: str) -> bytes:
    b = s.encode("utf-8") + b"\0"
    return struct.pack("<i", len(b)) + b


def _build(tmp_path, files: dict[str, bytes]):
    """Container IoStore tối thiểu: bản 8, có cây thư mục, không nén, một khối 64 KB mỗi chunk."""
    bs = 0x10000
    names = list(files)
    ucas = bytearray()
    offlen, blocks = [], []
    for i, n in enumerate(names):
        data = files[n]
        off = i * bs
        offlen.append((off, len(data)))
        blocks.append((len(ucas), len(data), len(data), 0))
        ucas += data
    strings = ["Game", "Content", "UI"] + [n.rsplit("/", 1)[-1] for n in names]
    # thư mục: 0 gốc -> 1 Game -> 2 Content -> 3 UI (chứa mọi file)
    N = 0xFFFFFFFF
    dirs = [(N, 1, N, N), (0, 2, N, N), (1, 3, N, N), (2, N, N, 0)]
    fents = [(3 + i, i + 1 if i + 1 < len(names) else N, i) for i in range(len(names))]
    d = _fs_raw("../../../")
    d += struct.pack("<i", len(dirs)) + b"".join(struct.pack("<4I", *x) for x in dirs)
    d += struct.pack("<i", len(fents)) + b"".join(struct.pack("<3I", *x) for x in fents)
    d += struct.pack("<i", len(strings)) + b"".join(_fs_raw(s) for s in strings)
    count = len(names)
    hdr = bytearray(144)
    hdr[:16] = io.MAGIC
    hdr[16] = 8
    struct.pack_into("<9I", hdr, 20, 144, count, len(blocks), 12, 0, 32, bs, len(d), 1)
    hdr[80] = io.F_INDEXED
    struct.pack_into("<Q", hdr, 88, 1 << 40)
    body = bytes(hdr) + b"\0" * (12 * count)
    body += b"".join(o.to_bytes(5, "big") + l.to_bytes(5, "big") for o, l in offlen)
    body += b"".join(o.to_bytes(5, "little") + c.to_bytes(3, "little") + u.to_bytes(3, "little") + bytes([m])
                     for o, c, u, m in blocks)
    body += d
    (tmp_path / "Game-Windows.utoc").write_bytes(body)
    (tmp_path / "Game-Windows.ucas").write_bytes(bytes(ucas))
    return tmp_path / "Game-Windows.utoc"


LANGS = ["白銀の鍵", "{en}", "白银钥匙", "白銀鑰匙", "백은 열쇠", "Clé d'argent", "Silberschlüssel", "Серебряный ключ"]


def _row(key: str, en: str) -> bytes:
    return _fs(key) + b"\x05" + b"".join(_fs(t.replace("{en}", en)) for t in LANGS)


def test_iostore_read_and_lang_rows(tmp_path):
    pkg = b"\0" * 37 + _row("SYS_KEY_01", "Silver Key") + _row("SYS_KEY_02", "Opens and closes Hell.") + b"\0" * 9
    utoc = _build(tmp_path, {"Game/Content/UI/DA_TextData_Item.uasset": pkg, "Game/Content/UI/Other.uasset": b"xyz"})
    toc = io.read_toc(utoc)
    paths = {e.path: e for e in toc.entries}
    assert set(paths) == {"../../../Game/Content/UI/DA_TextData_Item.uasset", "../../../Game/Content/UI/Other.uasset"}
    e = paths["../../../Game/Content/UI/DA_TextData_Item.uasset"]
    assert io.read_chunk(toc, e.index) == pkg
    assert io.read_chunk(toc, paths["../../../Game/Content/UI/Other.uasset"].index) == b"xyz"
    rows = scan_lang_rows(pkg)
    assert [(k, t) for _, k, t in rows] == [("SYS_KEY_01", "Silver Key"), ("SYS_KEY_02", "Opens and closes Hell.")]
    assert [a.entry.path for a in io.find_io_text_assets(tmp_path)] == [e.path]


def test_lang_rows_use_declared_language_order():
    """Tên riêng tiếng Anh không có dấu cách ("Hellmouth"): phải lấy cột theo danh sách mã ngôn ngữ ở đầu bảng,
    không đoán theo ô "giống câu tiếng Anh" (từng chọn nhầm cột tiếng Ba Lan khi ghi PUKEY)."""
    codes = ["ja", "en", "zh-hans", "zh-hant", "ko", "fr", "de", "pl", "ru"]
    head = b"\x01\x05" + struct.pack("<i", len(codes)) + b"".join(_fs(c) for c in codes)
    names = [("SYS_02BOT_10_00", ["ヘルモット", "Hellmouth", "地狱味美思", "地獄香艾酒", "헬무트", "Enfermout",
                                  "Hellmouth", "Piekielny Wermut", "Хеллмот"]),
             ("SYS_02BOT_20_00", ["ヘルキーラ", "Hellquila", "地狱龙舌兰", "地獄龍舌蘭", "헬킬라", "Tequila infernale",
                                  "Höllquila", "Piekielna tequila", "Хеллкила"])]
    body = b"".join(b"\0\x05" + _fs(k) + struct.pack("<i", len(v)) + b"".join(_fs(t) for t in v) for k, v in names)
    rows = scan_lang_rows(b"\0" * 20 + head + struct.pack("<i", len(names)) + body + b"\0" * 8)
    assert [(k, t) for _, k, t in rows] == [("SYS_02BOT_10_00", "Hellmouth"), ("SYS_02BOT_20_00", "Hellquila")]
