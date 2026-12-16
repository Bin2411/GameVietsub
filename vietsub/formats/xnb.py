"""File .xnb của XNA / MonoGame / FNA: đọc và ghi tài nguyên từ điển chuỗi Dictionary<string|int, string>.

Dùng chung cho mọi game XNA, không cần biết trước tên file:
- File chứa chữ được nhận ra bằng type reader trong header (main_reader), không theo tên.
- Phần cần dịch trong mỗi giá trị do XnbRules quyết định. Mặc định đoán theo hình dạng dữ liệu (_analyze):
  giá trị là câu văn -> dịch cả câu; giá trị nhiều trường cách nhau bởi "/" -> chỉ các cột là câu văn;
  đoạn kịch bản lệnh -> chỉ lời trong ngoặc kép. Tên (chữ Hoa ngắn) và mã nội bộ không bị dịch.
- Hồ sơ game (vietsub/data/profiles/*.json, xem vietsub/profiles.py) có thể ghi đè: thư mục chứa chữ,
  tài nguyên bỏ qua, cột được dịch.

Cách ghi:
- Mặc định (XnbHandler): sửa .xnb tại chỗ (pipeline sao lưu trước), ghi dạng không nén; sau đó thêm chữ có dấu
  vào mọi font ảnh của game (finalize -> xna_fonts.patch_fonts_inplace).
- Game có hệ mod riêng dùng bộ ghi riêng, không sửa file game: SMAPI (Stardew) -> gói Content Patcher
  (XnbContentPatcherHandler).
"""
from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from ..optimize import looks_english
from .base import Handler, TextUnit, is_translatable
from .lzx import LzxDecoder, LzxError, xnb_decompress

_LOCALE = re.compile(r"\.[a-z]{2}-[A-Z]{2}\.xnb$", re.I)
_DICT = re.compile(r"DictionaryReader`2\[\[System\.(String|Int32),[^\]]*\],\[System\.String,")
_QUOTED = re.compile(r'"([^"]*)"')
XNA_MARKERS = ("Microsoft.Xna.Framework.dll", "Microsoft.Xna.Framework.Game.dll", "MonoGame.Framework.dll", "FNA.dll")
SEPARATORS = ("/", "^", "|")            # ký tự ngăn cột hay gặp trong bản ghi dữ liệu dạng chuỗi
MAX_TEXT_XNB = 16 * 1024 * 1024          # file chữ không bao giờ lớn như vậy; file to là ảnh/âm thanh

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
    if flags & 0x40:                                  # MonoGame: LZ4 dạng block, sau 4 byte kích thước giải nén
        try:
            import lz4.block
            (dsize,) = struct.unpack_from("<I", data, 10)
            return lz4.block.decompress(data[14:], uncompressed_size=dsize)
        except ImportError as e:
            raise XnbError("thiếu thư viện lz4 để giải nén XNB") from e
        except Exception as e:
            raise XnbError(f"giải nén LZ4 lỗi: {e}") from e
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




