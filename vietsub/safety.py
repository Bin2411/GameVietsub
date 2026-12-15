"""Kiểm tra độ uy tín của link tải và quét file Việt hóa tải về trước khi cài.

- Link: nhóm Việt hóa có trong danh sách của app, host chia sẻ file, link rút gọn, trang phát tán game lậu...
- File: Windows Defender (có sẵn trong Windows), xem bên trong file .zip, chữ ký số của file .exe,
  và (tùy chọn) tra mã băm SHA-256 trên VirusTotal: chỉ gửi mã băm, không gửi file.
Kết quả chỉ để tham khảo: không công cụ nào đảm bảo 100% file sạch.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .community import GROUPS, USER_AGENT

SAFE, CAUTION, DANGER = "an_toan", "can_than", "nguy_hiem"
LEVEL_TEXT = {SAFE: "Không thấy dấu hiệu nguy hiểm", CAUTION: "Cần cẩn thận", DANGER: "Nguy hiểm, không nên dùng"}
_ORDER = {SAFE: 0, CAUTION: 1, DANGER: 2}

FILE_HOSTS = ("drive.google.com", "docs.google.com", "drive.usercontent.google.com", "mediafire.com", "mega.nz",
              "mega.io", "fshare.vn", "dropbox.com", "onedrive.live.com", "1drv.ms", "pixeldrain.com", "gofile.io",
              "terabox.com", "cdn.discordapp.com", "media.discordapp.net", "github.com", "objects.githubusercontent.com",
              "nexusmods.com", "thinkmay.net")
SHORTENERS = ("bit.ly", "tinyurl.com", "ouo.io", "ouo.press", "adf.ly", "shorte.st", "link1s.com", "linkvertise.com",
              "bom.so", "rutgon.co", "cutt.ly", "shrinkme.io", "exe.io", "is.gd", "t.ly", "short.link")
# Trang phát tán bản game đầy đủ/crack kèm Việt hóa: nguy cơ mã độc cao và vi phạm bản quyền.
BLOCKED = {"tamhongame.com": "Trang phát tán bản game đầy đủ (game lậu) kèm Việt hóa."}
_PIRACY_WORDS = re.compile(r"(?i)\b(crack|cracked|keygen|repack|full[-_ ]?pc|torrent|warez|free[-_ ]?download)\b")

EXEC_EXT = {".exe", ".dll", ".msi", ".bat", ".cmd", ".com", ".scr", ".pif", ".ps1", ".vbs", ".vbe", ".js", ".jse",
            ".wsf", ".hta", ".lnk", ".jar", ".reg", ".cpl", ".sys"}
RISKY_EXT = {".scr", ".pif", ".com", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".lnk", ".cpl", ".reg"}
DOC_EXT = {".pdf", ".txt", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".gif", ".mp4", ".zip", ".rar", ".7z"}


@dataclass
class Check:
    level: str = SAFE
    reasons: list[str] = field(default_factory=list)

    def add(self, level: str, reason: str) -> None:
        self.reasons.append(reason)
        if _ORDER[level] > _ORDER[self.level]:
            self.level = level

    @property
    def text(self) -> str:
        return LEVEL_TEXT[self.level]


# ---------------------------------------------------------------- link

def _host_in(host: str, domains) -> str | None:
    return next((d for d in domains if host == d or host.endswith("." + d)), None)


def group_of_url(url: str) -> str | None:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return next((k for k, g in GROUPS.items() if _host_in(host, g.domains)), None)


def check_link(url: str) -> Check:
    c = Check()
    u = urllib.parse.urlparse(url.strip())
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        c.add(DANGER, "Không phải link web hợp lệ.")
        return c
    if u.scheme == "http":
        c.add(CAUTION, "Link không mã hóa (http): file có thể bị tráo trên đường tải.")
    try:
        ipaddress.ip_address(host)
        c.add(DANGER, "Link trỏ thẳng tới địa chỉ IP thay vì tên miền: dấu hiệu thường gặp ở trang phát tán mã độc.")
    except ValueError:
        pass
    if (b := _host_in(host, BLOCKED)):
        c.add(DANGER, BLOCKED[b])
    elif _PIRACY_WORDS.search(url):
        c.add(DANGER, "Link có dấu hiệu game lậu/crack: nguy cơ mã độc cao.")
    if (g := group_of_url(url)):
        grp = GROUPS[g]
        c.reasons.insert(0, f"Trang chính thức của {grp.name}: nhóm Việt hóa có trong danh sách uy tín của app.")
    elif _host_in(host, SHORTENERS):
        c.add(CAUTION, "Link rút gọn: không biết trước sẽ dẫn tới đâu, hay kèm quảng cáo hoặc trang tải giả.")
    elif _host_in(host, FILE_HOSTS):
        c.add(CAUTION, f"{host} là nơi ai cũng tải file lên được: chỉ tin khi link này lấy từ trang chính thức "
                       "của nhóm Việt hóa. Nên quét file sau khi tải.")
    elif c.level != DANGER:
        c.add(CAUTION, f"{host} không có trong danh sách nhóm Việt hóa mà app biết: hãy kiểm tra nhóm trên các "
                       "diễn đàn/cộng đồng và quét file sau khi tải.")
    return c


# ---------------------------------------------------------------- file

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _double_ext(name: str) -> bool:
    parts = name.lower().rsplit(".", 2)
    return len(parts) == 3 and "." + parts[1] in DOC_EXT and "." + parts[2] in EXEC_EXT


def inspect_archive(path: Path, c: Check) -> list[str]:
    """Liệt kê và đánh giá nội dung file .zip (không giải nén ra đĩa)."""
    names: list[str] = []
    if not zipfile.is_zipfile(path):
        if path.suffix.lower() in (".rar", ".7z"):
            c.reasons.append(f"Không xem được bên trong file {path.suffix}: chỉ dựa vào kết quả quét virus.")
        return names
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except (zipfile.BadZipFile, OSError) as e:
        c.add(CAUTION, f"File nén bị lỗi, không đọc được: {e}")
        return names
    total = 0
    execs, risky, doubles, encrypted = [], [], [], 0
    for i in infos:
        n = i.filename.replace("\\", "/")
        names.append(n)
        total += i.file_size
        if n.startswith("/") or ".." in n.split("/") or re.match(r"^[A-Za-z]:", n):
            c.add(DANGER, f"File nén chứa đường dẫn ra ngoài thư mục giải nén ({n}): có thể ghi đè file hệ thống.")
        if i.flag_bits & 0x1:
            encrypted += 1
        ext = Path(n).suffix.lower()
        if _double_ext(Path(n).name):
            doubles.append(n)
        elif ext in RISKY_EXT:
            risky.append(n)
        elif ext in EXEC_EXT:
            execs.append(n)
    if doubles:
        c.add(DANGER, "Có file giả dạng tài liệu/ảnh nhưng thực chất là chương trình: " + ", ".join(doubles[:5]))
    if risky:
        c.add(DANGER, "Có file script/lối tắt hay bị dùng để phát tán mã độc: " + ", ".join(risky[:5]))
    if execs:
        c.add(CAUTION, f"Có {len(execs)} file chạy được ({', '.join(execs[:4])}{'...' if len(execs) > 4 else ''}). "
                       "Bản Việt hóa thường chỉ gồm file dữ liệu; file .exe/.dll chỉ nên có khi nhóm ghi rõ "
                       "(launcher, BepInEx...).")
    if encrypted:
        c.add(CAUTION, f"{encrypted} file trong gói được đặt mật khẩu: trình diệt virus không quét được bên trong.")
    if infos and total > 200 * path.stat().st_size and total > 2 << 30:
        c.add(DANGER, "Dung lượng sau giải nén lớn bất thường (bom nén).")
    return names


def defender_exe() -> Path | None:
    if sys.platform != "win32":
        return None
    pd = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows Defender" / "Platform"
    plats = sorted((p for p in pd.glob("*/MpCmdRun.exe") if p.parent.name[:1].isdigit()),
                   key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", p.parent.name)],
                   reverse=True) if pd.is_dir() else []
    for p in plats + [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"]:
        if p.exists():
            return p
    return None


def defender_scan(path: Path, c: Check, run=subprocess.run) -> str:
    exe = defender_exe()
    if not exe:
        c.add(CAUTION, "Không tìm thấy Windows Defender để quét virus: hãy quét bằng phần mềm diệt virus của bạn.")
        return "không có"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = run([str(exe), "-Scan", "-ScanType", "3", "-File", str(path), "-DisableRemediation"],
                capture_output=True, text=True, timeout=600, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as e:
        c.add(CAUTION, f"Windows Defender không quét được: {e}")
        return "lỗi"
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode == 0:
        c.reasons.append("Windows Defender: không phát hiện mối đe dọa.")
        return "sạch"
    if r.returncode == 2 or re.search(r"(?i)threat", out):
        threats = re.findall(r"(?im)^\s*Threat\s*:\s*(.+)$", out)
        c.add(DANGER, "Windows Defender phát hiện mã độc" + (f": {', '.join(threats[:3])}" if threats else "") + ".")
        return "có mã độc"
    c.add(CAUTION, f"Windows Defender trả về mã lỗi {r.returncode}: {out.strip()[:200]}")
    return "lỗi"


def signature(path: Path, run=subprocess.run) -> tuple[str, str]:
    """(trạng thái, người ký) của chữ ký số Authenticode, dùng PowerShell có sẵn trong Windows."""
    if sys.platform != "win32":
        return "", ""
    ps = ("$s=Get-AuthenticodeSignature -LiteralPath $env:GV_FILE; "
          "[pscustomobject]@{s=[string]$s.Status;n=[string]$s.SignerCertificate.Subject}|ConvertTo-Json -Compress")
    try:
        r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                timeout=60, env={**os.environ, "GV_FILE": str(path)},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        d = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return "", ""
    m = re.search(r"CN=([^,]+)", d.get("n") or "")
    return d.get("s") or "", m.group(1).strip('"') if m else ""


def virustotal(digest: str, api_key: str, c: Check, opener=urllib.request.urlopen) -> str:
    req = urllib.request.Request(f"https://www.virustotal.com/api/v3/files/{digest}",
                                 headers={"x-apikey": api_key, "User-Agent": USER_AGENT})
    try:
        with opener(req, timeout=20) as r:
            stats = json.loads(r.read().decode("utf-8"))["data"]["attributes"]["last_analysis_stats"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            c.reasons.append("VirusTotal chưa từng thấy file này (không có kết quả để so).")
            return "chưa có"
        c.reasons.append(f"Không tra được VirusTotal (HTTP {e.code}).")
        return "lỗi"
    except Exception as e:
        c.reasons.append(f"Không tra được VirusTotal: {type(e).__name__}.")
        return "lỗi"
    bad, sus = stats.get("malicious", 0), stats.get("suspicious", 0)
    total = sum(v for v in stats.values() if isinstance(v, int))
    if bad >= 3:
        c.add(DANGER, f"VirusTotal: {bad}/{total} trình diệt virus báo mã độc.")
    elif bad or sus:
        c.add(CAUTION, f"VirusTotal: {bad} báo mã độc, {sus} báo đáng ngờ trên {total} (có thể báo nhầm).")
    else:
        c.reasons.append(f"VirusTotal: 0/{total} trình diệt virus báo mã độc.")
    return f"{bad}/{total}"


@dataclass
class FileReport:
    path: Path
    sha256: str
    check: Check
    link: Check | None = None
    contents: list[str] = field(default_factory=list)
    defender: str = ""
    signer: str = ""

    @property
    def level(self) -> str:
        if self.link and _ORDER[self.link.level] > _ORDER[self.check.level]:
            return self.link.level
        return self.check.level

    def text(self) -> str:
        lines = [f"Kết luận: {LEVEL_TEXT[self.level]}", f"File: {self.path.name} ({self.path.stat().st_size:,} byte)",
                 f"SHA-256: {self.sha256}"]
        if self.link:
            lines += ["", "Nguồn tải:"] + [f"  • {r}" for r in self.link.reasons]
        lines += ["", "File:"] + [f"  • {r}" for r in self.check.reasons]
        if self.contents:
            lines += ["", f"Bên trong ({len(self.contents)} file): " + ", ".join(self.contents[:12])
                      + (" ..." if len(self.contents) > 12 else "")]
        lines += ["", "Kết quả chỉ để tham khảo: không công cụ nào đảm bảo file sạch 100%. "
                      "Ưu tiên tải từ trang chính thức của nhóm Việt hóa."]
        return "\n".join(lines)


def scan_file(path: Path, source_url: str = "", vt_key: str = "", run=subprocess.run,
              opener=urllib.request.urlopen) -> FileReport:
    path = Path(path)
    c = Check()
    rep = FileReport(path, sha256(path), c, check_link(source_url) if source_url.strip() else None)
    if _double_ext(path.name):
        c.add(DANGER, "Tên file giả dạng tài liệu/ảnh nhưng thực chất là chương trình.")
    ext = path.suffix.lower()
    if ext in RISKY_EXT:
        c.add(DANGER, f"File {ext} là script/lối tắt, hay bị dùng để phát tán mã độc.")
    rep.contents = inspect_archive(path, c)
    if ext in (".exe", ".msi", ".dll"):
        status, rep.signer = signature(path, run)
        if status == "Valid":
            c.reasons.append(f"Có chữ ký số hợp lệ của: {rep.signer}.")
        elif status == "NotSigned":
            c.add(CAUTION, "Chương trình không có chữ ký số: không xác minh được ai làm ra nó.")
        elif status:
            c.add(DANGER if status == "HashMismatch" else CAUTION,
                  f"Chữ ký số không hợp lệ ({status})" + (": file đã bị sửa sau khi ký." if status == "HashMismatch"
                                                          else "."))
    rep.defender = defender_scan(path, c, run)
    if vt_key:
        virustotal(rep.sha256, vt_key, c, opener)
    return rep
