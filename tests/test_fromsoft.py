"""Game FromSoftware có bản Việt hóa Mod Engine: đọc/ghi DCX > BND4 > FMG, chỉ dịch câu còn sót."""
import struct
import zlib

from vietsub.formats import fromsoft as F


def make_fmg(entries: dict[int, str | None]) -> bytes:
    ids = sorted(entries)
    groups, start = [], None                      # nhóm các mã liên tiếp
    for i, k in enumerate(ids):
        if start is None or k != ids[i - 1] + 1:
            groups.append([i, k, k])
        else:
            groups[-1][2] = k
    table = 0x28 + len(groups) * 16
    head = bytearray(0x28)
    head[2] = 2
    struct.pack_into("<ii", head, 0x0C, len(groups), len(ids))
    struct.pack_into("<q", head, 0x18, table)
    body = b"".join(struct.pack("<iiii", a, b, c, 0) for a, b, c in groups)
    out = bytearray(head + body + b"\0" * (8 * len(ids)))
    for i, k in enumerate(ids):
        t = entries[k]
        if t is not None:
            struct.pack_into("<q", out, table + 8 * i, len(out))
            out += t.encode("utf-16le") + b"\0\0"
    struct.pack_into("<i", out, 4, len(out))
    return bytes(out)


def make_bnd4(files: list[tuple[int, str, bytes]]) -> bytes:
    n = len(files)
    head = bytearray(0x40)
    head[:4] = b"BND4"
    struct.pack_into("<i", head, 0x0C, n)
    struct.pack_into("<q", head, 0x10, 0x40)
    struct.pack_into("<q", head, 0x20, 0x24)
    names = b""
    name_offs = []
    base = 0x40 + 0x24 * n
    for _, name, _ in files:
        name_offs.append(base + len(names))
        names += name.encode("utf-16le") + b"\0\0"
    data_start = base + len(names)
    entries, data = b"", b""
    for (fid, _, d), no in zip(files, name_offs):
        entries += struct.pack("<B3xiqqIiI", 0x40, -1, len(d), len(d), data_start + len(data), fid, no)
        data += d
    struct.pack_into("<q", head, 0x28, data_start)
    return bytes(head) + entries + names + data


def make_dcx(data: bytes) -> bytes:
    h = bytearray(0x4C)
    h[:4] = b"DCX\0"
    h[0x18:0x1C] = b"DCS\0"
    h[0x24:0x28] = b"DCP\0"
    h[0x28:0x2C] = b"DFLT"
    h[0x40:0x44] = b"DCA\0"
    return F.dcx_write(bytes(h), data)


def make_game(tmp_path):
    g = tmp_path / "Sekiro"
    (g / "mods" / "msg" / "engUS").mkdir(parents=True)
    (g / "sekiro.exe").write_bytes(b"MZ")
    names = make_fmg({1: "Thành Ashina", 2: "Chùa Senpou", 3: "Hồ lô thuốc", 4: "Kusabimaru"})
    talk = make_fmg({10: "Này Sói.", 11: "Ngài Gen-ichiro...", 12: "You must protect the young lord.",
                     13: "Hãy đi đi.", 14: None, 15: "<?null?>"})
    unused = make_fmg({i: f"Unused DS3 line number {i}" for i in range(100, 140)} | {141: "Chào"})
    bnd = make_bnd4([(18, "N:\\x\\msg\\engUS\\地名.fmg", names), (1, "N:\\x\\msg\\engUS\\会話.fmg", talk),
                     (2, "N:\\x\\msg\\engUS\\血文字.fmg", unused)])
    p = g / "mods" / "msg" / "engUS" / "menu.msgbnd.dcx"
    p.write_bytes(make_dcx(bnd))
    return g, p


def test_round_trip_and_leftovers(tmp_path):
    g, p = make_game(tmp_path)
    h = F.FmgBundleHandler()
    units = h.extract(p)
    # bảng 血文字 bỏ qua (gần như chưa dịch); "Kusabimaru" là tên riêng, bước lập kế hoạch giữ nguyên miễn phí
    assert [u.source for u in units] == ["Kusabimaru", "You must protect the young lord."]
    assert "Thành Ashina" in h.terms and "Kusabimaru" not in h.terms
    assert h.write(p, units, {"You must protect the young lord.": "Phải bảo vệ thiếu chủ."})
    files = F.bnd4_read(F.dcx_read(p.read_bytes())[1])
    talk = F.fmg_read(files[1]["data"])
    assert talk[12] == "Phải bảo vệ thiếu chủ." and talk[10] == "Này Sói." and talk[14] is None
    assert [f["name"] for f in files][0].endswith("地名.fmg") and files[0]["id"] == 18
    assert F.fmg_read(files[2]["data"])[100] == "Unused DS3 line number 100"


def test_pipeline_detects_modengine_and_uses_terms(tmp_path):
    from conftest import FakeTranslator
    from vietsub.config import Settings
    from vietsub.pipeline import Pipeline
    from vietsub.tm import TranslationMemory
    g, p = make_game(tmp_path)
    pl = Pipeline("Sekiro", g, "sek", Settings(), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=FakeTranslator(), log=lambda *_: None)
    info, units = pl.scan()
    assert info.engine == "FromSoftware (Sekiro)" and len(units) == 2
    plan = pl.plan(info, units)
    assert plan.kept_names == 1 and plan.estimate.items == 1
    assert "Thành Ashina" in plan.system_prompt and "partial Vietnamese translation" in plan.system_prompt
    rep = pl.apply(plan, pl.translate(plan))
    assert rep.files_written == 1
    talk = F.fmg_read(F.bnd4_read(F.dcx_read(p.read_bytes())[1])[1]["data"])
    assert talk[12].startswith("VI:")


def test_fromsoft_without_mod_explains(tmp_path):
    from vietsub.detect import detect
    g = tmp_path / "DS3"
    g.mkdir()
    (g / "DarkSoulsIII.exe").write_bytes(b"MZ")
    info = detect(g)
    assert info.engine == "FromSoftware (Dark Souls III)" and not info.targets and info.warnings
