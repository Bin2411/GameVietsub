"""Chế độ "Không sửa file game" cho game Unity: dịch lúc game đang chạy.

Cách làm giống các bản Việt hóa dạng plugin (vd. bản của NguyeZ): không đụng vào file dữ liệu của game,
mà cài BepInEx (bộ nạp mod) + XUnity.AutoTranslator (plugin dịch mã nguồn mở, MIT). Plugin chặn chữ lúc game
hiển thị và thay bằng bản dịch trong file `BepInEx/Translation/vi/Text/GameVietsub.txt` do app ghi ra.

- Game cập nhật: file game không bị app sửa nên không hỏng; câu nào đổi thì hiện lại tiếng Anh tới khi dịch lại.
- Alt+T trong game: chuyển qua lại tiếng Việt / tiếng Anh.
- Dịch khi đang chơi: plugin gửi câu chưa có bản dịch tới app qua 127.0.0.1 (không ra ngoài máy); app dịch
  bằng AI (theo trần chi phí), lưu lại, lần sau miễn phí. App tắt thì vẫn dùng được các câu đã dịch.
- Chỉ cài các bộ dịch "CustomTranslate" của plugin; không cài các bộ dịch online (Google, Bing...).
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .paths import tools_dir

LIVE_PORT = 47821
MANIFEST = "BepInEx/GameVietsub-runtime.json"
TRANSLATION_FILE = "BepInEx/Translation/vi/Text/GameVietsub.txt"
CONFIG_FILE = "BepInEx/config/AutoTranslatorConfig.ini"


@dataclass(frozen=True)
class Package:
    name: str
    url: str
    sha256: str


_GH = "https://github.com/"
PACKAGES = {
    "bepinex5": Package("BepInEx_win_x64_5.4.23.6.zip",
                        _GH + "BepInEx/BepInEx/releases/download/v5.4.23.6/BepInEx_win_x64_5.4.23.6.zip",
                        "6c57a714a892efb4e9e1fef63d608a3391f30ec984031c465404e4ee381a0755"),
    "bepinex6_il2cpp": Package("BepInEx-Unity.IL2CPP-win-x64-6.0.0-pre.2.zip",
                               _GH + "BepInEx/BepInEx/releases/download/v6.0.0-pre.2/"
                                     "BepInEx-Unity.IL2CPP-win-x64-6.0.0-pre.2.zip",
                               "616ec7eb06cf11b2a0000e8fcef04d1b12bb58e84a2e0bdac9523234fc193ceb"),
    "xunity": Package("XUnity.AutoTranslator-BepInEx-5.6.4.zip",
                      _GH + "bbepis/XUnity.AutoTranslator/releases/download/v5.6.4/"
                            "XUnity.AutoTranslator-BepInEx-5.6.4.zip",
                      "95e242dc842f09ef1fda87c2d3092fcae5e79141c030f32b7a1fb570065865d7"),
    "xunity_il2cpp": Package("XUnity.AutoTranslator-BepInEx-IL2CPP-5.6.4.zip",
                             _GH + "bbepis/XUnity.AutoTranslator/releases/download/v5.6.4/"
                                   "XUnity.AutoTranslator-BepInEx-IL2CPP-5.6.4.zip",
                             "0f3419c7c68bb0aa664bb594efeae15ad7c557e912f9d079f59d184282e7af6d"),
}


class RuntimeError_(Exception):
    """Lỗi có lời giải thích cho người dùng."""


# ------------------------------------------------------------------ nhận diện game
def backend(game_dir: Path) -> str | None:
    """"mono" (BepInEx 5) | "il2cpp" (BepInEx 6) | None nếu không phải game Unity."""
    game_dir = Path(game_dir)
    if not any(game_dir.glob("*_Data")) or not (game_dir / "UnityPlayer.dll").exists():
        return None
    if (game_dir / "GameAssembly.dll").exists():
        return "il2cpp"
    if any(game_dir.glob("*_Data/Managed/Assembly-CSharp.dll")) or (game_dir / "MonoBleedingEdge").exists():
        return "mono"
    return None


def unsupported_reason(game_dir: Path) -> str:
    """Lý do game không dùng được chế độ này ("" = dùng được).

    Game Unity bị "cắt bớt mã" (managed stripping) thiếu thư viện .NET và cả hàm của Unity mà plugin cần:
    thử thực tế trên bản sao The Past Within thì BepInEx làm game văng ngay khi mở."""
    game_dir = Path(game_dir)
    be = backend(game_dir)
    if be is None:
        return "Chế độ này chỉ dùng được cho game Unity."
    if be == "mono":
        m = next(game_dir.glob("*_Data/Managed"), None)
        if m is None or not (m / "netstandard.dll").exists():
            return ("Game này đã bị nhà phát hành cắt bớt thư viện (Unity code stripping), plugin dịch không chạy "
                    "được: game sẽ văng. Hãy dùng cách dịch thường (sửa file, có sao lưu).")
    return ""


def status(game_dir: Path) -> str:
    """ "ours" (app đã cài) | "foreign" (đã có BepInEx / bản Việt hóa plugin khác) | "none"."""
    game_dir = Path(game_dir)
    if (game_dir / MANIFEST).exists():
        return "ours"
    if (game_dir / "BepInEx").exists() or (game_dir / "winhttp.dll").exists():
        return "foreign"
    return "none"


# ------------------------------------------------------------------ tải gói (ghim mã sha256)
def package_path(key: str, download: bool = True, opener=urllib.request.urlopen) -> Path:
    pkg = PACKAGES[key]
    d = tools_dir() / "runtime"
    d.mkdir(parents=True, exist_ok=True)
    p = d / pkg.name
    if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == pkg.sha256:
        return p
    if not download:
        raise RuntimeError_(f"Chưa có gói {pkg.name}.")
    req = urllib.request.Request(pkg.url, headers={"User-Agent": f"GameVietsub/{__version__}"})
    with opener(req, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != pkg.sha256:     # không đúng bản đã kiểm tra: không dùng
        raise RuntimeError_(f"Gói {pkg.name} tải về không khớp mã kiểm tra, đã hủy để an toàn.")
    p.write_bytes(data)
    return p


# ------------------------------------------------------------------ cài / gỡ
def _keep_xunity_file(name: str) -> bool:
    """Bỏ các bộ dịch online và chương trình .exe phụ của XUnity: app chỉ dùng file dịch + CustomTranslate."""
    low = name.replace("\\", "/").lower()
    if "/translators/" in low:
        return low.endswith("/translators/customtranslate.dll")
    return not low.endswith((".md", ".exe"))


def config_text(live: bool, strip_diacritics: bool = False, font: str = "", port: int = LIVE_PORT) -> str:
    post = "ReplaceHtmlEntities" + (";RemoveAllDiacritics" if strip_diacritics else "")
    return f"""[Service]
