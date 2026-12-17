"""Unreal Engine: chữ nằm thẳng trong asset (DataTable, StringTable, Blueprint...) thay vì trong file .locres.

Mỗi chữ hiển thị là một FText gồm (namespace, key, câu gốc). Bộ quét đọc chuỗi byte của file .uexp/.uasset
và tìm mẫu FText kiểu "Base": [cờ int32][kiểu lịch sử = 0][FString namespace][FString key][FString câu gốc].

Ghi: không sửa asset (kích thước asset bị ràng buộc bởi header), mà tạo file Game.locres cho văn hóa "en"
chứa (namespace, key) -> bản dịch. Unreal tự thay chữ khi mã băm của câu gốc khớp (CRC32 theo ký tự 4 byte).
"""
from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
_ASSET_HINT = re.compile(r"(text|dialog|string|message|subtitle|talk|quest|item|mission|tutorial|tips|help|"
                         r"localiz|l10n|name|desc|lore|book|note|journal|codex|menu|ui)", re.I)
_ASSET_SKIP = re.compile(r"(texture|/textures?/|material|/fx/|/vfx/|/sound|/audio|/anim|mesh|/maps?/|"
                         r"/_?test|/developers/|/engine/)", re.I)
_LANG_DIR = re.compile(r"/l10n/([a-z]{2}(?:-[a-z]{2,4})?)/", re.I)


def source_hash(s: str) -> int:
    """FCrc::StrCrc32 của Unreal: CRC32 chuẩn, mỗi ký tự TCHAR (UTF-16) tính như 4 byte."""
    u = s.encode("utf-16-le")
    return zlib.crc32(b"".join(u[i:i + 2] + b"\0\0" for i in range(0, len(u), 2)))


def _fstr(b: bytes, i: int, max_len: int = 4096) -> tuple[str, int] | None:
    if i + 4 > len(b):
        return None
    (n,) = struct.unpack_from("<i", b, i)
    if n == 0:
        return "", i + 4
    if 0 < n <= max_len:
        end = i + 4 + n
        if end > len(b) or b[end - 1] != 0:
            return None
        raw = b[i + 4:end - 1]
        if b"\0" in raw:
            return None
        try:
            return raw.decode("utf-8"), end
        except UnicodeDecodeError:
            return None
    if -max_len <= n < 0:
        end = i + 4 - n * 2
        if end > len(b) or b[end - 2:end] != b"\0\0":
            return None
        try:
            s = b[i + 4:end - 2].decode("utf-16-le")
        except UnicodeDecodeError:
            return None
        return (s, end) if "\0" not in s else None
    return None


_START = re.compile(rb"(?=\x00(?:[\x00-\xff][\x00-\x0f]\x00\x00|[\x00-\xff][\xf0-\xff]\xff\xff))")
_PRINTABLE = re.compile(r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]*$")
_KEYLIKE = re.compile(r"^[\w.\-:/ \[\]{}()#@$|+]+$")


def _triple(data: bytes, i: int):
    ns = _fstr(data, i, 256)
    if not ns or (ns[0] and not _KEYLIKE.match(ns[0])):
        return None
    key = _fstr(data, ns[1], 256)
    if not key or not key[0] or not _KEYLIKE.match(key[0]):
        return None
    src = _fstr(data, key[1])
    if not src or not src[0].strip() or not _PRINTABLE.match(src[0]):
        return None
    return ns[0], key[0], src[0], src[1]


def scan_ftexts(data: bytes) -> list[tuple[str, str, str]]:
    """[(namespace, key, câu gốc)] của các FText "Base" trong một asset."""
    out = []
    pos = 0
    for m in _START.finditer(data):
        i = m.start()
        if i < pos or i < 4:
            continue
        t = _triple(data, i + 1)
        if not t:
            continue
        if t[0] == "":                  # "namespace rỗng" có thể chỉ là 4 byte 0 đứng trước FText thật
            later = _triple(data, i + 5) if data[i + 4] == 0 else None
            if later:
                t = later
        out.append(t[:3])
        pos = t[3]
    return out


