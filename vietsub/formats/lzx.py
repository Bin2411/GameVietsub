"""Giải nén LZX kiểu XNA (dùng trong file .xnb nén, cờ 0x80). Chỉ đọc, viết thuần Python theo đặc tả LZX
(cùng cách làm của libmspack / MonoGame LzxDecoder): cửa sổ 64 KB, dữ liệu chia frame 32 KB.
"""
from __future__ import annotations

_EXTRA = []
_BASE = []
_j = 0
for _i in range(0, 52, 2):
    _EXTRA += [_j, _j]
    if _i != 0 and _j < 17:
        _j += 1
_acc = 0
for _e in _EXTRA:
    _BASE.append(_acc)
    _acc += 1 << _e

MIN_MATCH = 2
NUM_CHARS = 256
PRETREE = 20
ALIGNED = 8
LENGTH = 249


class LzxError(ValueError):
    pass


class _Bits:
    def __init__(self, data: bytes, pos: int, end: int):
        self.d, self.p, self.end = data, pos, end
        self.buf = 0
        self.n = 0

    def ensure(self, k: int):
        while self.n < k:
            if self.p + 1 < self.end:
                w = self.d[self.p] | (self.d[self.p + 1] << 8)
            else:
                w = 0
            self.p += 2
            self.buf = (self.buf << 16) | w
            self.n += 16

    def peek(self, k: int) -> int:
        self.ensure(k)
        return (self.buf >> (self.n - k)) & ((1 << k) - 1)

    def drop(self, k: int):
        self.n -= k
        self.buf &= (1 << self.n) - 1

    def read(self, k: int) -> int:
        if k == 0:
            return 0
        v = self.peek(k)
        self.drop(k)
        return v


def _table(lens):
    """Bảng tra Huffman chuẩn tắc: trả (bits, table) với table[peek(bits)] = (symbol, length)."""
    mx = max(lens) if lens else 0
    if mx == 0:
        return 0, None
    tab = [None] * (1 << mx)
    code = 0
    for ln in range(1, mx + 1):
        for sym, l in enumerate(lens):
            if l == ln:
                span = 1 << (mx - ln)
                start = code << (mx - ln)
                if start + span > len(tab):
                    raise LzxError("cây Huffman hỏng")
                tab[start:start + span] = [(sym, ln)] * span
                code += 1
        code <<= 1
    return mx, tab


def _decode(bits: _Bits, t):
    mx, tab = t
    if tab is None:
        raise LzxError("dùng cây Huffman rỗng")
    e = tab[bits.peek(mx)]
    if e is None:
        raise LzxError("mã Huffman không hợp lệ")
    bits.drop(e[1])
    return e[0]


