"""Hàm băm Unreal dùng khi dựng gói IoStore: CityHash64 (mã container / package) và BLAKE3 (mã băm chunk
trong .utoc, lấy 20 byte đầu). Viết thuần Python để không thêm thư viện; chỉ dùng cho vài MB dữ liệu mod.
"""
from __future__ import annotations

import struct

M64 = (1 << 64) - 1
_K0, _K1, _K2 = 0xC3A5C85C97CB3127, 0xB492B66FBE98F273, 0x9AE16A3B2F90404F
_KMUL = 0x9DDFEA08EB382D69


def _f64(s: bytes, i: int) -> int:
    return struct.unpack_from("<Q", s, i)[0]


def _f32(s: bytes, i: int) -> int:
    return struct.unpack_from("<I", s, i)[0]


def _rot(v: int, s: int) -> int:
    return v if s == 0 else ((v >> s) | (v << (64 - s))) & M64


def _smix(v: int) -> int:
    return v ^ (v >> 47)


def _bswap(v: int) -> int:
    return int.from_bytes(v.to_bytes(8, "little"), "big")


def _h16(u: int, v: int, mul: int = _KMUL) -> int:
    a = ((u ^ v) * mul) & M64
    a ^= a >> 47
    b = ((v ^ a) * mul) & M64
    b ^= b >> 47
    return (b * mul) & M64


def _len0to16(s: bytes) -> int:
    n = len(s)
    if n >= 8:
        mul = (_K2 + n * 2) & M64
        a = (_f64(s, 0) + _K2) & M64
        b = _f64(s, n - 8)
        c = (_rot(b, 37) * mul + a) & M64
        d = ((_rot(a, 25) + b) * mul) & M64
        return _h16(c, d, mul)
    if n >= 4:
        mul = (_K2 + n * 2) & M64
        return _h16((n + (_f32(s, 0) << 3)) & M64, _f32(s, n - 4), mul)
    if n:
        y = s[0] + (s[n >> 1] << 8)
        z = n + (s[n - 1] << 2)
        return (_smix(((y * _K2) ^ (z * _K0)) & M64) * _K2) & M64
    return _K2


def _len17to32(s: bytes) -> int:
    n = len(s)
    mul = (_K2 + n * 2) & M64
    a = (_f64(s, 0) * _K1) & M64
    b = _f64(s, 8)
    c = (_f64(s, n - 8) * mul) & M64
    d = (_f64(s, n - 16) * _K2) & M64
    return _h16((_rot((a + b) & M64, 43) + _rot(c, 30) + d) & M64,
                (a + _rot((b + _K2) & M64, 18) + c) & M64, mul)


def _weak(s: bytes, i: int, a: int, b: int) -> tuple[int, int]:
    w, x, y, z = _f64(s, i), _f64(s, i + 8), _f64(s, i + 16), _f64(s, i + 24)
    a = (a + w) & M64
    b = _rot((b + a + z) & M64, 21)
    c = a
    a = (a + x + y) & M64
    b = (b + _rot(a, 44)) & M64
    return (a + z) & M64, (b + c) & M64


def _len33to64(s: bytes) -> int:
    n = len(s)
    mul = (_K2 + n * 2) & M64
    a = (_f64(s, 0) * _K2) & M64
    b = _f64(s, 8)
    c = _f64(s, n - 24)
    d = _f64(s, n - 32)
    e = (_f64(s, 16) * _K2) & M64
    f = (_f64(s, 24) * 9) & M64
    g = _f64(s, n - 8)
    h = (_f64(s, n - 16) * mul) & M64
    u = (_rot((a + g) & M64, 43) + (_rot(b, 30) + c) * 9) & M64
    v = (((a + g) & M64 ^ d) + f + 1) & M64
    w = (_bswap(((u + v) * mul) & M64) + h) & M64
    x = (_rot((e + f) & M64, 42) + c) & M64
    y = ((_bswap(((v + w) * mul) & M64) + g) * mul) & M64
    z = (e + f + c) & M64
    a = (_bswap(((x + z) * mul + y) & M64) + b) & M64
    b = (_smix(((z + a) * mul + d + h) & M64) * mul) & M64
    return (b + x) & M64