_NONLATIN = re.compile(r"[\u0400-\u04ff\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_ASCIIISH = re.compile(r"^[\x20-\x7e\n\r\t\u2018\u2019\u201c\u201d\u2026\u2013\u2014\u2160-\u217f\u00a0]*$")
_IDENT = re.compile(r"^[A-Za-z0-9_.\-]+$")
_KEYLIKE = re.compile(r"^(?=.*[_\d])[A-Za-z0-9_.\-]+$")
_NEG = re.compile(rb"[\x80-\xff]\xff\xff\xff")
_LANG = re.compile(r"^[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,4})?$")


def _all_fstrings(data: bytes, max_len: int = 4096) -> dict[int, tuple[str, int]]:
    """Mọi vị trí có thể là FString (không rỗng, kết thúc bằng null, giải mã được, không ký tự điều khiển)."""
    out = {}
    n = len(data)
    unpack = struct.unpack_from
    for i in range(0, n - 5):
        (ln,) = unpack("<i", data, i)
        if ln == 0 or ln > max_len or ln < -max_len:
            continue
        r = _fstr(data, i, max_len)
        if r and r[0] and r[0].isprintable() or (r and r[0] and "\n" in r[0]):
            out[i] = r
    return out


def scan_lang_rows(data: bytes) -> list[tuple[int, str, str]]:
    """Asset tự làm bản địa hóa: mỗi câu là một dãy FString liền nhau, mỗi ngôn ngữ một ô (ja, en, zh, ko, ...).
    Trả [(vị trí ô tiếng Anh, khóa gần nhất, câu tiếng Anh)]."""
    if len(_NEG.findall(data)) < 8:
        return []
    fs = _all_fstrings(data)
    ends = {r[1] for r in fs.values()}
    rows = []
    lang_col = None
    for start in sorted(fs):
        if start in ends:
            continue                                   # không phải đầu dãy
        run, p = [], start
        while p in fs:
            run.append((p, fs[p][0]))
            p = fs[p][1]
        codes = [t for _, t in run]
        if lang_col is None and len(codes) >= 3 and all(_LANG.match(t) for t in codes):
            low = [c.lower().replace("_", "-") for c in codes]
            for want in ("en", "en-us", "en-gb"):
                if want in low:
                    lang_col = low.index(want)         # bảng tự khai báo thứ tự ngôn ngữ: lấy đúng cột en
                    break
            continue
        key = ""
        while run and _KEYLIKE.match(run[0][1]):
            key = run.pop(0)[1]                        # khóa dính liền ngay trước dãy
        nonlatin = sum(1 for _, t in run if _NONLATIN.search(t))
        if not (len(run) >= 8 and nonlatin >= 1 or len(run) >= 5 and nonlatin >= 3):
            continue
        if not key:
            for q in range(run[0][0] - 1, max(0, run[0][0] - 48), -1):
                r = fs.get(q)
                if r and _IDENT.match(r[0]) and r[1] <= run[0][0]:
                    key = r[0]
                    break
        rows.append((key, run))
    # cột tiếng Anh: theo danh sách mã ngôn ngữ của bảng nếu có; không thì vị trí hay gặp nhất của ô đầu tiên là
    # câu Latin thật (không phải mã) trong dãy – cách đoán này sai khi chữ tiếng Anh không có dấu cách (tên riêng)
    tally: dict[int, int] = {}
    for _, run in rows:
        for idx, (_, t) in enumerate(run):
            if _ASCIIISH.match(t) and " " in t.strip() and any(c.isalpha() for c in t):
                tally[idx] = tally.get(idx, 0) + 1
                break
    if lang_col is not None:
        col = lang_col
    elif not tally:
        return []
    else:
        col = max(tally, key=tally.get)
    out = []
    for key, run in rows:
        if col < len(run):
            o, t = run[col]
            if any(c.isalpha() for c in t) and not _NONLATIN.search(t):
                out.append((o, key, t))
    return out


def plausible_ftext(ns: str, key: str) -> bool:
    return bool(_IDENT.match(key)) and (ns == "" or bool(re.match(r"^[\w.\- /]+$", ns)))


@dataclass
class AssetSource:
    pak: Path
    entry: object
    info: object


def pick_text_assets(entries, limit: int = 3000, ext: str = ".uexp") -> list:
    """Chọn file .uexp có thể chứa chữ: ưu tiên bản tiếng Anh trong L10N/en, bỏ bản của ngôn ngữ khác."""
    by_path = {e.path: e for e in entries}
    en_rel = set()
    for p in by_path:
        m = _LANG_DIR.search(p)
        if m and m.group(1).lower() in ("en", "en-us"):
            en_rel.add(p[:m.start()] + "/" + p[m.end():])
    picked = []
    for p, e in by_path.items():
        low = p.lower()
        if not low.endswith(ext) or _ASSET_SKIP.search(low) or not _ASSET_HINT.search(low.rsplit("/", 1)[-1]):
            continue
        m = _LANG_DIR.search(p)
        if m and m.group(1).lower() not in ("en", "en-us"):
            continue                                       # bản của ngôn ngữ khác
        if not m and p in en_rel:
            continue                                       # đã có bản tiếng Anh riêng trong L10N/en
        if getattr(e, "uncompressed", 0) > 40e6:
            continue
        picked.append(e)
        if len(picked) >= limit:
            break
    return picked


def is_english(s: str) -> bool:
    return not _CJK.search(s)


def locres_path(asset_path: str) -> str:
    """../../../Pal/Content/... -> ../../../Pal/Content/Localization/Game/en/Game.locres"""
    low = asset_path.replace("\\", "/")
    i = low.lower().find("/content/")
    base = low[:i + len("/content/")] if i >= 0 else "../../../Game/Content/"
    return base + "Localization/Game/en/Game.locres"