class LzxDecoder:
    def __init__(self, window_bits: int = 16):
        self.wsize = 1 << window_bits
        self.win = bytearray(self.wsize)
        self.wpos = 0
        slots = {15: 30, 16: 32, 17: 34, 18: 36, 19: 38, 20: 42, 21: 50}[window_bits]
        self.maintree_n = NUM_CHARS + slots * 8
        self.main_len = [0] * self.maintree_n
        self.len_len = [0] * LENGTH
        self.r = [1, 1, 1]
        self.header_read = False
        self.block_type = 0
        self.block_rem = 0
        self.block_len = 0
        self.main_t = self.len_t = self.al_t = None

    def _read_lens(self, bits, lens, first, last):
        pl = [bits.read(4) for _ in range(PRETREE)]
        pt = _table(pl)
        x = first
        while x < last:
            z = _decode(bits, pt)
            if z == 17:
                n = bits.read(4) + 4
                lens[x:x + n] = [0] * n
                x += n
            elif z == 18:
                n = bits.read(5) + 20
                lens[x:x + n] = [0] * n
                x += n
            elif z == 19:
                n = bits.read(1) + 4
                z = _decode(bits, pt)
                v = (lens[x] - z + 17) % 17
                lens[x:x + n] = [v] * n
                x += n
            else:
                lens[x] = (lens[x] - z + 17) % 17
                x += 1

    def decompress_frame(self, data: bytes, pos: int, inlen: int, outlen: int) -> bytes:
        end = pos + inlen
        bits = _Bits(data, pos, end)
        win, wmask = self.win, self.wsize - 1
        start = self.wpos
        if not self.header_read:
            if bits.read(1):
                raise LzxError("không hỗ trợ biến đổi E8")
            self.header_read = True
        togo = outlen
        while togo > 0:
            if self.block_rem == 0:
                if self.block_type == 3:
                    if self.block_len & 1:
                        bits.p += 1
                    bits = _Bits(data, bits.p, end)
                self.block_type = bits.read(3)
                hi = bits.read(16)
                lo = bits.read(8)
                self.block_rem = self.block_len = (hi << 8) | lo
                bt = self.block_type
                if bt == 2:
                    self.al_t = _table([bits.read(3) for _ in range(ALIGNED)])
                if bt in (1, 2):
                    self._read_lens(bits, self.main_len, 0, 256)
                    self._read_lens(bits, self.main_len, 256, self.maintree_n)
                    self.main_t = _table(self.main_len)
                    self._read_lens(bits, self.len_len, 0, LENGTH)
                    self.len_t = _table(self.len_len)
                elif bt == 3:
                    bits.ensure(16)
                    if bits.n > 16:
                        bits.p -= 2
                    bits.n = 0
                    bits.buf = 0
                    p = bits.p
                    self.r = [int.from_bytes(data[p + 4 * i:p + 4 * i + 4], "little") for i in range(3)]
                    bits.p += 12
                else:
                    raise LzxError(f"kiểu block lạ {bt}")
            run = min(self.block_rem, togo)
            togo -= run
            self.block_rem -= run
            wp = self.wpos
            if self.block_type == 3:
                chunk = data[bits.p:bits.p + run]
                if len(chunk) != run:
                    raise LzxError("thiếu dữ liệu")
                for b in chunk:
                    win[wp] = b
                    wp = (wp + 1) & wmask
                bits.p += run
                self.wpos = wp
                continue
            aligned = self.block_type == 2
            r0, r1, r2 = self.r
            main_t, len_t, al_t = self.main_t, self.len_t, self.al_t
            while run > 0:
                el = _decode(bits, main_t)
                if el < NUM_CHARS:
                    win[wp] = el
                    wp = (wp + 1) & wmask
                    run -= 1
                    continue
                el -= NUM_CHARS
                mlen = el & 7
                if mlen == 7:
                    mlen += _decode(bits, len_t)
                mlen += MIN_MATCH
                slot = el >> 3
                if slot > 2:
                    extra = _EXTRA[slot]
                    off = _BASE[slot] - 2
                    if aligned:
                        if extra > 3:
                            off += bits.read(extra - 3) << 3
                            off += _decode(bits, al_t)
                        elif extra == 3:
                            off += _decode(bits, al_t)
                        elif extra > 0:
                            off += bits.read(extra)
                    elif extra > 0:
                        off += bits.read(extra)
                    r2, r1, r0 = r1, r0, off
                elif slot == 0:
                    off = r0
                elif slot == 1:
                    off = r1
                    r1, r0 = r0, off
                else:
                    off = r2
                    r2, r0 = r0, off
                src = (wp - off) & wmask
                for _ in range(mlen):
                    win[wp] = win[src]
                    wp = (wp + 1) & wmask
                    src = (src + 1) & wmask
                run -= mlen
            if run < 0:
                raise LzxError("match vượt quá block")
            self.r = [r0, r1, r2]
            self.wpos = wp
        if start + outlen <= self.wsize:
            return bytes(win[start:start + outlen])
        return bytes(win[start:]) + bytes(win[:(start + outlen) - self.wsize])


def xnb_decompress(data: bytes, pos: int, csize: int, dsize: int) -> bytes:
    """Giải phần thân .xnb nén LZX: chuỗi frame [hi lo] hoặc [FF hi lo][hi lo]."""
    dec = LzxDecoder(16)
    out = bytearray()
    end = pos + csize
    while pos < end and len(out) < dsize:
        hi = data[pos]
        if hi == 0xFF:
            frame = (data[pos + 1] << 8) | data[pos + 2]
            block = (data[pos + 3] << 8) | data[pos + 4]
            pos += 5
        else:
            block = (hi << 8) | data[pos + 1]
            frame = 0x8000
            pos += 2
        if block == 0 or frame == 0:
            break
        out += dec.decompress_frame(data, pos, block, frame)
        pos += block
    if len(out) < dsize:
        raise LzxError("giải nén thiếu dữ liệu")
    return bytes(out[:dsize])
