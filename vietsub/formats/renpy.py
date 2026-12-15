"""Ren'Py: sửa trực tiếp lời thoại, lựa chọn menu và chuỗi giao diện trong file .rpy.

Sau khi ghi, file .rpyc tương ứng bị xóa (đã sao lưu) để Ren'Py tự biên dịch lại.
Game chỉ phát hành .rpyc/.rpa (không có .rpy) cần giải nén bằng công cụ ngoài (unrpa, unrpyc).
"""
from __future__ import annotations

import re
from pathlib import Path

from .base import Handler, TextUnit, is_translatable, read_text, write_text

_STR = re.compile(r'"((?:[^"\\]|\\.)*)"')
_UNDERSCORE = re.compile(r'\b__?\(\s*"((?:[^"\\]|\\.)*)"\s*\)')

# Câu lệnh mang chuỗi không phải để hiển thị
_CODE_WORDS = {
    "play", "queue", "stop", "show", "scene", "hide", "image", "define", "default", "$", "python", "init",
    "jump", "call", "voice", "sound", "music", "style", "transform", "screen", "use", "window", "pause",
    "return", "if", "elif", "else", "while", "for", "at", "with", "add", "key", "timer", "imagemap",
    "hotspot", "action", "font", "background", "idle", "hover", "insensitive", "selected_idle",
    "selected_hover", "ground", "camera", "layeredimage", "attribute", "group", "translate", "old",
    "new", "label", "menu", "frame", "vbox", "hbox", "fixed", "grid", "side", "viewport", "bar",
    "vbar", "input", "imagebutton", "mousearea", "on", "renpy", "config", "gui", "build", "nvl_clear",
    "testcase", "rpy", "init_python", "pass", "outlines", "xalign", "yalign", "xpos", "ypos",
}
# Câu lệnh giao diện có chuỗi hiển thị: text "…", textbutton "…", label "…" (trong screen), tooltip "…"
_UI_WORDS = {"text", "textbutton", "tooltip"}

_SAY = re.compile(
    r'^(?P<pre>\s*(?:[A-Za-z_][\w.]*\s+(?:[\w@\-]+\s+)*?)?)"(?P<t>(?:[^"\\]|\\.)*)"'
    r'(?P<post>\s*(?:\([^)]*\))?\s*(?:with\s+\w+)?\s*(?:nointeract)?\s*(?:id\s+\w+)?\s*)$'
)
_SAY_NAMED = re.compile(r'^\s*"(?:[^"\\]|\\.)*"\s+"(?P<t>(?:[^"\\]|\\.)*)"')
_MENU = re.compile(r'^\s*"(?P<t>(?:[^"\\]|\\.)*)"\s*(?:\(.*\))?\s*(?:if\s+.+)?:\s*$')


def _unesc(s: str) -> str:
    return s.replace('\\"', '"')


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"') if "\\" not in s else re.sub(r'(?<!\\)"', '\\"', s)


def _spans(line: str):
    """(start, end, raw, kind) của các chuỗi cần dịch trên một dòng .rpy."""
    s = line.strip()
    if not s or s.startswith("#"):
        return []
    found = []
    for m in _UNDERSCORE.finditer(line):
        found.append((m.start(1), m.end(1), m.group(1), "ui"))
    first = re.match(r"[$\w]+", s)
    word = first.group(0) if first else ""
    if word in _UI_WORDS or (word == "label" and re.match(r'label\s+"', s)):
        m = _STR.search(line)
        if m and not any(a <= m.start(1) < b for a, b, _, _ in found):
            found.append((m.start(1), m.end(1), m.group(1), "ui"))
        return found
    if word in _CODE_WORDS or s.endswith(":") and not _MENU.match(line):
        return found
    m = _MENU.match(line)
    if m:
        found.append((m.start("t"), m.end("t"), m.group("t"), "menu"))
        return found
    m = _SAY_NAMED.match(line)
    if m:
        found.append((m.start("t"), m.end("t"), m.group("t"), "say"))
        return found
    m = _SAY.match(line)
    if m and not any(a <= m.start("t") < b for a, b, _, _ in found):
        who = m.group("pre").strip().split()[0] if m.group("pre").strip() else ""
        found.append((m.start("t"), m.end("t"), m.group("t"), "say:" + who))
    return found


class RenpyHandler(Handler):
    name = "renpy"

    def extract(self, path: Path) -> list[TextUnit]:
        tf = read_text(path)
        units = []
        for i, line in enumerate(tf.text.split("\n")):
            for a, b, raw, kind in _spans(line):
                src = _unesc(raw)
                if is_translatable(src):
                    ctx = f"nhân vật: {kind[4:]}" if kind.startswith("say:") and kind[4:] else kind
                    units.append(TextUnit(file=path, key=f"{i}:{a}", source=src,
                                          kind="long" if kind.startswith("say") else "auto", context=ctx))
        return units

    def write(self, path: Path, units, translations) -> bool:
        tf = read_text(path)
        lines = tf.text.split("\n")
        changed = False
        for i, line in enumerate(lines):
            spans = sorted(_spans(line), key=lambda x: -x[0])
            for a, b, raw, _ in spans:
                src = _unesc(raw)
                if src in translations:
                    line = line[:a] + _esc(translations[src]) + line[b:]
                    changed = True
            lines[i] = line
        if changed:
            write_text(path, tf, "\n".join(lines))
        return changed

    @staticmethod
    def files_to_delete_after_write(path: Path) -> list[Path]:
        rpyc = path.with_suffix(".rpyc")
        return [rpyc] if rpyc.exists() else []


def renpy_script_files(game_dir: Path) -> list[Path]:
    out = []
    for p in game_dir.rglob("*.rpy"):
        rel = p.relative_to(game_dir).parts
        if "tl" in rel or rel[0] in ("renpy", "lib", "cache", "saves"):
            continue
        out.append(p)
    return sorted(out)
