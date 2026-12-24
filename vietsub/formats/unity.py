"""Unity: TextAsset trong file .assets / bundle (qua thư viện UnityPy) và I2 Localization.

Font TextMeshPro (SDF) không thể thêm dấu tiếng Việt tự động; khi đó dùng tùy chọn "bỏ dấu".
"""
from __future__ import annotations

import re
import struct
from functools import lru_cache
from pathlib import Path

from .. import crypto
from ..lang import language_of_name, looks_vietnamese
from .base import Handler, TextUnit, is_translatable
from .generic import FORMATS, guess_format

try:
    import UnityPy  # type: ignore
except ImportError:  # thư viện tùy chọn
    UnityPy = None

_EN_COLS = {"english", "en", "eng", "en_us", "enus", "text_en", "en_text", "englishtext"}
_LOC_HINTS = ("loc", "lang", "text", "string", "dialog", "i18n", "translation", "english", "_en", "en_")


def available() -> bool:
    return UnityPy is not None


_VERSION_RE = re.compile(rb"(\d{4,}\.\d+\.\d+[abfp]\d+)")


@lru_cache(maxsize=None)
def _unity_version_in(data_dir: Path) -> str | None:
    """Đọc phiên bản Unity (vd. 6000.0.61f1) từ phần đầu file globalgamemanagers / data.unity3d."""
    for name in ("globalgamemanagers", "data.unity3d", "mainData"):
        f = data_dir / name
        if f.is_file():
            try:
                with f.open("rb") as fh:
                    m = _VERSION_RE.search(fh.read(4096))
            except OSError:
                continue
            if m:
                return m.group(1).decode("ascii")
    return None


def find_unity_version(path: Path) -> str | None:
    """Tìm thư mục <Game>_Data chứa file đang đọc và lấy phiên bản Unity của game."""
    for p in [path, *path.parents]:
        if p.is_dir() and p.name.endswith("_Data"):
            return _unity_version_in(p)
    return None


def _load(path: Path):
    """Nạp file Unity. Nhiều game (vd. Silksong) xóa phiên bản Unity trong bundle Addressables;
    khi đó UnityPy cần biết phiên bản thật của game, đọc từ globalgamemanagers."""
    ver = find_unity_version(path)
    if ver:
        UnityPy.config.FALLBACK_UNITY_VERSION = ver
    return UnityPy.load(str(path))


@lru_cache(maxsize=4)
def _generator_for(game_root: Path, version: str):
    """Game Unity xóa sơ đồ dữ liệu (typetree) của MonoBehaviour (vd. bảng I2 Localization): dựng lại sơ đồ từ
    code của game (Managed/*.dll hoặc GameAssembly.dll + global-metadata.dat). Cần gói TypeTreeGeneratorAPI."""
    try:
        from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator

        class _Fixed(TypeTreeGenerator):
            def get_nodes(self, assembly, fullname):
                return fix_string_arrays(super().get_nodes(assembly, fullname))

        gen = _Fixed(version)
        gen.load_local_game(str(game_root))
        return gen
    except Exception:
        return None


def fix_string_arrays(nodes: list) -> list:
    """TypeTreeGeneratorAPI ghi kiểu "string" cho cả trường string[] (vd. I2 TermData.Languages); UnityPy coi
    "string" là một chuỗi nên đọc lệch dữ liệu. Trường "string" mà phần tử mảng không phải char -> "vector"."""
    for i, n in enumerate(nodes):
        if n.m_Type == "string" and i + 3 < len(nodes):
            arr, data = nodes[i + 1], nodes[i + 3]
            if arr.m_Level == n.m_Level + 1 and data.m_Level == n.m_Level + 2 and data.m_Type != "char":
                n.m_Type = "vector"
    return nodes


def _attach_generator(env, path: Path) -> bool:
    if getattr(env, "typetree_generator", None) is not None:
        return True
    data_dir = _data_dir(path)
    ver = data_dir and _unity_version_in(data_dir)
    if not ver:
        return False
    gen = _generator_for(data_dir.parent, ver)
    if gen is None:
        return False
    env.typetree_generator = gen
    return True


