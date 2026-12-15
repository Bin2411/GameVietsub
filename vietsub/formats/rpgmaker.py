"""RPG Maker MV / MZ: dữ liệu ở data/*.json (MV: www/data)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .base import Handler, TextUnit, is_translatable, read_text, write_text

_DB_FIELDS = {
    "Actors.json": ["name", "nickname", "profile"],
    "Classes.json": ["name"],
    "Skills.json": ["name", "description", "message1", "message2"],
    "Items.json": ["name", "description"],
    "Weapons.json": ["name", "description"],
    "Armors.json": ["name", "description"],
    "Enemies.json": ["name"],
    "States.json": ["name", "message1", "message2", "message3", "message4"],
}
_SYS_LISTS = ["elements", "skillTypes", "weaponTypes", "armorTypes", "equipTypes"]


def _ok(s) -> bool:
    return isinstance(s, str) and is_translatable(s)


class _Walker:
    """Đi qua dữ liệu, gọi visit(source, context) và thay bằng giá trị trả về (nếu khác None)."""

    def __init__(self, visit):
        self.visit = visit

    def field(self, obj, key, ctx):
        v = obj.get(key) if isinstance(obj, dict) else None
        if _ok(v):
            r = self.visit(v, ctx)
            if r is not None:
                obj[key] = r

    def index(self, lst, i, ctx):
        if _ok(lst[i]):
            r = self.visit(lst[i], ctx)
            if r is not None:
                lst[i] = r

    def event_list(self, cmds):
        if not isinstance(cmds, list):
            return
        i = 0
        speaker = ""
        while i < len(cmds):
            c = cmds[i]
            code, params = c.get("code"), c.get("parameters", [])
            if code == 101:
                speaker = params[4] if len(params) > 4 and isinstance(params[4], str) else ""
                if speaker and _ok(speaker):
                    self.index(params, 4, "tên người nói")
            if code in (401, 405):
                j = i
                while j < len(cmds) and cmds[j].get("code") == code:
                    j += 1
                lines = [cmds[k]["parameters"][0] for k in range(i, j)]
                block = "\n".join(lines)
                if _ok(block):
                    ctx = f"lời thoại{(' - ' + speaker) if speaker else ''}" if code == 401 else "chữ chạy"
                    r = self.visit(block, ctx)
                    if r is not None:
                        indent = c.get("indent", 0)
                        new_cmds = [{"code": code, "indent": indent, "parameters": [ln]} for ln in r.split("\n")]
                        cmds[i:j] = new_cmds
                        j = i + len(new_cmds)
                i = j
                continue
            if code == 102 and params and isinstance(params[0], list):
                for k in range(len(params[0])):
                    self.index(params[0], k, "lựa chọn")
            elif code == 402 and len(params) > 1:
                self.index(params, 1, "lựa chọn")
            elif code in (320, 324, 325) and len(params) > 1:
                self.index(params, 1, "tên/biệt danh/tiểu sử")
            i += 1

    def walk(self, fname: str, data):
        if fname in _DB_FIELDS and isinstance(data, list):
            for obj in data:
                if isinstance(obj, dict):
                    for f in _DB_FIELDS[fname]:
                        self.field(obj, f, f"{fname[:-5]}.{f}")
            if fname == "Actors.json":
                pass
        elif fname == "System.json" and isinstance(data, dict):
            self.field(data, "gameTitle", "tên game")
            self.field(data, "currencyUnit", "đơn vị tiền")
            for key in _SYS_LISTS:
                lst = data.get(key)
                if isinstance(lst, list):
                    for k in range(len(lst)):
                        self.index(lst, k, f"System.{key}")
            terms = data.get("terms", {})
            for key in ("basic", "commands", "params"):
                lst = terms.get(key)
                if isinstance(lst, list):
                    for k in range(len(lst)):
                        if lst[k]:
                            self.index(lst, k, f"giao diện ({key})")
            msgs = terms.get("messages")
            if isinstance(msgs, dict):
                for k in list(msgs):
                    self.field(msgs, k, "thông báo hệ thống")
        elif fname == "CommonEvents.json" and isinstance(data, list):
            for ev in data:
                if isinstance(ev, dict):
                    self.event_list(ev.get("list"))
        elif fname == "Troops.json" and isinstance(data, list):
            for t in data:
                if isinstance(t, dict):
                    for pg in t.get("pages", []):
                        self.event_list(pg.get("list"))
        elif re.match(r"Map\d+\.json$", fname) and isinstance(data, dict):
            self.field(data, "displayName", "tên bản đồ")
            for ev in data.get("events", []):
                if isinstance(ev, dict):
                    for pg in ev.get("pages", []):
                        self.event_list(pg.get("list"))


class RpgMakerHandler(Handler):
    name = "rpgmaker"

    def extract(self, path: Path) -> list[TextUnit]:
        data = json.loads(read_text(path).text)
        units: list[TextUnit] = []

        def visit(src, ctx):
            kind = "long" if ctx.startswith("lời thoại") or ".description" in ctx or ".profile" in ctx else "auto"
            units.append(TextUnit(file=path, key=str(len(units)), source=src, context=ctx, kind=kind))
            return None

        _Walker(visit).walk(path.name, data)
        return units

    def write(self, path: Path, units, translations) -> bool:
        tf = read_text(path)
        data = json.loads(tf.text)
        changed = [False]

        def visit(src, ctx):
            if src in translations and translations[src] != src:
                changed[0] = True
                return translations[src]
            return None

        _Walker(visit).walk(path.name, data)
        if changed[0]:
            write_text(path, tf, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        return changed[0]


def rpgmaker_data_files(data_dir: Path) -> list[Path]:
    names = set(_DB_FIELDS) | {"System.json", "CommonEvents.json", "Troops.json"}
    out = [p for p in data_dir.glob("*.json") if p.name in names or re.match(r"Map\d+\.json$", p.name)]
    return sorted(out)
