"""Nhận diện engine của game và các file chứa chữ."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from collections import Counter

from .formats import fromsoft, larian, ue_pak
from .formats import unity as unity_mod
from .formats.base import Handler
from .formats.generic import FORMATS, GenericHandler, xml_has_vietnamese
from .lang import language_of_name
from .formats.renpy import RenpyHandler, renpy_script_files
from .formats.rpgmaker import RpgMakerHandler, rpgmaker_data_files
from .formats.unreal import LocresHandler
from .fonts import FONT_EXTS, find_font_files

_LOC_NAME = re.compile(r"(loc|lang|text|string|dialog|i18n|l10n|translation|english|\ben\b|_en\b|en_us|subtitle|message)", re.I)
_SKIP_DIRS = {"__pycache__", "MonoBleedingEdge", "Plugins", "D3D12", "Redist", "_CommonRedist", "directx",
              "vcredist", "dotnet", "EasyAntiCheat", "BattlEye", "saves", "save", "cache", "logs", "crashpad",
              # mod bên thứ ba và trình nạp mod: không phải chữ gốc của game
              "Mods", "mods", "BepInEx", "MelonLoader", "cached_mods", "SMAPI"}


@dataclass
class Target:
    path: Path
    handler: Handler


@dataclass
class EngineInfo:
    engine: str
    root: Path
    targets: list[Target] = field(default_factory=list)
    fonts: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)       # thông tin
    warnings: list[str] = field(default_factory=list)    # hạn chế / việc người dùng cần làm
    paks: list[Path] = field(default_factory=list)       # Unreal .pak cần repak
    flags: set[str] = field(default_factory=set)         # "vi": game đã có tiếng Việt


def _walk(root: Path, max_depth: int = 6):
    stack = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            for p in d.iterdir():
                if p.is_dir():
                    if depth < max_depth and p.name not in _SKIP_DIRS:
                        stack.append((p, depth + 1))
                else:
                    yield p
        except OSError:
            continue


def _head(p: Path, n: int) -> bytes:
    try:
        with p.open("rb") as f:
            return f.read(n)
    except OSError:
        return b""


def _path_language(p: Path, stop: Path) -> str | None:
    """Ngôn ngữ của file theo tên file hoặc tên thư mục chứa nó (French.json, Localization/de/ui.json...)."""
    for part in [p.stem, *[q.name for q in p.parents if q != stop and stop in q.parents]]:
        lang = language_of_name(part, strict=True)
        if lang:
            return lang
    return None


def _loose_text_targets(root: Path, limit_mb: float = 20, info: "EngineInfo | None" = None) -> list[Target]:
    out = []
    for p in _walk(root):
        ext = p.suffix.lower()
        if ext not in FORMATS and ext != ".locres":
            continue
        lang = _path_language(p, root)
        if lang == "vi" and info is not None and "vi" not in info.flags:
            info.flags.add("vi")
            info.notes.append(f"Game đã có sẵn tiếng Việt: {p.name}")
        if lang in ("other", "vi"):
            continue  # chỉ dịch từ tiếng Anh
        if ext in FORMATS and (_LOC_NAME.search(p.stem) or lang == "en") and p.stat().st_size < limit_mb * 1e6:
            if ext == ".xml" and info is not None and "vi" not in info.flags:
                try:
                    if xml_has_vietnamese(p.read_text(encoding="utf-8", errors="ignore")):
                        info.flags.add("vi")
                        info.notes.append(f"Game đã có sẵn tiếng Việt trong {p.name}")
                except OSError:
                    pass
            out.append(Target(p, GenericHandler()))
        elif ext == ".locres" and p.stat().st_size < limit_mb * 1e6:
            out.append(Target(p, LocresHandler()))
    return out


def detect(root: Path) -> EngineInfo:
    root = Path(root)
    info = _detect(root)
    if any((root / d).exists() for d in ("EasyAntiCheat", "BattlEye", "EasyAntiCheat_EOS")):
        info.warnings.append("Game có hệ thống chống gian lận. Sửa file có thể khiến game không chạy được "
                             "hoặc bị khóa tài khoản khi chơi online. Chỉ nên dùng cho chế độ chơi đơn.")
    return info


def _detect(root: Path) -> EngineInfo:
    names = {p.name.lower() for p in root.iterdir()} if root.is_dir() else set()

    # ---------------- Ren'Py
    if (root / "renpy").is_dir() and (root / "game").is_dir():
        info = EngineInfo("Ren'Py", root)
        game = root / "game"
        scripts = renpy_script_files(game)
        info.targets = [Target(p, RenpyHandler()) for p in scripts]
        if not scripts:
            if list(game.glob("*.rpa")) or list(game.rglob("*.rpyc")):
                info.warnings.append("Game chỉ có file .rpa/.rpyc, không có .rpy. Cần giải nén bằng unrpa "
                                     "và dịch ngược bằng unrpyc trước, rồi quét lại.")
        info.fonts = [p for p in find_font_files(game) if "tl" not in p.parts]
        info.notes.append("Font mặc định của Ren'Py (DejaVuSans) có đủ chữ tiếng Việt.")
        info.targets += [t for t in _loose_text_targets(game, info=info) if t.path.suffix != ".rpy"]
        return info

    # ---------------- FromSoftware (Sekiro, Dark Souls 3...): chỉ khi đã có bản Việt hóa dạng Mod Engine
    fs_game = fromsoft.fromsoft_game(root)
    if fs_game:
        info = EngineInfo(f"FromSoftware ({fs_game})", root)
        msgs = fromsoft.modengine_msg_files(root)
        info.targets = [Target(p, fromsoft.FmgBundleHandler()) for p in msgs]
        if msgs:
            info.notes.append("Game đang dùng bản Việt hóa dạng Mod Engine (thư mục mods): app chỉ dịch nốt phần "
                              "còn sót và sửa trong thư mục mods, không đụng vào gói dữ liệu của game.")
        else:
            info.warnings.append("Chữ của game FromSoftware nằm trong gói dữ liệu mã hóa, app chưa đọc được. Nếu "
                                 "có bản Việt hóa dạng Mod Engine, hãy cài vào game rồi quét lại: app sẽ dịch nốt "
                                 "những câu bản đó còn sót.")
        return info

    # ---------------- Larian (Baldur's Gate 3, Divinity: Original Sin 2)
    if larian.english_paks(root):
        info = EngineInfo("Larian (LSPK)", root)
        if not larian.available():
            info.warnings.append("Thiếu thư viện lz4 nên chưa đọc được gói .pak của Larian.")
            return info
        info.targets = [Target(p, larian.LarianLocaHandler()) for p in larian.english_paks(root)]
        info.notes.append("Chữ tiếng Anh nằm trong Localization/English.pak; app dựng lại gói này khi ghi.")
        return info

    # ---------------- RPG Maker MV / MZ
    for data_dir, kind in ((root / "www" / "data", "RPG Maker MV"), (root / "data", "RPG Maker MZ")):
        if (data_dir / "System.json").exists():
            if kind.endswith("MZ") and not (root / "js" / "rmmz_core.js").exists() and (root / "js" / "rpg_core.js").exists():
                kind = "RPG Maker MV"
            info = EngineInfo(kind, root)
            info.targets = [Target(p, RpgMakerHandler()) for p in rpgmaker_data_files(data_dir)]
            info.fonts = find_font_files(data_dir.parent / "fonts") if (data_dir.parent / "fonts").is_dir() else []
            info.notes.append("Chữ tiếng Việt thường dài hơn tiếng Anh; vài hộp thoại có thể bị tràn chữ.")
            return info
    if any(n.endswith((".rvdata2", ".rvdata", ".rxdata")) for n in names) or (root / "Data").is_dir() and \
            any((root / "Data").glob("*.rvdata2")):
        info = EngineInfo("RPG Maker VX Ace/VX/XP", root)
        info.warnings.append("Định dạng Ruby Marshal (.rvdata2/.rxdata) chưa được hỗ trợ ở bản này.")
        return info

    # ---------------- Unity
    data_dirs = [p for p in root.iterdir() if p.is_dir() and p.name.endswith("_Data")] if root.is_dir() else []
    if "unityplayer.dll" in names or any((d / "globalgamemanagers").exists() or (d / "data.unity3d").exists()
                                         for d in data_dirs):
        info = EngineInfo("Unity", root)
        if "gameassembly.dll" in names:
            info.notes.append("Unity IL2CPP.")
        for d in data_dirs:
            info.targets += _loose_text_targets(d / "StreamingAssets", info=info) if (d / "StreamingAssets").is_dir() else []
            assets = [p for p in d.glob("*.assets")] + [p for p in d.glob("data.unity3d")]
            if (d / "StreamingAssets").is_dir():
                assets += [p for p in (d / "StreamingAssets").rglob("*.bundle")
                           if _LOC_NAME.search(p.stem) and p.stat().st_size < 200e6]
            if unity_mod.available():
                info.targets += [Target(p, unity_mod.UnityAssetsHandler()) for p in assets
                                 if p.stat().st_size < 1.5e9]
            else:
                info.warnings.append("Chưa cài thư viện UnityPy nên chỉ đọc được file chữ rời.")
            ac = d / "Managed" / "Assembly-CSharp.dll"
            if ac.exists() and b"I2.Loc" in ac.read_bytes():
                info.notes.append("Game dùng I2 Localization.")
        info.warnings.append("Nếu game dùng font TextMeshPro không có dấu tiếng Việt, hãy bật tùy chọn "
                             "\"bỏ dấu\" hoặc dùng công cụ thay font riêng cho Unity.")
        return info

    # ---------------- Unreal
    # ---------------- RE Engine (Capcom: Resident Evil, Monster Hunter, PRAGMATA...): gói .pak bắt đầu bằng "KPKA"
    re_paks = [p for p in root.glob("*.pak") if _head(p, 4) == b"KPKA"]
    if re_paks:
        info = EngineInfo("RE Engine (Capcom)", root)
        info.warnings.append("Gói .pak của RE Engine (KPKA, tên file băm, có mục mã hóa) chưa được hỗ trợ ở bản này.")
        return info

    paks = [p for p in _walk(root) if p.suffix.lower() == ".pak"]
    if paks or any(p.suffix.lower() == ".uproject" for p in root.iterdir() if p.is_file()) or \
            (root / "Engine" / "Binaries").is_dir():
        info = EngineInfo("Unreal Engine", root)
        info.targets = [t for t in _loose_text_targets(root, info=info) if isinstance(t.handler, LocresHandler)]
        if any(p.suffix.lower() == ".utoc" for p in _walk(root)):
            info.notes.append("Game dùng IoStore (UE5); file .locres vẫn nằm trong .pak.")
        sources, pak_notes = ue_pak.find_english_locres(paks, root)
        info.notes += pak_notes
        if sources:
            dirs = Counter(s.pak.parent for s in sources.values())
            patch = dirs.most_common(1)[0][0] / ue_pak.PATCH_NAME
            info.targets.append(Target(patch, ue_pak.UnrealPakHandler(sources, root)))
            info.notes.append(f"Đọc {len(sources)} file .locres tiếng Anh trong gói .pak; bản dịch được ghi vào "
                              f"gói vá {ue_pak.PATCH_NAME} (xóa gói này là về bản gốc).")
        elif paks:
            info.paks = paks
            info.warnings.append("Chưa lấy được file chữ: gói .pak bị mã hóa AES" if pak_notes else
                                 "Gói .pak không có file .locres tiếng Anh: chữ của game có thể nằm trong "
                                 "DataTable/StringTable (.uasset), bản này chưa hỗ trợ.")
        info.warnings.append("Font của Unreal nằm trong .pak; nếu chữ có dấu hiện ô vuông, hãy bật \"bỏ dấu\".")
        return info

    # ---------------- Godot
    if any(p.suffix.lower() == ".pck" for p in root.iterdir() if p.is_file()) or (root / "project.godot").exists():
        info = EngineInfo("Godot", root)
        info.targets = _loose_text_targets(root, info=info)
        if not (root / "project.godot").exists():
            info.warnings.append("Dữ liệu Godot nằm trong file .pck. Cần giải nén bằng GDRE Tools rồi trỏ app vào "
                                 "thư mục đã giải nén; sau đó đóng gói lại.")
        info.fonts = find_font_files(root)
        return info

    # ---------------- Các engine chưa hỗ trợ
    if "data.win" in names:
        info = EngineInfo("GameMaker", root)
        info.warnings.append("GameMaker (data.win) chưa được hỗ trợ ở bản này.")
        return info
    if any(n.endswith(".xp3") for n in names):
        info = EngineInfo("Kirikiri", root)
        info.warnings.append("Kirikiri (.xp3) chưa được hỗ trợ ở bản này.")
        return info

    # ---------------- Không rõ: tìm file chữ rời
    info = EngineInfo("Không rõ engine", root)
    info.targets = _loose_text_targets(root, info=info)
    info.fonts = [p for p in find_font_files(root) if p.suffix.lower() in FONT_EXTS]
    if not info.targets:
        info.warnings.append("Không tìm thấy file chữ dạng rời (json/csv/xml/po/ini/locres).")
    return info
