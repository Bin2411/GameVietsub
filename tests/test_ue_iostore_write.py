"""Ghi container IoStore vá (UE5): hàm băm, sửa chữ trong package zen, dựng .utoc/.ucas/.pak."""
import struct
from pathlib import Path

import pytest

from vietsub.formats import ue_iostore as io
from vietsub.formats import ue_pak
from vietsub.formats.ue_hash import blake3, cityhash64, ue_name_hash

TAG = b"\xc1\x83\x2a\x9e"


def _fs(s: str) -> bytes:
    if s.isascii():
        b = s.encode() + b"\0"
        return struct.pack("<i", len(b)) + b
    b = s.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(b) // 2)) + b


def test_hashes_match_reference_values():
    assert blake3(b"").hex().startswith("af1349b9f5f9a1a6a0404dea36dcc949")
    assert blake3(b"abc").hex() == "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85"
    # vector chính thức của BLAKE3 (input i % 251): 1024 byte = đúng một chunk, 3073 byte = cây nhiều tầng
    assert blake3(bytes(i % 251 for i in range(1024))).hex().startswith("42214739f095a406f3fc83deb889744a")
    assert blake3(bytes(i % 251 for i in range(3073))).hex().startswith("7124b49501012f81cc7f11ca069ec922")
    assert cityhash64(b"") == 0x9AE16A3B2F90404F
    # mã container / package đọc từ gói UE5 thật (gói Việt hóa cộng đồng của một game)
    assert ue_name_hash("zzz_Pukey_ReviewedVI_P") == 0x5C369958D1B5F643
    assert ue_name_hash("/Game/Bacchus/Text/DA_LocalizeTextData_EndingCall") == 0x6D21E0F670A60143


def _zen(exports: list[bytes], tag: bool = True) -> bytes:
    """Package zen tối thiểu: header 0x40 + export map (72 byte/export) + export bundle (lệnh serialize)."""
    n = len(exports)
    emap = 0x40
    ebundle = emap + 72 * n
    hsize = ebundle + 8 * 2 * n
    head = bytearray(hsize)
    struct.pack_into("<II", head, 0, 0, hsize)
    struct.pack_into("<7i", head, 24, emap, emap, emap, ebundle, hsize, hsize, hsize)
    off = 0
    for i, e in enumerate(exports):
        struct.pack_into("<QQ", head, emap + 72 * i, off, len(e))
        off += len(e)
    # bundle: create cho mọi export rồi serialize theo thứ tự ngược (dữ liệu nằm theo thứ tự serialize)
    cmds = [(i, 0) for i in range(n)] + [(i, 1) for i in reversed(range(n))]
    for k, (i, c) in enumerate(cmds):
        struct.pack_into("<II", head, ebundle + 8 * k, i, c)
    body = b"".join(exports[i] for i in reversed(range(n)))
    return bytes(head) + body + (TAG if tag else b"")


def _row(key: str, en: str) -> bytes:
    return _fs(key) + struct.pack("<i", 3) + _fs("こんにちは") + _fs(en) + _fs("Bonjour")


def test_patch_zen_strings_updates_export_sizes():
    e0 = b"\x01\x05" + _row("K_0", "Hello") + _row("K_1", "Goodbye")
    e1 = b"\x00\x05" + _row("K_2", "Shot")
    pkg = _zen([e0, e1])
    hsize = struct.unpack_from("<I", pkg, 4)[0]
    # export 1 nằm trước export 0 trong dữ liệu (thứ tự serialize)
    o_shot = pkg.index(b"Shot\0") - 4
    o_bye = pkg.index(b"Goodbye\0") - 4
    out = io.patch_zen_strings(pkg, {o_shot: "Cú bắn", o_bye: "Tạm biệt"})
    assert out.endswith(TAG)
    sizes = [struct.unpack_from("<QQ", out, 0x40 + 72 * i) for i in range(2)]
    assert sizes[1][1] == len(e1) + len(_fs("Cú bắn")) - len(_fs("Shot"))
    assert sizes[0][0] == 0 and sizes[1][0] == sizes[0][1]         # vị trí gốc: export 1 sau export 0
    assert hsize + sizes[0][1] + sizes[1][1] + 4 == len(out)
    assert "Tạm biệt".encode("utf-16-le") in out and b"Hello\0" in out and b"Goodbye" not in out
    with pytest.raises(io.IoStoreError):
        io.patch_zen_strings(pkg, {5: "x"})                         # trong header: từ chối


def _src_header(ids_entries: list[tuple[bytes, list[bytes]]]) -> bytes:
    """Container header bản 5: mỗi package có thể import vài package khác."""
    n = len(ids_entries)
    head = bytearray(16 * n)
    data = bytearray()
    for i, (_, imports) in enumerate(ids_entries):
        rel = 16 * n + len(data) - 16 * i if imports else 0
        struct.pack_into("<II", head, 16 * i, len(imports), rel)
        data += b"".join(imports)
    store = bytes(head + data)
    out = bytearray(struct.pack("<IIQI", io.HEADER_MAGIC, 5, 0x1234, n))
    out += b"".join(pid for pid, _ in ids_entries)
    out += struct.pack("<I", len(store)) + store
    out += b"\0" * 20 + struct.pack("<Q", 0) + struct.pack("<I", 4) + b"\0" * 8
    struct.pack_into("<Q", out, len(out) - 20, len(out) - 4)
    return bytes(out)


