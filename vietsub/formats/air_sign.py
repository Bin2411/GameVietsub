"""Ký lại gói Adobe AIR (captive runtime) sau khi sửa file.

`META-INF/signatures.xml` là chữ ký XML-DSig: `Manifest` (Id PackageContents) chứa SHA-256 của từng file,
`SignedInfo` chứa SHA-256 của Manifest (dạng chuẩn hóa c14n), `SignatureValue` = RSA-SHA256 của SignedInfo. Runtime
kiểm tra khi mở game; sửa file mà không ký lại thì hiện "Security warning - invalid license" rồi thoát.

Ký lại: tính lại mã của mọi file, ký bằng khóa RSA của app (chứng chỉ tự ký "GameVietsub"), bỏ dấu thời gian xades
(nó gắn với chữ ký cũ). Khóa tạo một lần, lưu ở thư mục dữ liệu của app. Không cần thư viện ngoài.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from pathlib import Path

NS = 'xmlns="http://www.w3.org/2000/09/xmldsig#"'
SIG = "META-INF/signatures.xml"
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def is_signed(root: Path) -> bool:
    return (Path(root) / SIG).is_file()


def program_locked(root: Path) -> bool:
    """Gói dùng runtime HARMAN có giấy phép (`META-INF/AIR/license.txt`): giấy phép khóa nội dung file .swf chính,
    sửa .swf (kể cả khi đã ký lại) thì game báo "invalid license" và thoát. File dữ liệu khác (bảng dịch XML) vẫn sửa
    được nếu ký lại. Đã thử trên Rusty Lake Paradise."""
    return (Path(root) / "META-INF" / "AIR" / "license.txt").is_file()


# ------------------------------------------------------------------ RSA (thuần Python)
def _probable_prime(bits: int) -> int:
    small = [p for p in range(3, 2000, 2) if all(p % q for q in range(3, int(p ** 0.5) + 1, 2))]
    while True:
        n = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if any(n % p == 0 for p in small):
            continue
        d, r = n - 1, 0
        while d % 2 == 0:
            d //= 2
            r += 1
        for _ in range(24):
            a = secrets.randbelow(n - 3) + 2
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = pow(x, 2, n)
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


def new_key(bits: int = 2048) -> dict:
    e = 65537
    while True:
        p, q = _probable_prime(bits // 2), _probable_prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e and (p * q).bit_length() == bits:
            return {"n": p * q, "e": e, "d": pow(e, -1, phi)}


def _sign(key: dict, data: bytes) -> bytes:
    k = (key["n"].bit_length() + 7) // 8
    t = SHA256_PREFIX + hashlib.sha256(data).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), key["d"], key["n"]).to_bytes(k, "big")


# ------------------------------------------------------------------ ASN.1 DER tối thiểu cho chứng chỉ tự ký
def _len(n: int) -> bytes:
    if n < 128:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _len(len(body)) + body


def _int(v: int) -> bytes:
    b = v.to_bytes(v.bit_length() // 8 + 1, "big")
    return _tlv(0x02, b)


def _seq(*xs: bytes) -> bytes:
    return _tlv(0x30, b"".join(xs))


def _oid(hexs: str) -> bytes:
    return _tlv(0x06, bytes.fromhex(hexs))


def _name(cn: str) -> bytes:
    return _seq(_tlv(0x31, _seq(_oid("550403"), _tlv(0x0C, cn.encode()))))


def _time(t: float) -> bytes:
    return _tlv(0x17, time.strftime("%y%m%d%H%M%SZ", time.gmtime(t)).encode())


def make_cert(key: dict, cn: str = "GameVietsub") -> bytes:
    alg = _seq(_oid("2a864886f70d01010b"), b"\x05\x00")               # sha256WithRSAEncryption
    spki = _seq(_seq(_oid("2a864886f70d010101"), b"\x05\x00"),
                _tlv(0x03, b"\x00" + _seq(_int(key["n"]), _int(key["e"]))))
    now = time.time()
    tbs = _seq(_tlv(0xA0, _int(2)), _int(secrets.randbits(63)), alg, _name(cn),
               _seq(_time(now - 86400), _time(now + 86400 * 365 * 25)), _name(cn), spki)
    return _seq(tbs, alg, _tlv(0x03, b"\x00" + _sign(key, tbs)))


def load_key(path: Path) -> tuple[dict, bytes]:
    """Khóa + chứng chỉ của app (tạo lần đầu)."""
    path = Path(path)
    if path.is_file():
        d = json.loads(path.read_text(encoding="utf-8"))
        key = {k: int(d[k], 16) for k in ("n", "e", "d")}
        return key, base64.b64decode(d["cert"])
    key = new_key()
    cert = make_cert(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**{k: format(v, "x") for k, v in key.items()},
                                "cert": base64.b64encode(cert).decode()}), encoding="utf-8")
    return key, cert


# ------------------------------------------------------------------ ký lại
def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _wrap(s: str, n: int = 76) -> str:
    return "\n".join(s[i:i + n] for i in range(0, len(s), n))


def _c14n(x: str) -> str:
    """c14n 1.0 cho các phần chữ ký AIR: bỏ khoảng trắng giữa thẻ, thẻ rỗng viết đủ mở/đóng."""
    x = re.sub(r">\s+<", "><", x.strip())
    return re.sub(r"<(\w+)([^<>]*?)/>", r"<\1\2></\1>", x)


def resign(root: Path, key_path: Path) -> int:
    """Tính lại mã các file trong Manifest và ký lại. Trả về số file có mã thay đổi."""
    root = Path(root)
    p = root / SIG
    t = p.read_text(encoding="utf-8")
    m = re.search(r'(<Manifest Id="PackageContents">)(.*?)(</Manifest>)', t, re.S)
    if not m:
        raise ValueError("Không thấy Manifest trong signatures.xml")
    changed = 0

    def fix(r: re.Match) -> str:
        nonlocal changed
        uri, old = r.group(1), r.group(3)
        f = root / uri
        new = _b64(hashlib.sha256(f.read_bytes()).digest()) if f.is_file() else old
        changed += new != old
        return r.group(0).replace(f"<DigestValue>{old}</DigestValue>", f"<DigestValue>{new}</DigestValue>")

    inner = re.sub(r'<Reference URI="([^"]+)">(.*?)<DigestValue>([^<]*)</DigestValue>', fix, m.group(2), flags=re.S)
    manifest_c = f'<Manifest {NS} Id="PackageContents">' + _c14n(inner) + "</Manifest>"
    t = t[:m.start(2)] + inner + t[m.end(2):]
    si = re.search(r"<SignedInfo>(.*?)</SignedInfo>", t, re.S)
    si_inner = re.sub(r'(<Reference URI="#PackageContents">.*?<DigestValue>)[^<]*(</DigestValue>)',
                      lambda r: r.group(1) + _b64(hashlib.sha256(manifest_c.encode()).digest()) + r.group(2),
                      si.group(1), flags=re.S)
    t = t[:si.start(1)] + si_inner + t[si.end(1):]
    key, cert = load_key(key_path)
    sig = _sign(key, (f"<SignedInfo {NS}>" + _c14n(si_inner) + "</SignedInfo>").encode())
    t = re.sub(r'(<SignatureValue[^>]*>)[^<]*(</SignatureValue>)', lambda r: r.group(1) + _wrap(_b64(sig)) + r.group(2), t)
    t = re.sub(r"(<X509Certificate>)[^<]*(</X509Certificate>)", lambda r: r.group(1) + _wrap(_b64(cert)) + r.group(2), t)
    t = re.sub(r'\s*<Object xmlns:xades=.*?</Object>', "", t, flags=re.S)      # dấu thời gian của chữ ký cũ
    p.write_text(t, encoding="utf-8", newline="\n")
    return changed


def verify(root: Path) -> bool:
    """Kiểm tra chữ ký (mã từng file, mã Manifest, RSA) – dùng cho test."""
    root = Path(root)
    t = (root / SIG).read_text(encoding="utf-8")
    m = re.search(r'<Manifest Id="PackageContents">(.*?)</Manifest>', t, re.S)
    for uri, dv in re.findall(r'<Reference URI="([^"#][^"]*)">.*?<DigestValue>([^<]*)</DigestValue>', m.group(1), re.S):
        if _b64(hashlib.sha256((root / uri).read_bytes()).digest()) != dv:
            return False
    mc = f'<Manifest {NS} Id="PackageContents">' + _c14n(m.group(1)) + "</Manifest>"
    si = re.search(r"<SignedInfo>(.*?)</SignedInfo>", t, re.S).group(1)
    if _b64(hashlib.sha256(mc.encode()).digest()) not in si:
        return False
    cert = base64.b64decode(re.search(r"<X509Certificate>(.*?)</X509Certificate>", t, re.S).group(1))
    n, e = _rsa_pub(cert)
    s = int.from_bytes(base64.b64decode(re.search(r"<SignatureValue[^>]*>(.*?)</SignatureValue>", t, re.S).group(1)),
                       "big")
    em = pow(s, e, n).to_bytes((n.bit_length() + 7) // 8, "big")
    return em[-32:] == hashlib.sha256((f"<SignedInfo {NS}>" + _c14n(si) + "</SignedInfo>").encode()).digest()


def _rsa_pub(cert: bytes) -> tuple[int, int]:
    def tlv(b, i):
        l = b[i + 1]
        i += 2
        if l & 0x80:
            k = l & 0x7F
            l = int.from_bytes(b[i:i + k], "big")
            i += k
        return i, i + l
    k = cert.find(bytes.fromhex("2a864886f70d010101"))
    j = cert.find(b"\x03", k + 9)
    s, e = tlv(cert, j)
    pk = cert[s + 1:e]
    s, _ = tlv(pk, 0)
    a, b = tlv(pk, s)
    c, d = tlv(pk, b)
    return int.from_bytes(pk[a:b], "big"), int.from_bytes(pk[c:d], "big")