Endpoint={"CustomTranslate" if live else ""}
FallbackEndpoint=

[General]
Language=vi
FromLanguage=en

[Files]
Directory=Translation\\{{Lang}}\\Text
OutputFile=Translation\\{{Lang}}\\Text\\_AutoGeneratedTranslations.txt

[TextFrameworks]
EnableUGUI=True
EnableNGUI=True
EnableTextMeshPro=True
EnableTextMesh=True
EnableIMGUI=False

[Behaviour]
MaxCharactersPerTranslation=2500
EnableBatching=False
UseStaticTranslations=False
OverrideFont={font}
EnableUIResizing=True
TranslationPostProcessing={post}
HandleRichText=True
EnableSilentMode=True

[Custom]
Url=http://127.0.0.1:{port}/translate

[Migrations]
Enable=False
Tag=5.6.4
"""


def install(game_dir: Path, *, live: bool = True, strip_diacritics: bool = False, font: str = "",
            download: bool = True, opener=urllib.request.urlopen) -> list[str]:
    """Cài BepInEx + XUnity vào game; trả về danh sách file đã thêm. Không ghi đè file nào có sẵn."""
    game_dir = Path(game_dir)
    be = backend(game_dir)
    why = unsupported_reason(game_dir)
    if why:
        raise RuntimeError_(why)
    st = status(game_dir)
    if st == "foreign":
        raise RuntimeError_("Game đã có BepInEx hoặc một bản Việt hóa dạng plugin khác. Gỡ bản đó trước để "
                            "tránh hai bản chồng lên nhau.")
    if st == "ours":
        write_config(game_dir, live=live, strip_diacritics=strip_diacritics, font=font)
        return []
    keys = ("bepinex5", "xunity") if be == "mono" else ("bepinex6_il2cpp", "xunity_il2cpp")
    plan: dict[str, bytes] = {}
    for k in keys:
        z = zipfile.ZipFile(io.BytesIO(package_path(k, download, opener).read_bytes()))
        for i in z.infolist():
            name = i.filename.replace("\\", "/")
            if i.is_dir() or ".." in name.split("/") or name.startswith("/"):
                continue
            if k.startswith("xunity") and not _keep_xunity_file(name):
                continue
            if k.startswith("bepinex") and name.lower() in ("changelog.txt",):
                continue
            plan[name] = z.read(i)
    clash = [n for n in plan if (game_dir / n).exists()]
    if clash:
        raise RuntimeError_("Game đã có file trùng tên: " + ", ".join(clash[:5]))
    added = []
    try:
        for n, data in plan.items():
            p = game_dir / n
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            added.append(n)
    except OSError as e:                         # cài dở: gỡ lại phần đã chép
        for n in added:
            (game_dir / n).unlink(missing_ok=True)
        raise RuntimeError_(f"Không chép được vào thư mục game: {e}") from e
    manifest = {"backend": be, "installed": time.time(), "files": sorted(added + [MANIFEST]),
                "dirs": ["BepInEx"]}
    (game_dir / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    write_config(game_dir, live=live, strip_diacritics=strip_diacritics, font=font)
    return added


def write_config(game_dir: Path, **kw) -> None:
    p = Path(game_dir) / CONFIG_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(config_text(**kw), encoding="utf-8")


def uninstall(game_dir: Path) -> int:
    """Gỡ sạch những gì app đã cài (kể cả file BepInEx tạo ra khi chạy). Trả về số file đã xóa."""
    game_dir = Path(game_dir)
    mf = game_dir / MANIFEST
    if not mf.exists():
        raise RuntimeError_("Game này không có chế độ dịch khi chạy do app cài.")
    m = json.loads(mf.read_text(encoding="utf-8"))
    n = 0
    for f in m.get("files", []):
        p = game_dir / f
        if p.is_file():
            p.unlink()
            n += 1
    for d in m.get("dirs", []):                  # BepInEx/ chỉ do app tạo (đã kiểm tra lúc cài)
        p = game_dir / d
        if p.is_dir():
            n += sum(1 for x in p.rglob("*") if x.is_file())
            shutil.rmtree(p, ignore_errors=True)
    return n


# ------------------------------------------------------------------ file bản dịch
def escape(s: str) -> str:
    """Giống TextHelper.Encode của XUnity: \\ = xuống dòng, và "//" (kẻo bị coi là ghi chú cuối dòng)."""
    out, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch == "/" and i + 1 < len(s) and s[i + 1] == "/":
            out.append("\\/\\/")
            i += 2
            continue
        out.append({"\\": "\\\\", "=": "\\=", "\n": "\\n", "\r": "\\r"}.get(ch, ch))
        i += 1
    return "".join(out)


def unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n == "u" and i + 5 < len(s) + 0 and len(s) - i >= 6:
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            if n == "/":                                   # \/ giữ nguyên chữ "/" (XUnity giữ "\/", ta chỉ đọc lại)
                out.append("/")
            else:
                out.append({"n": "\n", "r": "\r", "=": "=", "\\": "\\"}.get(n, "\\" + n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _split_line(line: str) -> tuple[str, str] | None:
    i = 0
    while i < len(line):
        if line[i] == "\\":
            i += 2
            continue
        if line[i] == "=":
            return unescape(line[:i]), unescape(line[i + 1:])
        i += 1
    return None


def format_lines(pairs: dict[str, str]) -> str:
    lines = ["// GameVietsub: bản dịch cho chế độ dịch khi game chạy (Alt+T để bật/tắt tiếng Việt)"]
    for src, dst in pairs.items():
        src_s = src.strip()
        if not src_s or not dst or src_s == dst.strip():
            continue
        if src_s.startswith(("#", "r:", "sr:")):          # cú pháp đặc biệt của plugin: bỏ qua cho an toàn
            continue
        lines.append(f"{escape(src_s)}={escape(dst.strip())}")
    return "\n".join(lines) + "\n"


def read_translations(game_dir: Path) -> dict[str, str]:
    p = Path(game_dir) / TRANSLATION_FILE
    if not p.exists():
        return {}
    out = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("//"):
            continue
        kv = _split_line(line)
        if kv:
            out[kv[0]] = kv[1]
    return out


def write_translations(game_dir: Path, pairs: dict[str, str], merge: bool = True) -> int:
    """Ghi (gộp với) file bản dịch của plugin. Trả về tổng số câu trong file."""
    p = Path(game_dir) / TRANSLATION_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    allp = {**read_translations(game_dir), **pairs} if merge else dict(pairs)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(format_lines(allp), encoding="utf-8")
    tmp.replace(p)
    _prune_autogen(Path(game_dir))
    return len(allp)


def _prune_autogen(game_dir: Path) -> None:
    """Plugin tự lưu cả câu "dịch giống nguyên văn" (khi app chưa dịch được) và sẽ không hỏi lại nữa: xóa các
    dòng đó để lần sau (vd. đã nâng trần chi phí) câu được dịch thật."""
    p = game_dir / "BepInEx/Translation/vi/Text/_AutoGeneratedTranslations.txt"
    if not p.exists():
        return
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    keep = [l for l in lines if not ((kv := _split_line(l)) and kv[0].strip() == kv[1].strip())]
    if len(keep) != len(lines):
        p.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")


# ------------------------------------------------------------------ dịch khi đang chơi
_VI_CHARS = set("ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ")


def needs_translation(text: str) -> bool:
    """Câu đã là tiếng Việt, hay không có chữ cái (số, ký hiệu) thì không cần gửi AI."""
    low = text.lower()
    if sum(c.isalpha() and c.isascii() for c in low) < 2:
        return False
    return not any(c in _VI_CHARS for c in low)


class LiveServer:
    """Máy chủ nhỏ ở 127.0.0.1 cho plugin hỏi bản dịch câu mới gặp trong game.

    translate_many(list[str]) -> dict[str, str]: dịch theo lô (bộ nhớ dịch, từ điển, AI...). Các câu tới gần
    nhau được gom lại (đợi `gather` giây) để AI dịch một lần, rẻ và nhanh hơn từng câu.
    """

    def __init__(self, translate_many, on_new=lambda pairs: None, port: int = LIVE_PORT, gather: float = 1.2,
                 wait: float = 60.0):
        self.translate_many, self.on_new = translate_many, on_new
        self.port, self.gather, self.wait = port, gather, wait
        self._pending: dict[str, threading.Event] = {}
        self._done: dict[str, str | None] = {}
        self._lock = threading.Lock()
        self._kick = threading.Event()
        self._stop = threading.Event()
        self.httpd = None
        self.count = 0

    def start(self) -> None:
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                if u.path != "/translate":
                    self.send_error(404)
                    return
                text = urllib.parse.parse_qs(u.query).get("text", [""])[0]
                res = srv.request(text) if text.strip() else text
                if res is None:
                    self.send_error(503, "chua dich duoc")
                    return
                body = res.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._worker, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._kick.set()
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def request(self, text: str) -> str | None:
        with self._lock:
            if text in self._done:
                return self._done[text]
            ev = self._pending.get(text)
            if ev is None:
                ev = self._pending[text] = threading.Event()
        self._kick.set()
        ev.wait(self.wait)
        with self._lock:
            return self._done.get(text)

    def _worker(self) -> None:
        while not self._stop.is_set():
            self._kick.wait()
            self._kick.clear()
            if self._stop.is_set():
                break
            time.sleep(self.gather)                  # gom các câu hiện cùng lúc (cả màn hình hội thoại)
            with self._lock:
                batch = [t for t, ev in self._pending.items() if not ev.is_set()]
            if not batch:
                continue
            todo = [t for t in batch if needs_translation(t)]
            try:
                res = self.translate_many(todo) or {} if todo else {}
            except Exception:
                res = {}
            for t in batch:                          # không cần dịch: trả nguyên văn để plugin không hỏi lại
                if t not in todo:
                    res[t] = t
            new = {t: res[t] for t in todo if res.get(t) and res[t] != t}
            with self._lock:
                for t in batch:
                    if res.get(t):                       # chỉ nhớ câu dịch được; câu lỗi lần sau thử lại
                        self._done[t] = res[t]
                    ev = self._pending.pop(t, None)
                    if ev:
                        ev.set()
            if new:
                self.count += len(new)
                try:
                    self.on_new(new)
                except Exception:
                    pass