def cityhash64(s: bytes) -> int:
    n = len(s)
    if n <= 16:
        return _len0to16(s)
    if n <= 32:
        return _len17to32(s)
    if n <= 64:
        return _len33to64(s)
    x = _f64(s, n - 40)
    y = (_f64(s, n - 16) + _f64(s, n - 56)) & M64
    z = _h16((_f64(s, n - 48) + n) & M64, _f64(s, n - 24))
    v = _weak(s, n - 64, n, z)
    w = _weak(s, n - 32, (y + _K1) & M64, x)
    x = (x * _K1 + _f64(s, 0)) & M64
    left = (n - 1) & ~63
    i = 0
    while True:
        x = (_rot((x + y + v[0] + _f64(s, i + 8)) & M64, 37) * _K1) & M64
        y = (_rot((y + v[1] + _f64(s, i + 48)) & M64, 42) * _K1) & M64
        x ^= w[1]
        y = (y + v[0] + _f64(s, i + 40)) & M64
        z = (_rot((z + w[0]) & M64, 33) * _K1) & M64
        v = _weak(s, i, (v[1] * _K1) & M64, (x + w[0]) & M64)
        w = _weak(s, i + 32, (z + w[1]) & M64, (y + _f64(s, i + 16)) & M64)
        z, x = x, z
        i += 64
        left -= 64
        if left == 0:
            break
    return _h16((_h16(v[0], w[0]) + _smix(y) * _K1 + z) & M64, (_h16(v[1], w[1]) + x) & M64)


def ue_name_hash(name: str) -> int:
    """FIoContainerId::FromName / FPackageId::FromName: CityHash64 của tên viết thường dạng UTF-16."""
    return cityhash64(name.lower().encode("utf-16-le"))


# ------------------------------------------------------------------ BLAKE3
_IV = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
_PERM = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)
_START, _END, _PARENT, _ROOT = 1, 2, 4, 8
M32 = 0xFFFFFFFF


def _compress(cv, m, counter: int, blen: int, flags: int) -> list[int]:
    s = list(cv) + list(_IV[:4]) + [counter & M32, (counter >> 32) & M32, blen, flags]
    m = list(m)
    for r in range(7):
        for a, b, c, d, i in ((0, 4, 8, 12, 0), (1, 5, 9, 13, 2), (2, 6, 10, 14, 4), (3, 7, 11, 15, 6),
                              (0, 5, 10, 15, 8), (1, 6, 11, 12, 10), (2, 7, 8, 13, 12), (3, 4, 9, 14, 14)):
            sa = (s[a] + s[b] + m[i]) & M32
            x = s[d] ^ sa
            sd = ((x >> 16) | (x << 16)) & M32
            sc = (s[c] + sd) & M32
            x = s[b] ^ sc
            sb = ((x >> 12) | (x << 20)) & M32
            sa = (sa + sb + m[i + 1]) & M32
            x = sd ^ sa
            sd = ((x >> 8) | (x << 24)) & M32
            sc = (sc + sd) & M32
            x = sb ^ sc
            s[a], s[b], s[c], s[d] = sa, ((x >> 7) | (x << 25)) & M32, sc, sd
        if r < 6:
            m = [m[p] for p in _PERM]
    for i in range(8):
        s[i] ^= s[i + 8]
        s[i + 8] ^= cv[i]
    return s


def _words(block: bytes) -> tuple:
    return struct.unpack("<16I", block.ljust(64, b"\0"))


def _chunk_out(data: bytes, counter: int):
    """-> (cv, khối cuối, độ dài khối cuối, cờ khối cuối) để có thể nén lần cuối với cờ ROOT."""
    cv = _IV
    blocks = [data[i:i + 64] for i in range(0, len(data), 64)] or [b""]
    for k, blk in enumerate(blocks[:-1]):
        cv = _compress(cv, _words(blk), counter, 64, _START if k == 0 else 0)[:8]
    last = blocks[-1]
    flags = (_START if len(blocks) == 1 else 0) | _END
    return cv, _words(last), len(last), flags, counter


def blake3(data: bytes, size: int = 32) -> bytes:
    chunks = [data[i:i + 1024] for i in range(0, len(data), 1024)] or [b""]
    stack: list = []
    out = None
    for ci, ch in enumerate(chunks):
        cv, m, blen, flags, ctr = _chunk_out(ch, ci)
        if ci == len(chunks) - 1:
            out = (cv, m, ctr, blen, flags)
            break
        node = _compress(cv, m, ctr, blen, flags)[:8]
        total = ci + 1
        while total & 1 == 0:
            node = _compress(_IV, tuple(stack.pop()) + tuple(node), 0, 64, _PARENT)[:8]
            total >>= 1
        stack.append(node)
    cv, m, ctr, blen, flags = out
    while stack:
        right = _compress(cv, m, ctr, blen, flags)[:8]
        cv, m, ctr, blen, flags = _IV, tuple(stack.pop()) + tuple(right), 0, 64, _PARENT
    s = _compress(cv, m, ctr, blen, flags | _ROOT)
    return struct.pack("<16I", *s)[:size]
