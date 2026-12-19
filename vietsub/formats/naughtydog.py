"""Naughty Dog (The Last of Us Part I...): gói `build/pc/main/*.psarc`, chữ ở `text2/eng.{common,subtitles,
subtitles-systemic}`, font ở `fonts/*.ttf|otf` (xem psarc.py).

Ghi: bảng chữ tiếng Anh dựng lại; font Latin thiếu chữ Việt được thêm chữ (ttf_vi). Gói không còn chỗ trong mục lục
nên dải khối được mượn của bảng chữ ngôn ngữ có dung lượng lớn nhất (thường là tiếng Thái): bảng chữ đó trỏ về dữ liệu
tiếng Anh gốc. Khôi phục: chép lại mục lục ở đầu gói và cắt phần nối thêm.
"""
from __future__ import annotations

from pathlib import Path

from . import psarc as ps
from .base import Handler, TextUnit, is_translatable

TYPES = ("common", "subtitles", "subtitles-systemic")


def main_dir(root: Path) -> Path | None:
    d = Path(root) / "build" / "pc" / "main"
    return d if d.is_dir() and any(d.glob("*.psarc")) else None


def text_archive(root: Path) -> ps.Psarc | None:
    d = main_dir(root)
    dll = ps.oodle_dll(root)
    if not d:
        return None
    oo = ps.Oodle(dll) if dll else None
    for p in sorted(d.glob("*.psarc"), key=lambda p: p.stat().st_size, reverse=True):
        try:
            a = ps.Psarc(p, oo)
        except (OSError, ValueError):
            continue
        if f"text2/eng.{TYPES[0]}" in a.byname:
            return a
    return None


def victim_language(a: ps.Psarc) -> str | None:
    sizes: dict[str, int] = {}
    for n, e in a.byname.items():
        if n.startswith("text2/") and "." in n:
            lang, t = n[6:].split(".", 1)
            if t in TYPES and lang != "eng":
                sizes[lang] = sizes.get(lang, 0) + e.size
    full = [l for l in sizes if all(f"text2/{l}.{t}" in a.byname for t in TYPES)]
    return max(full, key=lambda l: sizes[l]) if full else None


class NaughtyDogHandler(Handler):
    name = "naughtydog"
    manages_backup = True

    def __init__(self, root: Path):
        self.root = Path(root)
        self.pending: dict[str, bytes] = {}

    def _arch(self, path: Path) -> ps.Psarc:
        dll = ps.oodle_dll(self.root)
        return ps.Psarc(path, ps.Oodle(dll) if dll else None)

    def extract(self, path: Path) -> list[TextUnit]:
        a = self._arch(path)
        out = []
        for t in TYPES:
            e = a.byname.get(f"text2/eng.{t}")
            if not e:
                continue
            for h, s in ps.parse_text(a.read(e)):
                if s.strip() and is_translatable(s):
                    out.append(TextUnit(Path(path), f"{t}:{h:x}", s, kind="long" if "subtitles" in t else "auto"))
        return out

    def write(self, path: Path, units, translations) -> bool:
        a = self._arch(path)
        changed = False
        for t in TYPES:
            name = f"text2/eng.{t}"
            e = a.byname.get(name)
            if not e:
                continue
            raw = a.read(e)
            items = ps.parse_text(raw)
            new = [(h, translations.get(s, s)) for h, s in items]
            if new != items:
                self.pending[name] = ps.build_text(new, ps.first_string(raw))
                changed = True
        self._path = Path(path)
        return changed

    def finalize(self, backup, log=lambda m: None) -> int:
        path = getattr(self, "_path", None)
        if not path:
            return 0
        from . import ttf_vi
        a = self._arch(path)
        files = dict(self.pending)
        fonts = [n for n in a.byname if n.startswith("fonts/") and n.lower().endswith((".ttf", ".otf"))
                 and not any(k in n.lower() for k in ("debug", "devonly"))]
        for n in sorted(fonts, key=lambda n: a.byname[n].size):      # font nhỏ trước: đủ chỗ cho nhiều font hơn
            try:
                data = a.read(a.byname[n])
                if not ttf_vi.is_latin_text_font(data):
                    continue
                new, added, failed = ttf_vi.add_vietnamese(data)
            except Exception:
                continue
            if added:
                files[n] = new
                log(f"Font {n[6:]}: thêm {len(added)} chữ tiếng Việt")
        lang = victim_language(a)
        if not lang:
            log("Không tìm được chỗ trống trong gói để ghi bản dịch.")
            return 0
        donors = [(f"text2/{lang}.{t}", f"text2/eng.{t}") for t in TYPES]
        done = a.patch(files, donors, backup, log)
        if done:
            log(f"Đã ghi {len(done)} file vào {path.name}; bảng chữ '{lang}' tạm hiện tiếng Anh (gói không còn chỗ "
                "trống). Khôi phục bản gốc sẽ trả lại như cũ.")
        self.pending.clear()
        return len(done)
