"""Nhận diện engine của game và các file chứa chữ."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from collections import Counter

from .formats import (addressables, dotnet_res, fromsoft, godot, klei, larian, sjson_text, sms_wad, ue_iostore,
                      ue_pak, w3strings, xnb)
from .formats import unity as unity_mod
from .formats import air_xml, frostbite, naughtydog, northlight, re_msg, sqlite_text
from .formats.base import Handler
from .formats.generic import FORMATS, GenericHandler, xml_has_vietnamese
from . import profiles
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

_SAVE_DIRS = {"saved", "savedata", "savegames", "webcache", "ebwebview", "user data"}   # dữ liệu người chơi, trình duyệt nhúng
_SQLITE_NOTE = ("Chữ nằm trong cơ sở dữ liệu SQLite (bảng mã câu → nội dung). App sửa cột tiếng Anh tại chỗ (có sao lưu, "
                "khôi phục được); trong game chọn ngôn ngữ English. Hãy thoát game trước khi ghi.")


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
        if ext in sqlite_text.SQLITE_EXTS:
            if _SAVE_DIRS.intersection(d.lower() for d in p.relative_to(root).parts) or not sqlite_text.is_sqlite(p):
                continue
        elif ext not in FORMATS and ext != ".locres":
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
        elif ext in sqlite_text.SQLITE_EXTS and p.stat().st_size < 1e9 and sqlite_text.has_text(p):
            out.append(Target(p, sqlite_text.SqliteTextHandler()))
            if info is not None and _SQLITE_NOTE not in info.notes:
                info.notes.append(_SQLITE_NOTE)
    return out


def detect(root: Path) -> EngineInfo:
    root = Path(root)
    info = _detect(root)
    if any((root / d).exists() for d in ("EasyAntiCheat", "BattlEye", "EasyAntiCheat_EOS", "AntiCheatExpert")) or \
            any(root.glob("*/Binaries/Win64/AntiCheatExpert")):      # ACE nằm cạnh file exe của game Unreal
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

    # ---------------- Adobe AIR / Flash: bảng dịch XML nhiều ngôn ngữ cạnh file .swf (họ game Rusty Lake)
    if any(n.endswith(".swf") for n in names):
        xmls = air_xml.translation_files(root)
        if xmls:
            info = EngineInfo("Adobe AIR (Flash)", root)
            from .formats.base import read_text
            if any(air_xml.has_vietnamese(read_text(p).text) for p in xmls):
                info.flags.add("vi")
                info.notes.append("Game đã có sẵn tiếng Việt chính thức (cột Vietnamese trong bảng dịch): chọn "
                                  "tiếng Việt trong phần cài đặt của game, không cần dịch.")
                return info
            from .formats import air_sign
            locked = air_sign.program_locked(root)
            handler = air_xml.AirXmlHandler(root, plain=locked)
            info.targets = [Target(p, handler) for p in xmls]
            slot = air_xml.slot_tag(read_text(xmls[0]).text)
            if slot:
                info.notes.append(f"Khi chọn English game dùng chữ tiếng Anh có sẵn trong chương trình; bản dịch được "
                                  f"ghi thêm vào cột {slot.capitalize()}: trong game chọn ngôn ngữ "
                                  f"\"{air_xml.SLOT_NAMES.get(slot.lower(), slot)}\" để thấy tiếng Việt.")
            if locked:
                info.notes.append("Giấy phép Adobe AIR (HARMAN) của game khóa file .swf chứa font, không "
                                  "thêm được chữ có dấu, nên bản dịch được ghi KHÔNG DẤU; gói được ký lại để game "
                                  "chấp nhận file đã sửa.")
            else:
                info.notes.append("Bảng dịch XML của game Flash: bản dịch ghi vào cột tiếng Anh (trong game chọn "
                                  "English); font nhúng trong file .swf thiếu chữ có dấu thì app tự thêm (có sao lưu).")
            return info

    # ---------------- FromSoftware (Sekiro, Dark Souls 3...): chỉ khi đã có bản Việt hóa dạng Mod Engine
    fs_game = fromsoft.fromsoft_game(root)
    if fs_game:
        info = EngineInfo(f"FromSoftware ({fs_game})", root)
        msgs = fromsoft.modengine_msg_files(root)
        loose = [] if msgs else fromsoft.loose_msg_files(root)
        if msgs:
            info.targets = [Target(p, fromsoft.FmgBundleHandler()) for p in msgs]
        else:                               # một đối tượng chung: thêm dấu vào font một lần sau khi ghi
            handler = fromsoft.FmgBundleHandler(root)
            info.targets = [Target(p, handler) for p in loose]
        if msgs:
            info.notes.append("Game đang dùng bản Việt hóa dạng Mod Engine (thư mục mods): app chỉ dịch nốt phần "
                              "còn sót và sửa trong thư mục mods, không đụng vào gói dữ liệu của game.")
        elif loose:
            info.notes.append("Dữ liệu game đã được giải nén (thư mục msg): app sửa trực tiếp các gói chữ tiếng Anh "
                              f"trong {loose[0].parent.relative_to(root).as_posix()} (có sao lưu, khôi phục được); "
                              "trong game chọn ngôn ngữ English.")
            info.notes.append("Font tiếng Anh của game (font/english/*.ccm + .tpf) thiếu chữ có dấu: khi ghi, app tự "
                              "ghép thêm chữ tiếng Việt vào font từ các chữ và dấu sẵn có.")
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
                                         or (d / "mainData").exists() or (d / "level0").exists()   # Unity 4-5 cũ
                                         for d in data_dirs):
        info = EngineInfo("Unity", root)
        if "gameassembly.dll" in names:
            info.notes.append("Unity IL2CPP.")
        for d in data_dirs:
            info.targets += _loose_text_targets(d / "StreamingAssets", info=info) if (d / "StreamingAssets").is_dir() else []
            assets = [p for p in d.glob("*.assets")] + [p for p in d.glob("data.unity3d")]
            assets += [p for p in d.glob("level*") if re.fullmatch(r"level\d+", p.name)]   # cảnh: chữ gắn trong cảnh
            if (d / "StreamingAssets").is_dir():
                assets += [p for p in (d / "StreamingAssets").rglob("*.bundle")
                           if _LOC_NAME.search(p.stem) and p.stat().st_size < 200e6]
            if unity_mod.available():
                info.targets += [Target(p, unity_mod.UnityAssetsHandler(raw=True)) for p in assets
                                 if p.stat().st_size < 1.5e9]
                aa = d / "StreamingAssets" / "aa"
                if (aa / "catalog.json").exists():     # Addressables: bundle tên băm, tìm bảng chữ qua mục lục
                    have = {t.path for t in info.targets}
                    found, crc = addressables.text_bundles(aa)
                    info.targets += [Target(p, unity_mod.UnityAssetsHandler(sheets=True, raw=True)) for p in found
                                     if p not in have and p.stat().st_size < 400e6]
                    if crc:
                        info.warnings.append(f"{crc} bundle chữ có kiểm tra CRC nên app không sửa được.")
            else:
                info.warnings.append("Chưa cài thư viện UnityPy nên chỉ đọc được file chữ rời.")
            ac = d / "Managed" / "Assembly-CSharp.dll"
            if ac.exists() and b"I2.Loc" in ac.read_bytes():
                info.notes.append("Game dùng I2 Localization.")
        uh = next((t.handler for t in info.targets if isinstance(t.handler, unity_mod.UnityAssetsHandler)), None)
        if uh is not None:                  # một lần sau khi ghi: thêm font dự phòng có chữ Việt cho font TMP thiếu
            uh.font_dirs = data_dirs
            info.notes.append("Font TextMeshPro thiếu chữ có dấu sẽ được thêm font dự phòng có chữ Việt (font động "
                              "sẵn có của game) khi ghi.")
        info.warnings.append("Nếu game dùng font TextMeshPro không có dấu tiếng Việt, hãy bật tùy chọn "
                             "\"bỏ dấu\" hoặc dùng công cụ thay font riêng cho Unity.")
        return info

    # ---------------- Unreal
    # ---------------- RE Engine (Capcom: Resident Evil, Monster Hunter, PRAGMATA...): gói .pak bắt đầu bằng "KPKA"
    re_paks = [p for p in root.glob("*.pak") if _head(p, 4) == b"KPKA"]
    if re_paks:
        info = EngineInfo("RE Engine (Capcom)", root)
        where = re_msg.installed_vietnamese(root)
        if where:
            info.flags.add("vi")
            info.notes.append(f"Game đã có bản Việt hóa cài sẵn ({where}): cột tiếng Anh của file chữ đã là tiếng "
                              "Việt. App không sửa bản này.")
            return info
        info.warnings.append("Gói .pak của RE Engine (KPKA, tên file băm) chưa được hỗ trợ ghi ở bản này.")
        return info

    # ---------------- Naughty Dog (The Last of Us Part I...): build/pc/main/*.psarc nén Oodle
    if naughtydog.main_dir(root):
        info = EngineInfo("Naughty Dog (PSARC)", root)
        a = naughtydog.text_archive(root)
        if a is None:
            info.warnings.append("Không đọc được gói PSARC (cần thư viện oo2core_*_win64.dll của game) hoặc không "
                                 "thấy text2/eng.* trong gói.")
            return info
        info.targets = [Target(a.path, naughtydog.NaughtyDogHandler(root))]
        lang = naughtydog.victim_language(a)
        info.notes.append("Chữ ở text2/eng.* trong gói PSARC (nén Oodle, dùng thư viện có sẵn của game). Gói không còn "
                          f"chỗ trống trong mục lục nên bản dịch mượn chỗ của bảng chữ '{lang}': khi đã Việt hóa, "
                          f"ngôn ngữ '{lang}' trong game tạm hiện tiếng Anh; khôi phục sẽ trả lại như cũ.")
        return info

    # ---------------- Northlight (Remedy: Control...): gói .rmdp + chỉ mục .bin
    rmdp_dirs = [d for d in (root, root / "data_packfiles") if d.is_dir() and any(d.glob("*.rmdp"))]
    if rmdp_dirs:
        info = EngineInfo("Northlight (Remedy)", root)
        idx = sorted({b for b, _ in northlight.english_tables(root)})
        for b in idx:
            t = northlight.NorthlightHandler(root)._table(b)
            if t and northlight.has_vietnamese(t[2]):
                info.flags.add("vi")
                info.notes.append("Bảng chữ tiếng Anh đã có tiếng Việt: app chỉ dịch nốt câu còn tiếng Anh.")
        handler = northlight.NorthlightHandler(root)
        info.targets = [Target(b, handler) for b in idx]
        if idx:
            info.notes.append("Chữ nằm trong string_table.bin của gói tiếng Anh; bản dịch được nối vào cuối gói "
                              "(khôi phục = cắt gói về kích thước gốc). Font SDF và font giao diện được thêm chữ Việt.")
        else:
            info.warnings.append("Không tìm thấy string_table.bin tiếng Anh trong các gói .rmdp.")
        return info

    # ---------------- Frostbite (EA: Dead Space 2023...): Data/layout.toc + mục lục nhị phân + cas
    if frostbite.is_frostbite(root):
        info = EngineInfo("Frostbite (EA)", root)
        try:
            handler = frostbite.FrostbiteHandler(root)
            tocs = frostbite.loc_tocs(handler.lay)
        except (OSError, ValueError, KeyError) as e:
            info.warnings.append(f"Không đọc được layout.toc của Frostbite: {e}")
            return info
        tocs = [t for t in tocs if handler.tables(t)]
        if not tocs:
            info.warnings.append("Không tìm thấy bảng chữ tiếng Anh (loctext/en.toc) hoặc dữ liệu nén kiểu chưa hỗ "
                                 "trợ (Oodle).")
            return info
        if any(frostbite.has_vietnamese(t.strings) for toc in tocs for _, t in handler.tables(toc)):
            info.flags.add("vi")
            info.notes.append("Bảng chữ tiếng Anh đã có tiếng Việt: app chỉ dịch nốt câu còn tiếng Anh.")
        info.targets = [Target(t, handler) for t in tocs]
        info.notes.append("Chữ nằm trong res bảng chữ của loctext/en.toc (nén zstd trong cas). Bản dịch được ghi "
                          "đè tại chỗ trong cas, file .toc có chữ ký giữ nguyên. Font TTF giao "
                          "diện được thêm chữ Việt. Steam 'Verify integrity' sẽ trả lại bản gốc.")
        return info

    paks = [p for p in _walk(root) if p.suffix.lower() == ".pak"]
    if paks or any(p.suffix.lower() == ".uproject" for p in root.iterdir() if p.is_file()) or \
            (root / "Engine" / "Binaries").is_dir():
        info = EngineInfo("Unreal Engine", root)
        info.targets = [t for t in _loose_text_targets(root, info=info)
                        if isinstance(t.handler, (LocresHandler, sqlite_text.SqliteTextHandler))]
        utocs = [p for p in _walk(root) if p.suffix.lower() == ".utoc"]
        if utocs:
            info.notes.append("Game dùng IoStore (UE5); file .locres vẫn nằm trong .pak.")
        sources, pak_notes = ue_pak.find_english_locres(paks, root)
        info.notes += pak_notes
        assets = ue_pak.find_text_assets(paks)
        for d in sorted({p.parent for p in utocs}):
            assets += ue_iostore.find_io_text_assets(d)
        if sources or assets:
            dirs = Counter(s.pak.parent for s in [*sources.values(), *assets])
            patch = dirs.most_common(1)[0][0] / ue_pak.PATCH_NAME
            info.targets.append(Target(patch, ue_pak.UnrealPakHandler(sources, root, assets)))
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
    pcks = godot.find_pck(root) if root.is_dir() else []
    if pcks or (root / "project.godot").exists():
        info = EngineInfo("Godot", root)
        info.targets = _loose_text_targets(root, info=info)
        info.targets += [Target(p, godot.GodotPckHandler()) for p in pcks if p.stat().st_size < 4e9]
        if pcks:
            info.notes.append("Đọc file dịch (.translation) tiếng Anh trong gói .pck của Godot; bản dịch được nối "
                              "vào cuối gói (file gốc được sao lưu trước).")
        info.fonts = find_font_files(root)
        return info

    # ---------------- REDengine 3 (The Witcher 3): content/**/en.w3strings
    if (root / "content" / "content0").is_dir() and w3strings.english_files(root):
        info = EngineInfo("REDengine 3 (The Witcher 3)", root)
        target = root / "mods" / "modGameVietsub" / "content" / "en.w3strings"
        info.targets = [Target(target, w3strings.W3StringsHandler(w3strings.english_files(root)))]
        info.notes.append("Bản dịch được ghi thành mod \"modGameVietsub\" trong thư mục mods của game "
                          "(đè lên chữ tiếng Anh, xóa thư mục mod là về bản gốc). Chọn ngôn ngữ chữ English.")
        return info

    # ---------------- Klei (Don't Starve Together): strings.pot trong scripts.zip
    if (root / "data" / "databundles" / "scripts.zip").exists() and klei.dst_pot(root):
        info = EngineInfo("Klei (Don't Starve)", root)
        target = root / "mods" / "GameVietsub" / "vietnamese.po"
        info.targets = [Target(target, klei.KleiPoHandler(root))]
        info.notes.append("Bản dịch được ghi thành mod ngôn ngữ \"GameVietsub\" trong thư mục mods của game; "
                          "vào game: Mods > bật GameVietsub (mod chỉ chạy ở máy bạn).")
        return info

    # ---------------- Santa Monica Studio (God of War): exec/wad/<nền tảng>/r_lang_<mã>.wad, mục MSGS_TXT
    wads = sms_wad.lang_wads(root)
    en_wad = next((p for p in wads if p.stem.lower() == "r_lang_en"), None)
    if en_wad:
        info = EngineInfo("Santa Monica Studio (WAD)", root)
        vi = sms_wad.vietnamese_wad(root)
        handler = sms_wad.SmsWadHandler(vi[1] if vi else None, vi[0].name if vi else "")
        info.targets = [Target(en_wad, handler)]
        info.notes.append("Chữ nằm trong exec/wad/.../r_lang_en.wad (mục MSGS_TXT). App sửa file này tại chỗ (có sao "
                          "lưu, khôi phục được); trong game chọn ngôn ngữ English.")
        info.notes.append("Font tiếng Anh của game thiếu chữ có dấu: khi ghi, app tự ghép thêm chữ tiếng Việt vào các "
                          "font SMF trong cùng file (từ các dấu sẵn có của font).")
        return info

    # ---------------- Supergiant Games (Hades, Hades II, Pyre, Transistor): Content/Game/Text/en/*.en.sjson
    sg_files = sjson_text.english_files(root)
    if sg_files:
        info = EngineInfo("Supergiant (SJSON)", root)
        modded = sjson_text.has_vietnamese(sg_files)
        handler = sjson_text.SjsonTextHandler(root, modded)
        info.targets = [Target(p, handler) for p in sg_files]
        info.notes.append("Chữ nằm trong Content/Game/Text/en/*.en.sjson (văn bản thường). App sửa các file tiếng Anh "
                          "tại chỗ (có sao lưu, khôi phục được) và thêm chữ có dấu vào font tiếng Anh của game; "
                          "trong game chọn ngôn ngữ English.")
        if modded:
            info.flags.add("vi")
            info.notes.append("File tiếng Anh của game đã bị một bản Việt hóa khác sửa tại chỗ: app chỉ thấy các câu "
                              "còn tiếng Anh. Muốn dịch lại từ đầu, kiểm tra tệp game trên Steam để lấy lại bản gốc.")
        info.fonts = find_font_files(root)
        return info

    # ---------------- XNA / MonoGame / FNA: Content/**/*.xnb (mọi game), hồ sơ game chọn bộ ghi theo hệ mod
    prof = profiles.match(root)
    writer = (prof or {}).get("writer")
    if writer == "relogic_resource_pack":           # Terraria: chữ là JSON nhúng trong exe, ghi Resource Pack
        info = EngineInfo("XNA/FNA (ReLogic)", root)
        pack = dotnet_res.terraria_pack_dir() / "pack.json"
        info.targets = [Target(pack, dotnet_res.DotnetJsonResourceHandler(root / "Terraria.exe"))]
        info.notes.append("Chữ của Terraria nằm trong Terraria.exe. Bản dịch được ghi thành gói tài nguyên "
                          f"\"GameVietsub\" ({pack.parent}); vào game: Workshop > Resource Packs để bật, "
                          "rồi chọn ngôn ngữ English.")
        return info
    content = xnb.xna_content(root)
    if content:
        rules = xnb.XnbRules.from_profile(prof)
        if writer == "smapi_content_patcher":       # Stardew: SMAPI + Content Patcher, không sửa file game
            info = EngineInfo(f"MonoGame ({prof['name']})", root)
            target = root / "Mods" / "[CP] GameVietsub" / "content.json"
            info.targets = [Target(target, xnb.XnbContentPatcherHandler(content, rules))]
            info.notes.append("Bản dịch được ghi thành gói Content Patcher \"[CP] GameVietsub\" trong thư mục Mods "
                              "(không sửa file game), kèm font có dấu do app tạo. Cần SMAPI + Content Patcher; trong game chọn "
                              "ngôn ngữ \"TIẾNG VIỆT\" (nút do app thêm vào menu ngôn ngữ).")
            if not (root / "Mods" / "ContentPatcher").is_dir():
                info.warnings.append("Chưa thấy SMAPI/Content Patcher trong thư mục Mods: cần cài để bản dịch có hiệu lực.")
            others = [d.name for d in (root / "Mods").glob("*") if d.is_dir() and "vietnam" in d.name.lower()]
            if others:
                info.notes.append(f"Đã có mod Việt hóa khác ({', '.join(others)}); bản dịch của app chỉ hiện khi "
                                  "chọn đúng nút \"TIẾNG VIỆT\" của app. Nếu game đang ở ngôn ngữ của mod đó, chọn ENGLISH "
                                  "trước rồi mới chọn nút của app (game không đổi thẳng giữa hai ngôn ngữ do mod thêm).")
            return info
        info = EngineInfo("XNA/MonoGame/FNA", root)
        handler = xnb.XnbHandler(content, rules)    # một đối tượng chung: thêm dấu vào font một lần sau khi ghi
        info.targets = [Target(f, handler) for f in rules.files(content)]
        info.notes.append("Game XNA/MonoGame: app sửa trực tiếp các file .xnb chứa chữ (có sao lưu, khôi phục "
                          "được) và thêm chữ có dấu vào font của game.")
        if prof:
            info.notes.append(f"Dùng hồ sơ riêng của {prof['name']}.")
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
        info.warnings.append("Không tìm thấy file chữ dạng rời (json/csv/xml/po/ini/locres/sqlite).")
    return info
