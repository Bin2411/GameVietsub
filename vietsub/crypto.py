"""Giải mã file chữ bị mã hóa, tự tìm khóa trong chính code của game.

Nhiều game (vd. Hollow Knight, Silksong) mã hóa file chữ bằng AES rồi base64. Khóa luôn phải nằm trong
code của game để game tự đọc được, nên app:
  1. gom các chuỗi có độ dài khóa AES (16/24/32 byte) trong code game:
     - Unity Mono: heap #US của các DLL trong <Game>_Data/Managed
     - Unity IL2CPP: bảng chuỗi của <Game>_Data/il2cpp_data/Metadata/global-metadata.dat
  2. thử từng khóa (AES-ECB, AES-CBC) lên file chữ; khóa nào cho ra văn bản đọc được thì dùng.
Ghi ngược lại bằng đúng khóa và kiểu mã hóa đó, nên game đọc được bản dịch như file gốc.
"""
from __future__ import annotations

import base64
import re
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

try:
    from Crypto.Cipher import AES  # pycryptodome
except ImportError:  # thư viện tùy chọn
    AES = None

KEY_LENGTHS = (16, 24, 32)
_B64 = re.compile(rb"^[A-Za-z0-9+/\r\n]+={0,2}\s*$")
_SKIP_DLL = ("System", "Unity", "mscorlib", "Mono.", "netstandard", "Microsoft.", "Newtonsoft", "DOTween",
             "Rewired", "Steamworks", "com.rlabrecque", "Facepunch", "FMOD", "Wwise", "AK.", "Sirenix")


def available() -> bool:
    return AES is not None


# ------------------------------------------------------------------ đọc chuỗi trong code game

def dotnet_user_strings(dll: bytes) -> list[str]:
    """Chuỗi hằng (heap #US, UTF-16) trong một assembly .NET."""
    i = dll.find(b"BSJB")
    if i < 0:
        return []
    try:
        ver_len = struct.unpack_from("<I", dll, i + 12)[0]
        p = i + 16 + ver_len + 2
        n = struct.unpack_from("<H", dll, p)[0]
        p += 2
        for _ in range(n):
            off, size = struct.unpack_from("<II", dll, p)
            p += 8
            end = dll.index(b"\0", p)
            name = dll[p:end]
            p = (end + 4) & ~3
            if name == b"#US":
                return _parse_us_heap(dll[i + off:i + off + size])
    except (struct.error, ValueError, IndexError):
        pass
    return []


def _parse_us_heap(heap: bytes) -> list[str]:
    out, q = [], 1
    while q < len(heap):
        b = heap[q]
        if b & 0x80 == 0:
            ln, q = b, q + 1
        elif b & 0xC0 == 0x80:
            ln, q = ((b & 0x3F) << 8) | heap[q + 1], q + 2
        else:
            ln, q = ((b & 0x1F) << 24) | (heap[q + 1] << 16) | (heap[q + 2] << 8) | heap[q + 3], q + 4
        if ln:
            out.append(heap[q:q + ln - 1].decode("utf-16-le", "ignore"))
            q += ln
    return out


def il2cpp_literals(meta: bytes) -> list[str]:
    """Chuỗi hằng trong global-metadata.dat của Unity IL2CPP."""
    if len(meta) < 24 or struct.unpack_from("<I", meta, 0)[0] != 0xFAB11BAF:
        return []
    lit_off, lit_size, data_off, data_size = struct.unpack_from("<iiii", meta, 8)
    out = []
    if 0 < lit_off < len(meta) and 0 < data_off < len(meta):
        for k in range(lit_off, min(lit_off + lit_size, len(meta)) - 7, 8):
            ln, idx = struct.unpack_from("<Ii", meta, k)
            if 0 < ln <= 4096 and 0 <= idx and data_off + idx + ln <= len(meta):
                out.append(meta[data_off + idx:data_off + idx + ln].decode("utf-8", "ignore"))
    return out


@lru_cache(maxsize=None)
def candidate_keys(data_dir: Path) -> tuple[bytes, ...]:
    """Các chuỗi trong code game có thể là khóa AES."""
    strings: list[str] = []
    managed = data_dir / "Managed"
    if managed.is_dir():
        for dll in managed.glob("*.dll"):
            if dll.name.startswith(_SKIP_DLL) or dll.stat().st_size > 80e6:
                continue
            try:
                strings += dotnet_user_strings(dll.read_bytes())
            except OSError:
                continue
    meta = data_dir / "il2cpp_data" / "Metadata" / "global-metadata.dat"
    if meta.is_file():
        try:
            strings += il2cpp_literals(meta.read_bytes())
        except OSError:
            pass
    keys = []
    seen = set()
    for s in strings:
        b = s.encode("utf-8", "ignore")
        if len(b) in KEY_LENGTHS and b not in seen and " " not in s:
            seen.add(b)
            keys.append(b)
    return tuple(keys)


