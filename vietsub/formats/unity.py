"""Unity: TextAsset trong file .assets / bundle (qua thư viện UnityPy) và I2 Localization.

Font TextMeshPro (SDF) không thể thêm dấu tiếng Việt tự động; khi đó dùng tùy chọn "bỏ dấu".
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .. import crypto
from ..lang import language_of_name, looks_vietnamese
from .base import Handler, TextUnit
from .generic import FORMATS, guess_format

try:
    import UnityPy  # type: ignore
except ImportError:  # thư viện tùy chọn
    UnityPy = None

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


def _save_env(env, path: Path) -> None:
    from UnityPy.files import BundleFile

    f = list(env.files.values())[0]
    # Bundle giữ nguyên kiểu nén gốc; file .assets (SerializedFile) ghi thẳng.
    data = f.save(packer="original") if isinstance(f, BundleFile) else f.save()
    path.write_bytes(data)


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


class UnityAssetsHandler(Handler):
    """Mỗi TextAsset hợp lệ được xử lý bằng bộ đọc JSON/CSV/XML/PO tương ứng.
    TextAsset bị mã hóa (AES, base64...) được giải mã bằng khóa tự tìm trong code game (xem crypto.py)."""
    name = "unity-assets"

    def __init__(self):
        self.ciphers: dict[str, str] = {}   # tên TextAsset -> kiểu mã hóa đã giải ("" nếu không mã hóa)
        self.vietnamese: set[str] = set()   # TextAsset "tiếng Anh" nhưng nội dung đã là tiếng Việt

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
                    if obj.peek_name() != "I2Languages":
                        continue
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
                        units.append(TextUnit(file=path, key=f"{name}:{k}", source=s, context=c or name))
                except Exception:
                    continue
            else:
                terms, en = self._i2_terms(data)
                for t in terms:
                    langs = t.get("Languages", [])
                    if en < len(langs) and langs[en]:
                        units.append(TextUnit(file=path, key=f"i2:{t.get('Term')}", source=langs[en],
                                              context=t.get("Term", "")))
        return units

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


def unity_fonts(path: Path) -> list[dict]:
    """Liệt kê font trong file asset: TTF nhúng (Font) và TextMeshPro (TMP_FontAsset)."""
    if not UnityPy:
        return []
    out = []
    try:
        env = _load(path)
    except Exception:
        return []
    for obj in env.objects:
        try:
            if obj.type.name == "Font":
                d = obj.read()
                out.append({"name": d.m_Name, "type": "ttf", "data": bytes(d.m_FontData or b"")})
            elif obj.type.name == "MonoBehaviour":
                n = obj.peek_name()
                if n and ("SDF" in n or "TMP" in n):
                    out.append({"name": n, "type": "tmp", "data": b""})
        except Exception:
            continue
    return out
