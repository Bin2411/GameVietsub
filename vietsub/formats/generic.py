"""Định dạng văn bản phổ biến: JSON, CSV/TSV, PO, XML, INI/properties.

Mỗi định dạng có hai hàm làm việc trên chuỗi (để dùng lại cho file trong gói Unity):
    extract_<fmt>(text) -> list[(key, source, context)]
    apply_<fmt>(text, translations) -> văn bản mới
translations: dict nguồn -> bản dịch (chỉ thay những chuỗi có trong dict).
"""
from __future__ import annotations

import csv
import io
import json
import re
from html import escape as xml_escape, unescape as xml_unescape
from pathlib import Path

from ..lang import VI_NOTE, language_of_name, looks_vietnamese
from .base import Handler, TextUnit, is_translatable, read_text, write_text

# ======================================================================= JSON

_SKIP_KEYS = {"id", "key", "guid", "uuid", "icon", "image", "img", "sprite", "sound", "audio", "voice",
              "path", "file", "filename", "url", "type", "class", "tag", "tags", "prefab", "font",
              "color", "colour", "anim", "animation", "event", "trigger", "script", "code", "lang",
              "language", "locale", "bgm", "se", "me", "bgs", "material", "texture", "shader", "asset"}


def _json_walk(node, path, out, parent_key=None):
    if isinstance(node, dict):
        for k, v in node.items():
            _json_walk(v, path + [k], out, k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _json_walk(v, path + [i], out, parent_key)
    elif isinstance(node, str):
        if (parent_key is None or str(parent_key).lower() not in _SKIP_KEYS) and is_translatable(node):
            out.append(("/".join(map(str, path)), node, str(parent_key or "")))


_JSTR = re.compile(r'"(?:[^"\\]|\\.)*"', re.S)


def _jsonc_tokens(text: str):
    """Duyệt JSON có thể kèm chú thích // và /* */ (JSONC, như file của Subnautica).
    Trả về các chuỗi GIÁ TRỊ: (start, end, value, path, parent_key). Ném ValueError nếu không phải JSON."""
    i, n = 0, len(text)
    stack: list = []          # mỗi tầng: [kiểu '{' hoặc '[', khóa/chỉ số hiện tại]
    out, expect_key, seen = [], False, False
    while i < n:
        c = text[i]
        if c in " \t\r\n﻿,":
            if c == "," and stack:
                top = stack[-1]
                if top[0] == "[":
                    top[1] += 1
                else:
                    expect_key = True
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i); i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise ValueError("chú thích không đóng")
            i = j + 2
        elif c == "{":
            stack.append(["{", None]); expect_key = True; seen = True; i += 1
        elif c == "[":
            stack.append(["[", 0]); expect_key = False; seen = True; i += 1
        elif c in "}]":
            if not stack:
                raise ValueError("thừa dấu đóng")
            stack.pop(); expect_key = False; i += 1
        elif c == ":":
            expect_key = False; i += 1
        elif c == '"':
            m = _JSTR.match(text, i)
            if not m:
                raise ValueError("chuỗi không đóng")
            val = json.loads(m.group(0), strict=False)  # cho phép xuống dòng thật trong chuỗi
            if expect_key and stack and stack[-1][0] == "{":
                stack[-1][1] = val
            else:
                path = [t[1] for t in stack]
                parent = next((t[1] for t in reversed(stack) if t[0] == "{"), None)
                out.append((m.start(), m.end(), val, path, parent))
            seen = True
            i = m.end()
        else:
            m = re.compile(r"-?\d[\d.eE+\-]*|true|false|null").match(text, i)
            if not m:
                raise ValueError(f"ký tự lạ ở vị trí {i}")
            i = m.end()
    if not seen or stack:
        raise ValueError("JSON không hợp lệ")
    return out


def extract_json(text: str):
    try:
        return _extract_json_strict(text)
    except ValueError:
        pass
    out = []
    for _, _, val, path, parent in _jsonc_tokens(text):
        if (parent is None or str(parent).lower() not in _SKIP_KEYS) and is_translatable(val):
            out.append(("/".join(map(str, path)), val, str(parent or "")))
    return out


def _extract_json_strict(text: str):
    out: list = []
    _json_walk(json.loads(text), [], out)
    return out


def _json_replace(node, tr, parent_key=None):
    if isinstance(node, dict):
        return {k: _json_replace(v, tr, k) for k, v in node.items()}
    if isinstance(node, list):
        return [_json_replace(v, tr, parent_key) for v in node]
    if isinstance(node, str) and node in tr and (parent_key is None or str(parent_key).lower() not in _SKIP_KEYS):
        return tr[node]
    return node


def _json_indent(text: str):
    m = re.search(r"\n([ \t]+)[\"\[{]", text)
    if not m:
        return None
    return "\t" if m.group(1).startswith("\t") else len(m.group(1))