def _save_env(env, path: Path) -> None:
    from UnityPy.files import BundleFile

    f = list(env.files.values())[0]
    # Bundle giữ nguyên kiểu nén gốc; file .assets (SerializedFile) ghi thẳng.
    data = f.save(packer="original") if isinstance(f, BundleFile) else f.save()
    path.write_bytes(data)


def _font_files(data_dir: Path) -> list[Path]:
    names = ["resources.assets", "globalgamemanagers", "data.unity3d"]
    files = [data_dir / n for n in names if (data_dir / n).exists()]
    files += sorted(p for p in data_dir.glob("sharedassets*.assets"))
    return list(dict.fromkeys(files))


def embedded_fonts(data_dir: Path, limit: int = 12) -> list[tuple[Path, str, bytes]]:
    """Font TrueType/OpenType nằm trong file .assets của game: (file chứa, tên font, dữ liệu font)."""
    out: list[tuple[Path, str, bytes]] = []
    if not UnityPy or not data_dir:
        return out
    seen = set()
    for f in _font_files(data_dir):
        try:
            env = _load(f)
            objs = [o for o in env.objects if o.type.name == "Font"]
        except Exception:
            continue
        for o in objs:
            try:
                d = o.read()
                data = bytes(getattr(d, "m_FontData", b"") or b"")
            except Exception:
                continue
            name = getattr(d, "m_Name", "") or "font"
            if len(data) < 1000 or (name, len(data)) in seen:
                continue
            seen.add((name, len(data)))
            out.append((f, name, data))
            if len(out) >= limit:
                return out
    return out


def replace_embedded_font(path: Path, names: set[str], new_data: bytes) -> int:
    """Thay dữ liệu font trong file .assets (giữ tên font để game vẫn dùng). Cần sao lưu trước."""
    env = _load(path)
    n = 0
    for o in env.objects:
        if o.type.name != "Font":
            continue
        d = o.read()
        if getattr(d, "m_Name", "") in names and getattr(d, "m_FontData", None):
            old = d.m_FontData
            d.m_FontData = list(new_data) if isinstance(old, list) else new_data
            d.save()
            n += 1
    if n:
        _save_env(env, path)
    return n


def _data_dir(path: Path) -> Path | None:
    for p in [path, *path.parents]:
        if p.name.endswith("_Data"):
            return p
    return None


def _script_bytes(script) -> bytes:
    if isinstance(script, bytes):
        return script
    return script.encode("utf-8", "surrogateescape")


def _script_like(orig, out: bytes):
    """Giữ kiểu dữ liệu m_Script như UnityPy trả về (str hoặc bytes)."""
    return out if isinstance(orig, bytes) else out.decode("utf-8", "surrogateescape")


_WORDS = re.compile(r"[A-Za-z]{2,}[^\n]*[ \n][A-Za-z]{2,}")
# chuỗi của lập trình viên: tên kiểu .NET, "Executing Moon.X", định danh camelCase/có số, đường dẫn
_CODEY = re.compile(r"Version=|PublicKeyToken|Culture=|^Executing |\b[A-Z]\w+\.[A-Z]\w+|\b[a-z]+[A-Z][A-Za-z]*\d|"
                    r"\b\w+_\w+\b|[/\\]\w+[/\\]|\.(?:prefab|asset|png|unity|cs)\b")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def raw_strings(raw: bytes, max_len: int = 8000) -> list[tuple[int, int, str]]:
    """Chuỗi Unity (độ dài int32 + UTF-8 + đệm về bội số 4) trông như câu tiếng Anh: [(đầu, cuối, chuỗi)]."""
    from ..optimize import looks_english
    out, i, n = [], 0, len(raw)
    while i + 4 <= n:
        (ln,) = struct.unpack_from("<i", raw, i)
        if 4 <= ln <= max_len and i + 4 + ln <= n:
            try:
                s = raw[i + 4:i + 4 + ln].decode("utf-8")
            except UnicodeDecodeError:
                s = None
            if s and _WORDS.search(s) and not _CTRL.search(s):
                end = i + 4 + ln
                end += (-end) % 4
                if is_translatable(s) and looks_english(s) and not _CODEY.search(s):
                    out.append((i, end, s))
                i = end
                continue
        i += 4
    have = {a for a, _end, _s in out}
    return sorted(out + [x for x in language_labels(raw) if x[0] not in have])