def main_reader(path: Path) -> str:
    """Tên type reader chính của file .xnb (vd. ...DictionaryReader`2[...], ...SpriteFontReader).
    Chỉ giải nén frame đầu nên đọc được hàng nghìn file trong vài giây. Trả "" nếu không đọc được."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(70000)
        if data[:3] != b"XNB" or len(data) < 16:
            return ""
        flags = data[5]
        if flags & 0x80:
            pos = 14
            hi = data[pos]
            if hi == 0xFF:
                frame, block, pos = (data[pos + 1] << 8) | data[pos + 2], (data[pos + 3] << 8) | data[pos + 4], pos + 5
            else:
                frame, block, pos = 0x8000, (hi << 8) | data[pos + 1], pos + 2
            b = LzxDecoder(16).decompress_frame(data, pos, block, frame)
        elif flags & 0x40:
            b = xnb_body(Path(path).read_bytes())
        else:
            b = data[10:]
        n, p = _r7(b, 0)
        if not n:
            return ""
        name, _ = _rstr(b, p)
        return name
    except (OSError, LzxError, XnbError, IndexError, UnicodeDecodeError, struct.error, ValueError):
        return ""


def write_string_dict(data: bytes, values: dict[str, str | None]) -> bytes:
    """Dựng lại file .xnb từ điển chuỗi với các giá trị mới (khóa thiếu trong `values` giữ nguyên).
    Giữ nguyên danh sách type reader, thứ tự khóa và mã kiểu của từng mục; ghi không nén."""
    b = xnb_body(data)
    nread, p = _r7(b, 0)
    readers = []
    for _ in range(nread):
        name, p = _rstr(b, p)
        p += 4
        readers.append(name)
    m = _DICT.search(readers[0]) if readers else None
    if not m:
        raise XnbError("không phải từ điển chuỗi")
    int_keys = m.group(1) == "Int32"
    _, p = _r7(b, p)
    prefix = b[:p]
    tid, p = _r7(b, p)
    (count,) = struct.unpack_from("<i", b, p)
    p += 4
    out = bytearray(prefix) + _w7(tid) + struct.pack("<i", count)
    for _ in range(count):
        if int_keys:
            (k,) = struct.unpack_from("<i", b, p)
            out += b[p:p + 4]
            p += 4
            key = str(k)
        else:
            kt, p = _r7(b, p)
            key, p = _rstr(b, p)
            out += _w7(kt) + _wstr(key)
        vt, p = _r7(b, p)
        old = None
        if vt:
            old, p = _rstr(b, p)
        new = values.get(key, old)
        if new is None:
            out += _w7(0)
        else:
            out += _w7(vt or _string_tid(readers)) + _wstr(new)
    body = bytes(out)
    return b"XNB" + data[3:5] + bytes([data[5] & 0x01]) + struct.pack("<I", 10 + len(body)) + body


def _string_tid(readers: list[str]) -> int:
    for i, r in enumerate(readers):
        if r.startswith("Microsoft.Xna.Framework.Content.StringReader"):
            return i + 1
    return 1


def _w7(n: int) -> bytes:
    out = bytearray()
    while True:
        c = n & 0x7F
        n >>= 7
        out.append(c | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _wstr(s: str) -> bytes:
    e = s.encode("utf-8")
    return _w7(len(e)) + e


def asset_name(content: Path, f: Path) -> str:
    return f.relative_to(content).with_suffix("").as_posix()


def xna_content(root: Path) -> Path | None:
    """Thư mục Content nếu đây là game XNA/MonoGame/FNA (có file .xnb), ngược lại None."""
    content = root / "Content"
    if not content.is_dir():
        return None
    if any((root / n).exists() for n in XNA_MARKERS) or next(content.rglob("*.xnb"), None):
        return content
    return None


# ------------------------------------------------------------------ chọn phần cần dịch
_WORD = re.compile(r"^[A-Za-z@'\u2019,.!?\u2026:;()\"-]*[A-Za-z][A-Za-z@'\u2019,.!?\u2026:;()\"-]*$")
_COMMAND = re.compile(r"[a-z]+[A-Z]\w*(\s|$)")            # addCraftingRecipe Fairy Dust, awardFestivalPrize x
_UNDERSCORE = re.compile(r"(^|[\s#])\w+_\w+")                         # fall_Wed_01_old, event_apologize1
_IDENT = re.compile(r"[A-Za-z0-9]*[_.\d][\w.]*|[a-z]+[A-Z]\w*")      # player_name, Item.Name, x2, camelCase


def _sentence(s: str, min_words: int) -> bool:
    """Câu văn thật: đủ số từ, đa số token là chữ (không phải danh sách mã số / tên định danh)."""
    s2 = s.strip()
    toks = s2.split()
    words = [t for t in toks if _WORD.match(t)]
    return (len(words) >= min_words and len(words) >= 0.7 * len(toks) and is_translatable(s2)
            and looks_english(s2))


_CODE_TOKEN = re.compile(r"[{}\[\]%#@<>]|\$[a-z0-9]")                # {0} +{0} [name] %s $h #$b# @ <b>: mã, không tính
_SCRIPT_TOKEN = re.compile(r"^(true|false|null|-?\d+(\.\d+)?)$")      # đối số của lệnh kịch bản


def _hsentence(s: str, min_words: int) -> bool:
    """Như _sentence nhưng bỏ qua mã điều khiển khi đếm (dùng cho bộ đoán chung)."""
    t = s.strip()
    toks = [x for x in t.split() if not _CODE_TOKEN.search(x)]
    words = [x for x in toks if _WORD.match(x)]
    return (len(words) >= min_words and len(words) >= 0.7 * len(toks) and is_translatable(t)
            and looks_english(t))


def _prose(s: str) -> bool:
    """Lời văn (mô tả, thoại), không phải tên hay dòng lệnh: >= 3 từ, hoặc 2 từ có dấu kết câu."""
    t = s.strip()
    if '"' in t or _COMMAND.match(t) or _UNDERSCORE.search(t):   # đối số trong ngoặc kép, tên lệnh, mã có "_"
        return False
    ends = t[-1:] in ".!?\u2026" or t.rstrip("$0123456789abcdefghijklmnopqrstuvwxyz")[-1:] in ".!?\u2026"
    if not ends and any(_SCRIPT_TOKEN.match(x) for x in t.split()):
        return False
    n = len(t.split())
    return (n >= 3 or (n >= 2 and ends)) and _hsentence(t, 2)


def _text_value(v: str) -> bool:
    t = v.strip()
    return (not _IDENT.fullmatch(t) and not _COMMAND.match(t) and not _UNDERSCORE.match(t) and _hsentence(t, 1)
            and not (len(t.split()) > 2 and t[-1:] not in ".!?\u2026"
                     and all(_SCRIPT_TOKEN.match(x) for x in t.split()[1:] if not _CODE_TOKEN.search(x))))


@dataclass
class XnbRules:
    """Quy tắc chọn chữ. Mặc định: đoán theo dữ liệu. Hồ sơ game: mô tả chặt các tài nguyên dưới data_prefix."""
    dirs: tuple = ()                      # thư mục con của Content chứa chữ; rỗng = cả Content
    skip: re.Pattern | None = None        # tài nguyên bỏ qua (dữ liệu kỹ thuật)
    data_prefix: str = ""                 # tài nguyên dữ liệu chỉ dịch theo whole/fields/scripts của hồ sơ
    whole: frozenset = frozenset()
    fields: dict = field(default_factory=dict)
    scripts: tuple = ()

    @classmethod
    def from_profile(cls, prof: dict | None) -> "XnbRules":
        x = (prof or {}).get("xnb") or {}
        return cls(tuple(x.get("dirs", ())), re.compile(x["skip"]) if x.get("skip") else None,
                   x.get("data_prefix", ""), frozenset(x.get("whole", ())),
                   {k: set(v) for k, v in (x.get("fields") or {}).items()}, tuple(x.get("scripts", ())))

    def files(self, content: Path) -> list[Path]:
        bases = [content / d for d in self.dirs] if self.dirs else [content]
        out = []
        for base in bases:
            if base.is_dir():
                out += [f for f in sorted(base.rglob("*.xnb")) if not _LOCALE.search(f.name)
                        and f.stat().st_size < MAX_TEXT_XNB and not self.skipped(asset_name(content, f))]
        return out

    def skipped(self, asset: str) -> bool:
        return bool(self.skip and self.skip.match(asset))

    def shape(self, asset: str, d: dict) -> tuple:
        """Cách xử lý cả tài nguyên (tính một lần cho mọi giá trị, extract và write cho cùng kết quả)."""
        if self.data_prefix:
            if not asset.startswith(self.data_prefix) or asset in self.whole:
                return ("whole",)
            if asset.startswith(self.scripts):
                return ("profile", None, True)
            return ("profile", self.fields.get(asset), False)
        return _analyze(d)

    def pieces(self, shape: tuple, value: str):
        """Sinh (vị trí, chuỗi) cần dịch. Vị trí: 'w' (cả giá trị) hoặc 'f{i}' / 'f{i}q{j}'."""
        if not value:
            return
        kind = shape[0]
        if kind == "whole":
            if is_translatable(value):
                yield "w", value
        elif kind == "text":
            parts = value.split("/")
            if len(parts) >= 2 or ('"' in value and not _prose(_QUOTED.sub("", value))):
                yield from _record_pieces(value, "/", None)    # bản ghi / dòng lệnh lẫn trong tài nguyên chữ
            elif _text_value(value):
                yield "w", value
        elif kind == "profile":
            _, cols, script = shape
            if "/" not in value and '"' not in value:
                if _sentence(value, 2):
                    yield "w", value
                return
            if not script and cols is None:
                return
            for i, fld in enumerate(value.split("/")):
                if script:
                    for j, q in enumerate(_QUOTED.findall(fld)):
                        if any(c.isalpha() for c in q) and is_translatable(q):
                            yield f"f{i}q{j}", q
                elif i in cols and _sentence(fld, 1):
                    yield f"f{i}", fld
        elif kind == "fields":
            _, cols, sep = shape
            if sep not in value:
                if _prose(value):
                    yield "w", value
                elif '"' in value:
                    yield from _record_pieces(value, sep, set())
                return
            yield from _record_pieces(value, sep, cols)

    @staticmethod
    def sep(shape: tuple) -> str:
        return shape[2] if shape[0] == "fields" else "/"


def _record_pieces(value: str, sep: str, cols: set | None):
    """Các trường là lời văn (cols=None: tự xét từng trường) và lời trong ngoặc kép của trường là lệnh."""
    for i, fld in enumerate(value.split(sep)):
        if '"' not in fld and ((cols is None and _prose(fld)) or (cols is not None and i in cols
                                                                 and _hsentence(fld, 1))):
            yield f"f{i}", fld
        elif '"' in fld:
            for j, q in enumerate(_QUOTED.findall(fld)):
                if _prose(q) or (_hsentence(q, 1) and q.rstrip()[-1:] in ".!?\u2026"):
                    yield f"f{i}q{j}", q


def _analyze(d: dict) -> tuple:
    """Đoán hình dạng tài nguyên: 'text' (mỗi giá trị là một câu / nhãn), 'fields' (bản ghi nhiều cột "/")."""
    vals = [v for v in d.values() if v]
    if not vals:
        return ("skip",)
    sep = max(SEPARATORS, key=lambda c: sum(c in v for v in vals))
    if sum(sep in v for v in vals) < 0.5 * len(vals):
        return ("text",)
    rows = [v.split(sep) for v in vals]
    from collections import Counter
    width, n = Counter(len(r) for r in rows).most_common(1)[0]
    if width < 3 or n < 0.6 * len(rows):          # số cột không đều: "^"/"/" chỉ là ký tự xuống dòng trong thư, lời văn
        return ("text",)
    cols = set()
    for i in range(max(len(r) for r in rows)):
        col = [r[i] for r in rows if len(r) > i and r[i].strip()]
        if col and sum(_prose(x) for x in col) >= 0.5 * len(col):
            cols.add(i)
    return ("fields", cols, sep)


STARDEW_RULES = None          # quy tắc của hồ sơ Stardew, nạp khi cần (giữ tương thích)


def pieces(asset: str, value: str, rules: "XnbRules | None" = None, d: dict | None = None):
    rules = rules or _stardew_rules()
    yield from rules.pieces(rules.shape(asset, d or {}), value)


def _stardew_rules() -> XnbRules:
    global STARDEW_RULES
    if STARDEW_RULES is None:
        from ..profiles import get
        STARDEW_RULES = XnbRules.from_profile(get("stardew_valley"))
    return STARDEW_RULES


def _load_dict(f: Path):
    try:
        return read_string_dict(f.read_bytes())
    except (OSError, XnbError, IndexError, UnicodeDecodeError, struct.error):
        return None


def apply(value: str, repl: dict[str, str], sep: str = "/") -> str:
    """Thay các vị trí (từ pieces) bằng bản dịch; vị trí không có trong repl giữ nguyên."""
    if "w" in repl:
        return repl["w"]
    fields = value.split(sep)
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
    return sep.join(fields)


def _clean(t: str, quoted: bool) -> str:
    # dấu ngoặc kép / gạch chéo trong bản dịch sẽ làm vỡ kịch bản sự kiện
    if quoted:
        t = t.replace('"', "'")
    return t


class XnbHandler(Handler):
    """Cách ghi mặc định cho game XNA: mỗi .xnb là một đích, sửa tại chỗ. Một đối tượng dùng chung cho mọi file
    để finalize (thêm chữ có dấu vào font) chạy một lần sau khi ghi."""
    name = "xnb"

    def __init__(self, content: Path, rules: XnbRules | None = None):
        self.content, self.rules = content, rules or XnbRules()
        self.wrote = False

    def _items(self, path: Path):
        if "DictionaryReader" not in main_reader(path):
            return None, None, None
        d = _load_dict(path)
        if not d:
            return None, None, None
        asset = asset_name(self.content, path)
        return asset, d, self.rules.shape(asset, d)

    def extract(self, path: Path) -> list[TextUnit]:
        asset, d, shape = self._items(path)
        if not d:
            return []
        return [TextUnit(file=path, key=f"{k}|{loc}", source=s, context=f"{asset}:{k}")
                for k, v in d.items() for loc, s in self.rules.pieces(shape, v or "")]

    def write(self, path: Path, units, translations) -> bool:
        asset, d, shape = self._items(path)
        if not d:
            return False
        new = {}
        for k, v in d.items():
            repl = {}
            for loc, s in self.rules.pieces(shape, v or ""):
                t = translations.get(s)
                if t and t != s:
                    repl[loc] = _clean(t, "q" in loc).replace(self.rules.sep(shape), "-") if loc != "w" else t
            if repl:
                new[k] = apply(v, repl, self.rules.sep(shape))
        if not new:
            return False
        path.write_bytes(write_string_dict(path.read_bytes(), new))
        self.wrote = True
        return True

    def finalize(self, backup, log=lambda m: None) -> int:
        """Sau khi ghi chữ: thêm chữ có dấu tiếng Việt vào mọi font ảnh của game (sao lưu trước)."""
        if not self.wrote:
            return 0
        from .xna_fonts import patch_fonts_inplace
        return patch_fonts_inplace(self.content, backup, log)


class XnbContentPatcherHandler(Handler):
    """Bộ ghi theo hệ mod SMAPI (Stardew Valley): gói Content Patcher Mods/[CP] GameVietsub/content.json,
    không sửa file game. Nguồn: các .xnb từ điển chuỗi trong Content/ (theo quy tắc của hồ sơ game)."""
    name = "xnb-cp"

    def __init__(self, content: Path, rules: XnbRules | None = None):
        self.content = content
        self.rules = rules or _stardew_rules()

    def _dicts(self):
        for f in self.rules.files(self.content):
            d = _load_dict(f)
            if d:
                asset = asset_name(self.content, f)
                yield asset, d, self.rules.shape(asset, d)

    def extract(self, path: Path) -> list[TextUnit]:
        units = []
        for asset, d, shape in self._dicts():
            for k, v in d.items():
                for loc, s in self.rules.pieces(shape, v or ""):
                    units.append(TextUnit(file=path, key=f"{asset}|{k}|{loc}", source=s,
                                          context=f"{asset}:{k}"))
        return units

    def write(self, path: Path, units, translations) -> bool:
        changes = []
        for asset, d, shape in self._dicts():
            entries = {}
            for k, v in d.items():
                repl = {}
                for loc, s in self.rules.pieces(shape, v or ""):
                    t = translations.get(s)
                    if t and t != s:
                        quoted = "q" in loc
                        t = _clean(t, quoted)
                        if loc != "w":
                            t = t.replace(self.rules.sep(shape), "-")
                        repl[loc] = t
                if repl:
                    entries[k] = apply(v, repl, self.rules.sep(shape))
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