def apply_json(text: str, tr: dict) -> str:
    try:
        parsed = json.loads(text)
    except ValueError:
        # JSONC: thay tại chỗ từng chuỗi, giữ nguyên chú thích và định dạng
        parts, last = [], 0
        for s, e, val, _, parent in _jsonc_tokens(text):
            if val in tr and (parent is None or str(parent).lower() not in _SKIP_KEYS):
                parts += [text[last:s], json.dumps(tr[val], ensure_ascii=False)]
                last = e
        return "".join(parts) + text[last:]
    data = _json_replace(parsed, tr)
    indent = _json_indent(text)
    if indent is None:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(data, ensure_ascii=False, indent=indent)


# ======================================================================= CSV / TSV

_SRC_COLS = ["en", "english", "en_us", "en-us", "en_gb", "en-gb", "eng", "source", "text", "original"]
_VI_COLS = ["vi", "vietnamese", "vi_vn", "vi-vn", "tiếng việt", "tieng viet"]


def _csv_dialect(text: str):
    sample = text[:20000]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        return csv.excel_tab if sample.count("\t") > sample.count(",") else csv.excel


def _csv_columns(rows):
    """Trả về (cột nguồn, cột đích) hoặc None."""
    if not rows:
        return None
    header = [h.strip().lower() for h in rows[0]]
    src = next((header.index(c) for c in _SRC_COLS if c in header), None)
    if src is None:  # tên cột tiếng Anh khác: "English (US)", "en-US"...
        src = next((i for i, h in enumerate(header) if language_of_name(h) == "en"), None)
    dst = next((header.index(c) for c in _VI_COLS if c in header), None)
    if src is None and len(header) == 2 and language_of_name(header[1]) not in ("other", "vi"):  # dạng key,value
        src = 1
    if src is None:
        return None
    return src, (dst if dst is not None else src)


def extract_csv(text: str):
    rows = list(csv.reader(io.StringIO(text), _csv_dialect(text)))
    cols = _csv_columns(rows)
    if not cols:
        return []
    src, _ = cols
    out = []
    for r, row in enumerate(rows[1:], start=1):
        if src < len(row) and is_translatable(row[src]):
            out.append((f"{r}:{src}", row[src], row[0] if row and src != 0 else ""))
    return out


def apply_csv(text: str, tr: dict) -> str:
    dialect = _csv_dialect(text)
    rows = list(csv.reader(io.StringIO(text), dialect))
    cols = _csv_columns(rows)
    if not cols:
        return text
    src, dst = cols
    for row in rows[1:]:
        if src < len(row) and row[src] in tr:
            while len(row) <= dst:
                row.append("")
            row[dst] = tr[row[src]]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=dialect.delimiter, quotechar=getattr(dialect, "quotechar", '"') or '"',
                   lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerows(rows)
    return buf.getvalue()


# ======================================================================= PO (gettext)

_PO_ESC = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "r": "\r"}


def _po_unq(lines):
    s = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', "\n".join(lines)))
    return re.sub(r"\\(.)", lambda m: _PO_ESC.get(m.group(1), m.group(1)), s)


def _po_q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def _po_blocks(text):
    return text.split("\n\n")


def _po_parse_block(block):
    fields: dict[str, list[str]] = {}
    cur = None
    for line in block.split("\n"):
        m = re.match(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)\s+(".*")\s*$', line)
        if m:
            cur = m.group(1)
            fields[cur] = [m.group(2)]
        elif cur and line.startswith('"'):
            fields[cur].append(line)
        else:
            cur = None
    return fields


def _po_sources(f):
    """(nguồn số ít, nguồn số nhiều hoặc None) của một mục PO."""
    mid = _po_unq(f["msgid"])
    cur = _po_unq(f.get("msgstr", f.get("msgstr[0]", ['""'])))
    pl = None
    if "msgid_plural" in f:
        pl = _po_unq(f.get("msgstr[1]", ['""'])) or _po_unq(f["msgid_plural"])
    return (cur or mid), pl


def extract_po(text: str):
    out = []
    for i, block in enumerate(_po_blocks(text)):
        f = _po_parse_block(block)
        if "msgid" not in f or not _po_unq(f["msgid"]):
            continue  # mục header
        src, pl = _po_sources(f)
        if is_translatable(src):
            out.append((f"{i}", src, _po_unq(f.get("msgctxt", ['""']))))
        if pl and is_translatable(pl):
            out.append((f"{i}p", pl, ""))
    return out


