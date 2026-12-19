"""Bảo vệ biến, thẻ định dạng, mã điều khiển... để model không dịch hay làm hỏng chúng."""
from __future__ import annotations

import re

_PATTERNS = [
    r"\\[A-Za-z]+\[[^\]\n]*\]",               # RPG Maker: \C[1] \N[2] \V[3] \I[64]
    r"\\[.|!><^{}$G]",                        # RPG Maker: \. \| \! \> \< \^ \{ \} \$ \G
    r"\{\{[^{}]*\}\}",                         # {{var}}
    r"\{[^{}\n]*\}",                           # {0} {name} {i} {/i} {w=0.5} {color=#f00}
    r"%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?[sdifuxXeEgGcp@%]",  # printf: %s %d %1$s %.2f
    r"%\d+",                                  # RPG Maker / .NET: %1 %2
    r"<[^<>\n]+>",                             # thẻ rich text / XML: <color=red> </b> <br/>
    r"\[/?[A-Za-z_][\w.=#'\"!:\-]*\]",        # [name] [b] [/b] [color=#fff] (không có dấu cách)
    r"\[\d+(?:\.\d+)?-\d+(?:\.\d+)?\]",          # mốc thời gian phụ đề: [0.24-2.33] (Northlight)
    r"\$\{?[A-Za-z_]\w*\}?",                   # $var ${var}
    r"\\[nrt]",                                # \n \t viết dạng ký tự thoát
    r"&[a-z]+;|&#\d+;",                        # thực thể HTML
]
_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS))

OPEN, CLOSE = "⟦", "⟧"


def protect(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def sub(m: re.Match) -> str:
        found.append(m.group(0))
        return f"{OPEN}{len(found) - 1}{CLOSE}"

    return _RE.sub(sub, text), found


_TOKEN = re.compile(re.escape(OPEN) + r"(\d+)" + re.escape(CLOSE))


def restore(text: str, found: list[str]) -> str | None:
    """Trả lại chuỗi gốc của các ký hiệu. None nếu bản dịch làm mất/thừa/sai ký hiệu."""
    ids = [int(m.group(1)) for m in _TOKEN.finditer(text)]
    if sorted(ids) != list(range(len(found))):
        return None
    return _TOKEN.sub(lambda m: found[int(m.group(1))], text)


def strip_vietnamese_diacritics(text: str) -> str:
    import unicodedata

    t = text.replace("đ", "d").replace("Đ", "D")
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return unicodedata.normalize("NFC", t)