def _text_at(raw: bytes, i: int) -> tuple[int, str] | None:
    """Chuỗi Unity (có thể rỗng) tại `i` -> (vị trí sau chuỗi, chuỗi); None nếu không phải chữ."""
    if i + 4 > len(raw):
        return None
    (ln,) = struct.unpack_from("<i", raw, i)
    end = i + 4 + ln
    if not 0 <= ln <= 8000 or end > len(raw):
        return None
    pad = -end % 4
    if raw[end:end + pad].strip(b"\0"):
        return None
    try:
        s = raw[i + 4:end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if _CTRL.search(s) else (end + pad, s)


def language_labels(raw: bytes, min_langs: int = 5) -> list[tuple[int, int, str]]:
    """Nhãn ngắn (kể cả một từ) đứng đầu bản ghi nhiều ngôn ngữ: int32 số bản ghi, rồi mỗi bản ghi là các chuỗi liền
    nhau "Resolution", "Résolution", "Risoluzione"... Chỉ nhận khi có ít nhất `min_langs` chuỗi mỗi bản ghi và có chữ
    ngoài ASCII (bản dịch thật), nên không nhầm với tên kỹ thuật. -> [(đầu, cuối, chuỗi tiếng Anh)]"""
    out, i = [], 0
    while i + 8 <= len(raw):
        (count,) = struct.unpack_from("<i", raw, i)
        first = _text_at(raw, i + 4) if 1 <= count <= 500 else None
        if not first or len(first[1]) < 2:
            i += 4
            continue
        run, p = [], i + 4
        while (x := _text_at(raw, p)) is not None:
            run.append((p, x[0], x[1]))
            p = x[0]
        while run and not run[-1][2]:                     # số 0 phía sau bản ghi trông như chuỗi rỗng
            run.pop()
        size = -(-len(run) // count)                      # số ngôn ngữ mỗi bản ghi (ngôn ngữ cuối có thể để trống)
        if size < min_langs:
            i += 4
            continue
        for k in range(0, len(run), size):
            rec = run[k:k + size]
            a, b, s = rec[0]
            others = "".join(x[2] for x in rec[1:])
            if s.isascii() and re.search(r"[A-Za-z]{2}", s) and not others.isascii() \
                    and is_translatable(s.replace("/", " / ")) \
                    and not _CODEY.search(s):
                out.append((a, b, s))
        i = run[-1][1]
    return out


def _aligned_string(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<i", len(b)) + b + b"\0" * ((-len(b)) % 4)


class UnityAssetsHandler(Handler):
    """Mỗi TextAsset hợp lệ được xử lý bằng bộ đọc JSON/CSV/XML/PO tương ứng.
    TextAsset bị mã hóa (AES, base64...) được giải mã bằng khóa tự tìm trong code game (xem crypto.py)."""
    name = "unity-assets"

    def __init__(self, sheets: bool = False, raw: bool = False):
        self.sheets = sheets                # đọc cả bảng dữ liệu MonoBehaviour (dòng = mã câu, cột = ngôn ngữ)
        self.raw = raw                      # đọc thẳng chuỗi trong MonoBehaviour (không cần sơ đồ dữ liệu)
        self.sheet_rows = 0
        self.sheet_vi = 0
        self.ciphers: dict[str, str] = {}   # tên TextAsset -> kiểu mã hóa đã giải ("" nếu không mã hóa)
        self.vietnamese: set[str] = set()   # TextAsset "tiếng Anh" nhưng nội dung đã là tiếng Việt
        self.font_dirs: list[Path] = []     # thư mục _Data: sau khi ghi, cho font TextMeshPro hiện được chữ Việt

    @property
    def notes(self) -> list[str]:
        out = []
        enc = sorted({c for c in self.ciphers.values() if c})
        if enc:
            n = sum(1 for c in self.ciphers.values() if c)
            out.append(f"Đã giải mã {n} file chữ ({', '.join(enc)}), khóa lấy từ code của game.")
        if self.vietnamese:
            out.append(f"{len(self.vietnamese)}/{len(self.ciphers)} file chữ tiếng Anh đã chứa tiếng Việt: "
                       "game có thể đã được Việt hóa trước đó.")
        if self.sheet_vi and self.sheet_vi * 5 >= self.sheet_rows:
            out.append(f"{self.sheet_vi:,}/{self.sheet_rows:,} dòng tiếng Anh trong bảng dữ liệu đã là tiếng Việt: "
                       "game có thể đã được Việt hóa trước đó.")
        return out

    @staticmethod
    def _sheet_fields(tree: dict) -> list[tuple[str, str, str | None]]:
        """Trường dạng danh sách dòng có cột tiếng Anh: [(tên trường, tên cột tiếng Anh, tên cột mã câu)]."""
        out = []
        for field, rows in tree.items():
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                continue
            cols = rows[0]
            en = next((k for k in cols if isinstance(cols[k], str) and k.lower() in _EN_COLS), None)
            if not en:
                continue
            key = next((k for k in cols if k.lower() in ("name", "key", "id", "term", "code", "textid", "keyname")
                        and isinstance(cols[k], (str, int))), None)
            out.append((field, en, key))
        return out

    def _iter(self, env, path: Path):
        data_dir = _data_dir(path)
        for obj in env.objects:
            tname = obj.type.name
            if tname == "TextAsset":
                try:
                    data = obj.read()
                    name = getattr(data, "m_Name", "") or ""
                except Exception:
                    continue
                if language_of_name(name) in ("other", "vi"):
                    continue  # chỉ dịch từ tiếng Anh
                if not any(h in name.lower() for h in _LOC_HINTS) and language_of_name(name) != "en":
                    continue
                blob = _script_bytes(data.m_Script)
                codec = None
                try:
                    script = blob.decode("utf-8")
                except UnicodeDecodeError:
                    script = None
                fmt = guess_format(script) if script is not None else None
                if not fmt and data_dir is not None and crypto.available():
                    codec = crypto.find_codec(data_dir, blob)   # chữ bị mã hóa: tự tìm khóa trong code game
                    if codec:
                        try:
                            script = codec.decode(blob).decode("utf-8-sig")
                            fmt = guess_format(script)
                        except (ValueError, UnicodeDecodeError):
                            fmt = None
                if fmt:
                    self.ciphers[name] = codec.describe() if codec else ""
                    if looks_vietnamese(script):
                        self.vietnamese.add(name)
                    yield ("text", obj, data, name, script, fmt, codec)
            elif tname == "MonoBehaviour":
                try:
                    mb_name = obj.peek_name() or ""
                except Exception:          # Unity cũ: không đọc nhanh được tên
                    mb_name = ""
                is_i2 = mb_name == "I2Languages"
                if not is_i2:
                    if self.sheets:
                        try:
                            tree = obj.read_typetree()
                        except Exception:
                            tree = None
                        fields = self._sheet_fields(tree) if tree else []
                        if fields:
                            yield ("sheet", obj, tree, tree.get("m_Name", ""), None, fields, None)
                            continue
                    if self.raw:
                        try:
                            raw = obj.get_raw_data()
                        except Exception:
                            continue
                        name = mb_name.encode("utf-8", "replace").decode("utf-8")
                        found = raw_strings(raw)
                        if found:
                            yield ("raw", obj, raw, name, None, found, None)
                    continue
                try:
                    tree = obj.read_typetree()
                except Exception:
                    if not _attach_generator(env, path):   # sơ đồ bị xóa: dựng lại từ code game rồi đọc lại
                        continue
                    try:
                        tree = obj.read_typetree()
                    except Exception:
                        continue
                yield ("i2", obj, tree, "I2Languages", None, None, None)

    @staticmethod
    def _i2_terms(tree):
        src = tree.get("mSource", tree)
        langs = [l.get("Name", "") for l in src.get("mLanguages", [])]
        en = next((i for i, n in enumerate(langs) if n.lower().startswith("english")), 0)
        return src.get("mTerms", []), en

    def extract(self, path: Path) -> list[TextUnit]:
        if not UnityPy:
            return []
        env = _load(path)
        units = []
        for kind, obj, data, name, script, fmt, codec in self._iter(env, path):
            if kind == "text":
                ex, _ = FORMATS[fmt]
                try:
                    for k, s, c in ex(script):
                        if c and language_of_name(str(c)) == "other":   # dòng/cột của ngôn ngữ khác
                            continue
                        units.append(TextUnit(file=path, key=f"{name}:{k}", source=s, context=c or name))
                except Exception:
                    continue
            elif kind == "raw":
                for off, _end, s in fmt:
                    units.append(TextUnit(file=path, key=f"raw:{obj.path_id}:{off}", source=s, context=name))
            elif kind == "sheet":
                for field, en, key in fmt:
                    for i, row in enumerate(data[field]):
                        s = row.get(en)
                        if not isinstance(s, str) or not s.strip():
                            continue
                        self.sheet_rows += 1
                        if looks_vietnamese(s):
                            self.sheet_vi += 1
                            continue
                        if not is_translatable(s):
                            continue
                        rid = str(row.get(key, i)) if key else str(i)
                        units.append(TextUnit(file=path, key=f"sheet:{name}:{field}:{i}", source=s,
                                              context=f"{name} / {rid}"))
            else:
                terms, en = self._i2_terms(data)
                for t in terms:
                    langs = t.get("Languages", [])
                    if en < len(langs) and langs[en]:
                        units.append(TextUnit(file=path, key=f"i2:{t.get('Term')}", source=langs[en],
                                              context=t.get("Term", "")))
        return units

    def finalize(self, backup, log=lambda m: None) -> int:
        if not self.font_dirs:
            return 0
        from . import unity_ccfont, unity_tmp
        return unity_tmp.patch_game(self.font_dirs, backup, log) + unity_ccfont.patch_game(self.font_dirs, backup, log)

    def write(self, path: Path, units, translations) -> bool:
        if not UnityPy:
            return False
        env = _load(path)
        changed = False
        for kind, obj, data, name, script, fmt, codec in self._iter(env, path):
            if kind == "text":
                _, ap = FORMATS[fmt]
                new = ap(script, translations)
                if new != script:
                    out = new.encode("utf-8")
                    if codec:  # mã hóa lại đúng như game mong đợi
                        out = codec.encode(out)
                    data.m_Script = _script_like(data.m_Script, out)
                    data.save()
                    changed = True
            elif kind == "raw":
                out, last = bytearray(), 0
                for off, end, s in fmt:
                    t = translations.get(s)
                    if t and t != s:
                        out += data[last:off] + _aligned_string(t)
                        last = end
                if last:
                    obj.set_raw_data(bytes(out + data[last:]))
                    changed = True
            elif kind == "sheet":
                touched = False
                for field, en, _key in fmt:
                    for row in data[field]:
                        s = row.get(en)
                        if isinstance(s, str) and s in translations and translations[s] != s:
                            row[en] = translations[s]
                            touched = True
                if touched:
                    obj.save_typetree(data)
                    changed = True
            else:
                terms, en = self._i2_terms(data)
                touched = False
                for t in terms:
                    langs = t.get("Languages", [])
                    if en < len(langs) and langs[en] in translations:
                        langs[en] = translations[langs[en]]
                        touched = True
                if touched:
                    obj.save_typetree(data)
                    changed = True
        if changed:
            _save_env(env, path)
        return changed