def apply_po(text: str, tr: dict) -> str:
    blocks = _po_blocks(text)
    for i, block in enumerate(blocks):
        f = _po_parse_block(block)
        if "msgid" not in f or not _po_unq(f["msgid"]):
            continue
        src, pl = _po_sources(f)
        if src not in tr and (pl is None or pl not in tr):
            continue
        out, inserted, in_str = [], False, False
        for line in block.split("\n"):
            m = re.match(r'^msgstr(?:\[(\d+)\])?\s+".*"\s*$', line)
            if m:
                in_str = True
                if not inserted:
                    inserted = True
                    for name in [k for k in f if k.startswith("msgstr")]:
                        n = int(re.sub(r"\D", "", name) or 0)
                        old = _po_unq(f[name])
                        if n == 0:
                            val = tr.get(src, old)
                        else:
                            val = tr.get(pl, old) if pl else old
                        out.append(f"{name} {_po_q(val)}")
                continue
            if in_str and line.startswith('"'):
                continue
            in_str = False
            out.append(line)
        blocks[i] = "\n".join(out)
    return "\n\n".join(blocks)


# ======================================================================= XML

_XML_TEXT = re.compile(r">([^<>]+)<")
_XML_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_XML_ATTR = re.compile(r'\b(text|label|title|desc|description|tooltip|caption|message|content)\s*=\s*"([^"]*)"', re.I)


_XML_ELEM = re.compile(r"<([A-Za-z_][\w.\-]*)(\s[^<>]*)?>([^<]*)</\1\s*>")


def _xml_lang_tags(text: str) -> dict[str, str] | None:
    """Nếu file XML chia mỗi ngôn ngữ một thẻ (<ENGLISH>..</ENGLISH><FRENCH>..), trả về {thẻ: 'en'|'vi'|'other'}."""
    tags = {}
    for m in _XML_ELEM.finditer(text[:400000]):
        tag = m.group(1)
        if tag not in tags:
            tags[tag] = language_of_name(tag)
    langs = {t: l for t, l in tags.items() if l}
    if sum(1 for l in langs.values() if l in ("other", "vi")) >= 2 and "en" in langs.values():
        return langs
    return None


def xml_has_vietnamese(text: str) -> bool:
    langs = _xml_lang_tags(text)
    return bool(langs) and "vi" in langs.values()


def extract_xml(text: str):
    if "urn:schemas-microsoft-com:office:spreadsheet" in text[:3000]:
        return []  # bảng Excel XML nhiều cột ngôn ngữ lẫn lộn: không đoán được cột tiếng Anh
    langs = _xml_lang_tags(text)
    if langs:  # file nhiều ngôn ngữ: chỉ lấy thẻ tiếng Anh
        out = []
        for m in _XML_ELEM.finditer(text):
            if langs.get(m.group(1)) == "en":
                s = xml_unescape(m.group(3)).strip()
                if s and is_translatable(s):
                    out.append((f"e{m.start()}", s, m.group(1)))
        return out
    out = []
    for m in _XML_TEXT.finditer(text):
        raw = m.group(1)
        if raw.strip() and is_translatable(xml_unescape(raw)):
            out.append((f"t{m.start()}", xml_unescape(raw).strip(), ""))
    for m in _XML_CDATA.finditer(text):
        if is_translatable(m.group(1)):
            out.append((f"c{m.start()}", m.group(1).strip(), ""))
    for m in _XML_ATTR.finditer(text):
        v = xml_unescape(m.group(2))
        if is_translatable(v):
            out.append((f"a{m.start()}", v, m.group(1)))
    return out


def apply_xml(text: str, tr: dict) -> str:
    langs = _xml_lang_tags(text)
    if langs:
        def e_sub(m):
            raw = m.group(3)
            s = xml_unescape(raw).strip()
            if langs.get(m.group(1)) != "en" or s not in tr:
                return m.group(0)
            lead, trail = raw[: len(raw) - len(raw.lstrip())], raw[len(raw.rstrip()):]
            return (f"<{m.group(1)}{m.group(2) or ''}>{lead}{xml_escape(tr[s], quote=False)}{trail}"
                    f"</{m.group(1)}>")
        return _XML_ELEM.sub(e_sub, text)

    def t_sub(m):
        raw = m.group(1)
        s = xml_unescape(raw).strip()
        if s in tr and raw.strip():
            lead = raw[: len(raw) - len(raw.lstrip())]
            trail = raw[len(raw.rstrip()):]
            return ">" + lead + xml_escape(tr[s], quote=False) + trail + "<"
        return m.group(0)

    def c_sub(m):
        s = m.group(1).strip()
        return f"<![CDATA[{tr[s]}]]>" if s in tr else m.group(0)

    def a_sub(m):
        v = xml_unescape(m.group(2))
        return f'{m.group(1)}="{xml_escape(tr[v], quote=True)}"' if v in tr else m.group(0)

    text = _XML_CDATA.sub(c_sub, text)
    text = _XML_TEXT.sub(t_sub, text)
    return _XML_ATTR.sub(a_sub, text)