# ------------------------------------------------------------------ bộ giải mã

def _printable(b: bytes) -> bool:
    if b.startswith(b"\xef\xbb\xbf"):
        b = b[3:]
    if not b:
        return False
    bad = sum(1 for c in b if c < 9 or 13 < c < 32 or c == 127)
    return bad == 0


def _unpad(b: bytes) -> bytes | None:
    if not b:
        return None
    n = b[-1]
    if 1 <= n <= 16 and b[-n:] == bytes([n]) * n:
        return b[:-n]
    return None


def _pad(b: bytes) -> bytes:
    n = 16 - len(b) % 16
    return b + bytes([n]) * n


@dataclass(frozen=True)
class AesTextCodec:
    key: bytes
    mode: str           # "ecb" | "cbc"
    iv: bytes = b""
    b64: bool = True    # dữ liệu là base64 của bản mã

    def _cipher(self):
        return AES.new(self.key, AES.MODE_ECB) if self.mode == "ecb" else AES.new(self.key, AES.MODE_CBC, self.iv)

    def decode(self, blob: bytes) -> bytes:
        raw = base64.b64decode(blob) if self.b64 else blob
        out = _unpad(self._cipher().decrypt(raw))
        if out is None:
            raise ValueError("sai khóa hoặc dữ liệu hỏng")
        return out

    def encode(self, plain: bytes) -> bytes:
        raw = self._cipher().encrypt(_pad(plain))
        return base64.b64encode(raw) if self.b64 else raw

    def describe(self) -> str:
        return f"AES-{len(self.key) * 8}-{self.mode.upper()}{' + base64' if self.b64 else ''}"


def _raw(blob: bytes) -> tuple[bytes, bool] | None:
    s = blob.strip()
    if len(s) >= 24 and _B64.match(s[:4096]):
        try:
            raw = base64.b64decode(s, validate=False)
            if len(raw) % 16 == 0:
                return raw, True
        except ValueError:
            pass
    if len(blob) >= 16 and len(blob) % 16 == 0:
        return blob, False
    return None


def _try_key(key: bytes, raw: bytes, b64: bool, ivs: list[bytes]) -> AesTextCodec | None:
    ecb = AES.new(key, AES.MODE_ECB)
    head = ecb.decrypt(raw[:48])
    if _printable(head[:32]):
        c = AesTextCodec(key, "ecb", b"", b64)
        return c if _check(c, raw, b64) else None
    if len(raw) >= 48:  # CBC: khối 2-3 = D(c) xor khối trước, không cần IV
        b2 = bytes(x ^ y for x, y in zip(head[16:48], raw[0:32]))
        if _printable(b2):
            for iv in ivs:
                first = bytes(x ^ y for x, y in zip(head[:16], iv))
                if _printable(first):
                    c = AesTextCodec(key, "cbc", iv, b64)
                    if _check(c, raw, b64):
                        return c
    return None


def _check(c: AesTextCodec, raw: bytes, b64: bool) -> bool:
    try:
        plain = c.decode(base64.b64encode(raw) if b64 else raw)
        plain.decode("utf-8")
        return _printable(plain[:2000])
    except (ValueError, UnicodeDecodeError):
        return False


_found: dict[Path, AesTextCodec] = {}


def find_codec(data_dir: Path, blob: bytes) -> AesTextCodec | None:
    """Tìm cách giải mã cho một khối dữ liệu chữ, dùng khóa lấy từ code game trong data_dir."""
    if AES is None:
        return None
    r = _raw(blob)
    if not r:
        return None
    raw, b64 = r
    known = _found.get(data_dir)
    if known and known.b64 == b64 and _check(known, raw, b64):
        return known
    if known is None and _misses.get(data_dir, 0) >= 8:
        return None  # đã thử nhiều khối mà không khóa nào khớp: game này không dùng kiểu mã hóa này
    keys = candidate_keys(data_dir)
    ivs = [k[:16] for k in keys if len(k) == 16] + [bytes(16)]
    for key in keys:
        c = _try_key(key, raw, b64, [key[:16], bytes(16)] + ivs)
        if c:
            _found[data_dir] = c
            return c
    _misses[data_dir] = _misses.get(data_dir, 0) + 1
    return None


_misses: dict[Path, int] = {}
