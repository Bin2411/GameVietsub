"""Unity: TextAsset trong file .assets / bundle (qua thư viện UnityPy) và I2 Localization.

Font TextMeshPro (SDF) không thể thêm dấu tiếng Việt tự động; khi đó dùng tùy chọn "bỏ dấu".
"""
from __future__ import annotations

from pathlib import Path

from .base import Handler, TextUnit
from .generic import FORMATS, guess_format

try:
    import UnityPy  # type: ignore
except ImportError:  # thư viện tùy chọn
    UnityPy = None

_LOC_HINTS = ("loc", "lang", "text", "string", "dialog", "i18n", "translation", "english", "_en", "en_")


def available() -> bool:
    return UnityPy is not None


def _save_env(env, path: Path) -> None:
    from UnityPy.files import BundleFile

    f = list(env.files.values())[0]
    # Bundle giữ nguyên kiểu nén gốc; file .assets (SerializedFile) ghi thẳng.
    data = f.save(packer="original") if isinstance(f, BundleFile) else f.save()
    path.write_bytes(data)


class UnityAssetsHandler(Handler):
    """Mỗi TextAsset hợp lệ được xử lý bằng bộ đọc JSON/CSV/XML/PO tương ứng."""
    name = "unity-assets"

    def _iter(self, env):
        for obj in env.objects:
            tname = obj.type.name
            if tname == "TextAsset":
                try:
                    data = obj.read()
                    name = getattr(data, "m_Name", "") or ""
                    script = data.m_Script
                    if isinstance(script, bytes):
                        script = script.decode("utf-8")
                except Exception:
                    continue
                fmt = guess_format(script)
                if fmt and any(h in name.lower() for h in _LOC_HINTS):
                    yield ("text", obj, data, name, script, fmt)
            elif tname == "MonoBehaviour":
                try:
                    if obj.peek_name() != "I2Languages":
                        continue
                    tree = obj.read_typetree()
                except Exception:
                    continue
                yield ("i2", obj, tree, "I2Languages", None, None)

    @staticmethod
    def _i2_terms(tree):
        src = tree.get("mSource", tree)
        langs = [l.get("Name", "") for l in src.get("mLanguages", [])]
        en = next((i for i, n in enumerate(langs) if n.lower().startswith("english")), 0)
        return src.get("mTerms", []), en

    def extract(self, path: Path) -> list[TextUnit]:
        if not UnityPy:
            return []
        env = UnityPy.load(str(path))
        units = []
        for kind, obj, data, name, script, fmt in self._iter(env):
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
        env = UnityPy.load(str(path))
        changed = False
        for kind, obj, data, name, script, fmt in self._iter(env):
            if kind == "text":
                _, ap = FORMATS[fmt]
                new = ap(script, translations)
                if new != script:
                    data.m_Script = new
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
        env = UnityPy.load(str(path))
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