def test_write_container_roundtrip(tmp_path):
    pa, pb, pc = (struct.pack("<Q", x) for x in (0x90, 0x10, 0x50))
    imp = struct.pack("<Q", 0x77)
    src = _src_header([(pc, []), (pa, [imp]), (pb, [])])
    big = bytes(range(256)) * 300                                   # > 64 KB: nhiều khối
    pkgs = [("../../../G/Content/Text/A.uasset", pa + b"\0\0\0\x01", big),
            ("../../../G/Content/Text/B.uasset", pb + b"\0\0\0\x01", b"bbbb"),
            ("../../../G/Content/Other/C.uasset", pc + b"\0\0\0\x01", b"c" * 10)]
    utoc = tmp_path / "zz_GameVietsub_P.utoc"
    io.write_container(utoc, pkgs, [src])
    toc = io.read_toc(utoc)
    assert toc.version == 8 and not toc.encrypted and toc.container_id == ue_name_hash("zz_GameVietsub_P")
    got = {e.path: io.read_chunk(toc, e.index) for e in toc.entries}
    assert got == {p: d for p, _, d in pkgs}
    assert [toc.ids[e.index] for e in toc.entries if e.path.endswith("A.uasset")] == [pa + b"\0\0\0\x01"]
    hdr = io.container_header(toc)
    ver, entries, tail = io._store_entries(hdr)
    n = struct.unpack_from("<I", hdr, 16)[0]
    assert [hdr[20 + 8 * i:28 + 8 * i] for i in range(n)] == [pb, pc, pa]     # tăng dần như UnrealPak
    assert entries[pa][0] == (1, imp) and entries[pb][0] == (0, b"")
    # mã băm chunk (BLAKE3 20 byte) nằm sau cây thư mục
    b = utoc.read_bytes()
    meta = len(b) - 24 * len(toc.ids)
    assert b[meta:meta + 20] == blake3(big, 20)


def test_empty_pak_is_readable(tmp_path):
    p = tmp_path / "zz_GameVietsub_P.pak"
    ue_pak.write_empty_pak(p)
    info = ue_pak.read_index(p)
    assert info.entries == [] and len(p.read_bytes()) == 347


PAKS = Path("D:/SteamLibrary/steamapps/common/PUKEY_GODDESS_SHOT_TRICK/PUKEY_GODDESS_SHOT_TRICK/Content/Paks")
MOD = PAKS / "zzz_Pukey_ReviewedVI_P.utoc"


def test_rebuilds_community_container_byte_for_byte(tmp_path):
    """Dựng lại gói Việt hóa cộng đồng (chỉ đọc) từ chính các package của nó: phải trùng từng byte."""
    if not (MOD.exists() and (PAKS / "PUKEY_GODDESS_SHOT_TRICK-Windows.utoc").exists()):
        pytest.skip("không có gói mẫu trên máy")
    root = PAKS.parents[2]
    m = io.read_toc(MOD)
    g = io.read_toc(PAKS / "PUKEY_GODDESS_SHOT_TRICK-Windows.utoc")
    by = {e.index: e for e in m.entries}
    pk = [(by[i].path, m.ids[i], io.read_chunk(m, i)) for i in range(len(m.ids)) if i in by]
    out = tmp_path / MOD.name
    io.write_container(out, pk, [io.container_header(g, root)])
    assert out.read_bytes() == MOD.read_bytes()
    assert out.with_suffix(".ucas").read_bytes() == MOD.with_suffix(".ucas").read_bytes()
    p = tmp_path / "x.pak"
    ue_pak.write_empty_pak(p)
    assert p.read_bytes() == MOD.with_suffix(".pak").read_bytes()


def test_pick_filler_only_when_single_directory():
    """Gói chỉ có file của một thư mục bị game UE5 bỏ qua: thêm package nguyên bản nhỏ nhất ở thư mục khác."""
    E = io.IoEntry
    paths = ["../../../G/Content/Text/A.uasset", "../../../G/Content/Text/B.uasset",
             "../../../G/Content/UI/Big.uasset", "../../../Engine/Content/S.uasset", "../../../G/Content/UI/x.ubulk"]
    toc = io.Toc.__new__(io.Toc)
    toc.entries = [E(p, i) for i, p in enumerate(paths)]
    toc.ids = [bytes(11) + bytes([1])] * 4 + [bytes(11) + bytes([2])]
    toc.offlen = [(0, 50), (0, 60), (0, 900), (0, 301), (0, 5)]
    assert io.pick_filler(toc, paths[:2]).path == "../../../Engine/Content/S.uasset"
    assert io.pick_filler(toc, [paths[0], paths[2]]) is None
