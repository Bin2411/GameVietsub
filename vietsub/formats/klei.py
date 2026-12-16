"""Klei (Don't Starve Together): câu tiếng Anh có sẵn dạng PO template trong data/databundles/scripts.zip
(scripts/languages/strings.pot). Bản dịch ghi thành mod ngôn ngữ chỉ chạy ở máy người chơi (client-only):
mods/GameVietsub/ gồm vietnamese.po + modinfo.lua + modmain.lua (LoadPOFile). Bật mod trong menu Mods của game.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from .base import Handler, TextUnit
from .generic import FORMATS

POT = "scripts/languages/strings.pot"

MODINFO = '''name = "GameVietsub - Tiếng Việt"
description = "Bản dịch tiếng Việt tạo bởi GameVietsub."
author = "GameVietsub"
version = "1.0"
api_version = 10
dst_compatible = true
client_only_mod = true
all_clients_require_mod = false
priority = 2000
'''

MODMAIN = '''LoadPOFile("vietnamese.po", "vi")
'''


def dst_pot(root: Path) -> str | None:
    z = root / "data" / "databundles" / "scripts.zip"
    try:
        with zipfile.ZipFile(z) as f:
            return f.read(POT).decode("utf-8-sig").replace("\r\n", "\n")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


class KleiPoHandler(Handler):
    """Đích là mods/GameVietsub/vietnamese.po; nguồn là strings.pot trong scripts.zip."""
    name = "klei-po"

    def __init__(self, root: Path):
        self.root = root

    def extract(self, path: Path) -> list[TextUnit]:
        pot = dst_pot(self.root)
        if not pot:
            return []
        ex, _ = FORMATS[".po"]
        return [TextUnit(file=path, key=k, source=s, context=c) for k, s, c in ex(pot)]

    def write(self, path: Path, units, translations) -> bool:
        pot = dst_pot(self.root)
        if not pot:
            return False
        _, ap = FORMATS[".po"]
        new = ap(pot, translations)
        if new == pot:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8")
        (path.parent / "modinfo.lua").write_text(MODINFO, encoding="utf-8")
        (path.parent / "modmain.lua").write_text(MODMAIN, encoding="utf-8")
        return True
