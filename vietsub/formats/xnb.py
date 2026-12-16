"""File .xnb của XNA/MonoGame (Stardew Valley): đọc tài nguyên kiểu Dictionary<string|int, string>.

Bản dịch không sửa file game: ghi thành gói Content Patcher (Mods/[CP] GameVietsub) với các lệnh EditData
thay giá trị tiếng Anh. Cần SMAPI + Content Patcher.

Với tài nguyên Data/* (giá trị dạng nhiều trường cách nhau bởi "/", sự kiện là kịch bản lệnh), chỉ lấy
đoạn trong ngoặc kép (lời thoại sự kiện) và trường là câu văn; phần còn lại giữ nguyên.
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

from ..optimize import looks_english
from .base import Handler, TextUnit, is_translatable
from .lzx import LzxError, xnb_decompress

_LOCALE = re.compile(r"\.[a-z]{2}-[A-Z]{2}\.xnb$", re.I)
_DICT = re.compile(r"DictionaryReader`2\[\[System\.(String|Int32),[^\]]*\],\[System\.String,")
TEXT_DIRS = ("Strings", "Characters/Dialogue", "Data")
# tài nguyên Data chỉ chứa dữ liệu kỹ thuật / tên tham chiếu, không nên dịch
_DATA_SKIP = re.compile(r"^Data/(ObjectContextTags|AnimationDescriptions|Achievements|"
                        r"TailoringRecipes|CraftingRecipes|CookingRecipes|FarmAnimals|Fish|Locations)$")
_QUOTED = re.compile(r'"([^"]*)"')
# Data/* dạng nhiều trường "/": chỉ dịch các cột là chữ hiển thị (cột khác là tên nội bộ, mã số, cờ).
# Tài nguyên Data không có trong bảng và có "/" thì bỏ qua (trừ kịch bản sự kiện/lễ hội: lấy lời trong ngoặc kép).
DATA_WHOLE = {"Data/mail", "Data/ExtraDialogue", "Data/EngagementDialogue", "Data/SecretNotes", "Data/TV/TipChannel"}
DATA_FIELDS = {
    "Data/NPCGiftTastes": {0, 2, 4, 6, 8},
    "Data/Quests": {1, 2, 3},
    "Data/hats": {1, 5},
    "Data/Boots": {1, 6},
    "Data/TV/CookingChannel": {1},
}
PACK_ID = "GameVietsub.Translation"
LANG_CODE = "gvvi"                       # ngôn ngữ riêng "Tiếng Việt (GameVietsub)" trong menu chọn ngôn ngữ


def language_changes(line_spacing: int) -> list[dict]:
    """Khai báo ngôn ngữ riêng có font BmFont tiếng Việt + nạp font/nút do app tạo (assets/)."""
    when = {"Language": LANG_CODE}
    zoom = round(48 / max(1, line_spacing), 2)
    return [
        {"Action": "EditData", "Target": "Data/AdditionalLanguages", "Entries": {PACK_ID: {
            "ID": PACK_ID, "LanguageCode": LANG_CODE, "ButtonTexture": "Mods/GameVietsub/Button",
            "UseLatinFont": False, "FontFile": "Fonts/GameVietsub", "FontPixelZoom": zoom,
            "FontApplyYOffset": True, "NumberComma": ",", "TimeFormat": "[HOURS_24]:[MINUTES]",
            "ClockTimeFormat": "[HOURS_24]:[MINUTES]", "ClockDateFormat": "[DAY_OF_WEEK]. [DAY_OF_MONTH]",
            "UseGenderedCharacterTranslations": False}}},
        {"Action": "Load", "Target": "Mods/GameVietsub/Button", "FromFile": "assets/Button.png"},
        {"Action": "Load", "Target": "Fonts/GameVietsub", "FromFile": "assets/GameVietsub.fnt"},
        {"Action": "Load", "Target": "Fonts/GameVietsub_0", "FromFile": "assets/GameVietsub_0.png"},
        {"Action": "Load", "Target": "Fonts/SpriteFont1, Fonts/SmallFont, Fonts/tinyFont",
         "FromFile": "assets/{{TargetWithoutPath}}.xnb", "When": when},
    ]
MANIFEST = {
    "Name": "GameVietsub - Tiếng Việt",
    "Author": "GameVietsub",
    "Version": "1.0.0",
    "Description": "Bản dịch tiếng Việt tạo bởi GameVietsub.",
    "UniqueID": PACK_ID,
    "ContentPackFor": {"UniqueID": "Pathoschild.ContentPatcher"},
}


class XnbError(ValueError):
    pass


def _r7(b: bytes, p: int) -> tuple[int, int]:
    v = s = 0
    while True:
        x = b[p]
        p += 1
        v |= (x & 0x7F) << s
        s += 7
        if x < 0x80:
            return v, p


def _rstr(b: bytes, p: int) -> tuple[str, int]:
    n, p = _r7(b, p)
    return b[p:p + n].decode("utf-8"), p + n


def xnb_body(data: bytes) -> bytes:
    if data[:3] != b"XNB" or len(data) < 10:
        raise XnbError("không phải file XNB")
    flags = data[5]
    if flags & 0x80:
        size, dsize = struct.unpack_from("<II", data, 6)
        try:
            return xnb_decompress(data, 14, size - 14, dsize)
        except (LzxError, IndexError) as e:
            raise XnbError(f"giải nén LZX lỗi: {e}") from e
    if flags & 0x40:
        raise XnbError("XNB nén LZ4 chưa hỗ trợ")
    return data[10:]


def read_string_dict(data: bytes) -> dict[str, str] | None:
    """Trả dict nếu file là Dictionary<string|int, string>, ngược lại None."""
    b = xnb_body(data)
    nread, p = _r7(b, 0)
    readers = []
    for _ in range(nread):
        name, p = _rstr(b, p)
        p += 4
        readers.append(name)
    if not readers:
        return None
    m = _DICT.search(readers[0])
    if not m:
        return None
    int_keys = m.group(1) == "Int32"
    _, p = _r7(b, p)                     # số shared resources
    tid, p = _r7(b, p)
    if tid != 1:
        return None
    (count,) = struct.unpack_from("<i", b, p)
    p += 4
    out = {}
    for _ in range(count):
        if int_keys:
            (k,) = struct.unpack_from("<i", b, p)
            p += 4
            key = str(k)
        else:
            t, p = _r7(b, p)
            if t == 0:
                raise XnbError("khóa rỗng")
            key, p = _rstr(b, p)
        t, p = _r7(b, p)
        if t == 0:
            out[key] = None
            continue
        out[key], p = _rstr(b, p)
    return out


def asset_name(content: Path, f: Path) -> str:
    return f.relative_to(content).with_suffix("").as_posix()


def text_assets(content: Path) -> list[Path]:
    """Các file .xnb tiếng Anh (không có hậu tố ngôn ngữ) trong thư mục chứa chữ."""
    out = []
    for d in TEXT_DIRS:
        base = content / d
        if base.is_dir():
            out += [f for f in sorted(base.rglob("*.xnb")) if not _LOCALE.search(f.name)]
    return out


_WORD = re.compile(r"^[A-Za-z@'\u2019,.!?\u2026:;()\"-]*[A-Za-z][A-Za-z@'\u2019,.!?\u2026:;()\"-]*$")


def _sentence(s: str, min_words: int) -> bool:
    """Câu văn thật: đủ số từ, đa số token là chữ (không phải danh sách mã số / tên định danh)."""
    s2 = s.strip()
    toks = s2.split()
    words = [t for t in toks if _WORD.match(t)]
    return (len(words) >= min_words and len(words) >= 0.7 * len(toks) and is_translatable(s2)
            and looks_english(s2))


def pieces(asset: str, value: str):
    """Sinh (vị trí, chuỗi) cần dịch trong một giá trị. Vị trí: 'w' (cả giá trị) hoặc 'f{i}' / 'f{i}q{j}'."""
    if not value:
        return
    if not asset.startswith("Data/") or asset in DATA_WHOLE:
        if is_translatable(value):
            yield "w", value
        return
    if "/" not in value and '"' not in value:
        if _sentence(value, 2):
            yield "w", value
        return
    script = asset.startswith(("Data/Events", "Data/Festivals"))
    cols = DATA_FIELDS.get(asset)
    if not script and cols is None:
        return
    for i, fld in enumerate(value.split("/")):
        if script:
            for j, q in enumerate(_QUOTED.findall(fld)):
                if any(c.isalpha() for c in q) and is_translatable(q):
                    yield f"f{i}q{j}", q
        elif i in cols and _sentence(fld, 1):
            yield f"f{i}", fld


def apply(value: str, repl: dict[str, str]) -> str:
    """Thay các vị trí (từ pieces) bằng bản dịch; vị trí không có trong repl giữ nguyên."""
    if "w" in repl:
        return repl["w"]
    fields = value.split("/")
    for i, fld in enumerate(fields):
        if f"f{i}" in repl:
            fields[i] = repl[f"f{i}"]
        elif '"' in fld and any(k.startswith(f"f{i}q") for k in repl):
            j = -1

            def sub(m, i=i):
                nonlocal j
                j += 1
                t = repl.get(f"f{i}q{j}")
                return f'"{t}"' if t is not None else m.group(0)
            fields[i] = _QUOTED.sub(sub, fld)
    return "/".join(fields)


def _clean(t: str, quoted: bool) -> str:
    # dấu ngoặc kép / gạch chéo trong bản dịch sẽ làm vỡ kịch bản sự kiện
    if quoted:
        t = t.replace('"', "'")
    return t


class XnbContentPatcherHandler(Handler):
    """Đích: Mods/[CP] GameVietsub/content.json; nguồn: các .xnb từ điển chuỗi trong Content/."""
    name = "xnb-cp"

    def __init__(self, content: Path):
        self.content = content

    def _dicts(self):
        for f in text_assets(self.content):
            asset = asset_name(self.content, f)
            if _DATA_SKIP.match(asset):
                continue
            try:
                d = read_string_dict(f.read_bytes())
            except (OSError, XnbError, IndexError, UnicodeDecodeError, struct.error):
                continue
            if d:
                yield asset, d

    def extract(self, path: Path) -> list[TextUnit]:
        units = []
        for asset, d in self._dicts():
            for k, v in d.items():
                for loc, s in pieces(asset, v or ""):
                    units.append(TextUnit(file=path, key=f"{asset}|{k}|{loc}", source=s,
                                          context=f"{asset}:{k}"))
        return units

    def write(self, path: Path, units, translations) -> bool:
        changes = []
        for asset, d in self._dicts():
            entries = {}
            for k, v in d.items():
                repl = {}
                for loc, s in pieces(asset, v or ""):
                    t = translations.get(s)
                    if t and t != s:
                        quoted = "q" in loc
                        t = _clean(t, quoted)
                        if asset.startswith("Data/") and loc != "w":
                            t = t.replace("/", "-")
                        repl[loc] = t
                if repl:
                    entries[k] = apply(v, repl)
            if entries:
                changes.append({"Action": "EditData", "Target": asset, "Entries": entries,
                                "When": {"Language": LANG_CODE}})
        if not changes:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        from .xna_fonts import stardew_fonts
        if stardew_fonts(self.content, path.parent):
            from .spritefont import read_font
            line = read_font((path.parent / "assets" / "SpriteFont1.xnb").read_bytes()).line_spacing
            changes = language_changes(line) + changes
        path.write_text(json.dumps({"Format": "2.0.0", "Changes": changes}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        (path.parent / "manifest.json").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
        return True


def is_stardew(root: Path) -> bool:
    return (root / "Content" / "Strings").is_dir() and any(
        (root / n).exists() for n in ("Stardew Valley.dll", "Stardew Valley.exe", "StardewValley.exe"))