# ======================================================================= INI / properties / key=value

_KV = re.compile(r"^(\s*[^;#\[\s][^=:]*?\s*[=:]\s*)(.*?)\s*$")


def extract_ini(text: str):
    out = []
    for i, line in enumerate(text.split("\n")):
        m = _KV.match(line)
        if m:
            val = m.group(2)
            q = len(val) >= 2 and val[0] == val[-1] == '"'
            if q:
                val = val[1:-1]
            if is_translatable(val):
                out.append((str(i), val, m.group(1).strip(" =:")))
    return out


def apply_ini(text: str, tr: dict) -> str:
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = _KV.match(line)
        if not m:
            continue
        val = m.group(2)
        q = len(val) >= 2 and val[0] == val[-1] == '"'
        core = val[1:-1] if q else val
        if core in tr:
            new = tr[core].replace("\n", "\\n")
            lines[i] = m.group(1) + (f'"{new}"' if q else new)
    return "\n".join(lines)


# ======================================================================= SJSON (Supergiant: Hades, Hades II...)
# Dạng `Khóa = "giá trị"`, có chú thích /* */ và //, mảng/đối tượng không cần dấu phẩy.

_SJ_TOKEN = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\]|\\.)*"|([A-Za-z_$][\w$.]*)\s*=', re.S)
_SJ_TEXT_KEYS = re.compile(r"(name|description|text|title|hint|tooltip|line|subtitle|label|message|flavor|"
                           r"caption|prompt|quote|lore|summary|detail|header|body)", re.I)
_SJ_ID_KEYS = re.compile(r"^(id|inheritfrom|speaker|event|lang|icon|sound|key|portrait|emote|cue)$", re.I)


def _sjson_strings(text: str):
    key = None
    for m in _SJ_TOKEN.finditer(text):
        tok = m.group(0)
        if m.group(1):
            key = m.group(1)
        elif tok.startswith('"'):
            if key and _SJ_TEXT_KEYS.search(key) and not _SJ_ID_KEYS.match(key):
                yield m.start(), m.end(), json.loads(tok, strict=False), key
            key = None


def extract_sjson(text: str):
    return [(f"{s}", v, k) for s, _, v, k in _sjson_strings(text) if is_translatable(v)]


def apply_sjson(text: str, tr: dict) -> str:
    parts, last = [], 0
    for s, e, v, _ in _sjson_strings(text):
        if v in tr:
            parts += [text[last:s], json.dumps(tr[v], ensure_ascii=False)]
            last = e
    return "".join(parts) + text[last:]


# ======================================================================= Handler cho file trên đĩa

FORMATS = {
    ".json": (extract_json, apply_json),
    ".csv": (extract_csv, apply_csv),
    ".tsv": (extract_csv, apply_csv),
    ".po": (extract_po, apply_po),
    ".xml": (extract_xml, apply_xml),
    ".ini": (extract_ini, apply_ini),
    ".properties": (extract_ini, apply_ini),
    ".cfg": (extract_ini, apply_ini),
    ".lang": (extract_ini, apply_ini),
    ".sjson": (extract_sjson, apply_sjson),
}


def guess_format(text: str) -> str | None:
    """Đoán định dạng của một chuỗi (dùng cho TextAsset của Unity)."""
    t = text.lstrip("\ufeff \r\n\t")
    if t[:1] in "{[":
        try:
            json.loads(text)
            return ".json"
        except ValueError:
            try:
                _jsonc_tokens(text)
                return ".json"
            except ValueError:
                pass
    if t.startswith("<"):
        return ".xml"
    if 'msgid "' in text and 'msgstr "' in text:
        return ".po"
    first = t.split("\n", 1)[0].lower()
    if ("," in first or "\t" in first or ";" in first) and any(c in re.split(r"[,\t;]", first) for c in _SRC_COLS):
        return ".csv"
    return None


class GenericHandler(Handler):
    name = "generic"

    def __init__(self, ext: str | None = None):
        self.ext = ext

    def _fmt(self, path: Path):
        return FORMATS[(self.ext or path.suffix).lower()]

    notes: list[str] = []

    def extract(self, path: Path) -> list[TextUnit]:
        tf = read_text(path)
        if looks_vietnamese(tf.text):
            self.notes = [VI_NOTE]
        ex, _ = self._fmt(path)
        try:
            items = ex(tf.text)
        except (ValueError, csv.Error):
            return []
        return [TextUnit(file=path, key=k, source=s, context=c) for k, s, c in items]

    def write(self, path: Path, units, translations) -> bool:
        tf = read_text(path)
        _, ap = self._fmt(path)
        new = ap(tf.text, translations)
        if new != tf.text:
            write_text(path, tf, new)
            return True
        return False
