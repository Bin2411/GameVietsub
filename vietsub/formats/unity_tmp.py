"""Font TextMeshPro (Unity): cho chữ tiếng Việt hiện được ở mọi font của game.

Font TMP là ảnh chữ dựng sẵn (SDF) kèm danh sách font dự phòng (m_FallbackFontAssetTable): chữ thiếu thì TMP tìm
trong các font dự phòng; font "động" (m_AtlasPopulationMode = 1) tự vẽ chữ lúc chạy từ file TTF nguồn
(m_SourceFontFile). Nhiều game đã có sẵn một font động đủ chữ Việt (Roboto, Noto Sans...) nhưng chỉ vài font dùng
nó làm dự phòng: font còn lại (font tiêu đề, nút bấm) hiện ô vuông thay cho chữ có dấu.

Cách sửa (chung cho mọi game TMP): trong mỗi file asset/bundle, font nào mà cả chuỗi dự phòng không có chữ Việt thì
thêm vào cuối danh sách dự phòng một font động cùng file có nguồn đủ chữ Việt. Chữ có sẵn vẫn vẽ bằng font gốc, chỉ
chữ thiếu (ệ, ơ, ư...) lấy từ font dự phòng.
"""
from __future__ import annotations

import io
from pathlib import Path

_SAMPLE = "ệơưđạỹẤỰ"
_PREFER = ("noto sans", "roboto", "notosans", "liberation", "arial", "open sans", "source sans")


def _covers_font(data: bytes) -> bool:
    if not data:
        return False
    try:
        from fontTools.ttLib import TTFont
        cmap = TTFont(io.BytesIO(data), lazy=True).getBestCmap() or {}
    except Exception:
        return False
    return all(ord(c) in cmap for c in _SAMPLE)


def _tmp_assets(env) -> dict[int, tuple[object, dict]]:
    """path_id -> (obj, typetree) của các TMP_FontAsset trong file."""
    out = {}
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            name = obj.peek_name() or ""
        except Exception:
            continue
        if "SDF" not in name and "TMP" not in name and "Font" not in name:
            continue
        try:
            d = obj.read_typetree()
        except Exception:
            continue
        if isinstance(d, dict) and "m_FallbackFontAssetTable" in d and "m_AtlasPopulationMode" in d:
            out[obj.path_id] = (obj, d)
    return out


def add_vi_fallbacks(env) -> list[str]:
    """Sửa env tại chỗ. -> tên các font đã thêm dự phòng."""
    assets = _tmp_assets(env)
    if not assets:
        return []
    fonts = {o.path_id: o for o in env.objects if o.type.name == "Font"}
    src_ok: dict[int, bool] = {}

    def source_covers(d) -> bool:
        ref = d.get("m_SourceFontFile") or {}
        pid = ref.get("m_PathID", 0)
        if ref.get("m_FileID", 0) != 0 or pid not in fonts:
            return False
        if pid not in src_ok:
            try:
                src_ok[pid] = _covers_font(bytes(fonts[pid].read().m_FontData or b""))
            except Exception:
                src_ok[pid] = False
        return src_ok[pid]

    def own(pid) -> bool:
        d = assets[pid][1]
        if d.get("m_AtlasPopulationMode") == 1 and source_covers(d):
            return True
        have = {c.get("m_Unicode") for c in d.get("m_CharacterTable", [])}
        return all(ord(c) in have for c in _SAMPLE)

    def chain(pid, seen) -> bool:
        if pid in seen or pid not in assets:
            return False
        seen.add(pid)
        if own(pid):
            return True
        for ref in assets[pid][1].get("m_FallbackFontAssetTable", []):
            if ref.get("m_FileID", 0) == 0 and chain(ref.get("m_PathID"), seen):
                return True
        return False

    donors = [pid for pid, (o, d) in assets.items() if d.get("m_AtlasPopulationMode") == 1 and source_covers(d)]
    if not donors:
        return []

    def rank(pid):
        n = (assets[pid][1].get("m_Name") or "").lower()
        return (next((i for i, p in enumerate(_PREFER) if p in n), len(_PREFER)), n)
    donor = min(donors, key=rank)
    # Xét font dự phòng trước font dùng nó (thứ tự sau): sửa một font ở cuối chuỗi là đủ cho mọi font phía trên.
    order, seen = [], set()

    def visit(pid):
        if pid in seen or pid not in assets:
            return
        seen.add(pid)
        for ref in assets[pid][1].get("m_FallbackFontAssetTable", []):
            if ref.get("m_FileID", 0) == 0:
                visit(ref.get("m_PathID"))
        order.append(pid)
    for pid in sorted(assets):
        visit(pid)
    changed = []
    for pid in order:
        obj, d = assets[pid]
        if pid == donor or chain(pid, set()):
            continue
        d["m_FallbackFontAssetTable"].append({"m_FileID": 0, "m_PathID": donor})
        obj.save_typetree(d)
        changed.append(d.get("m_Name") or str(pid))
    if changed:
        changed.append(f"(dự phòng: {assets[donor][1].get('m_Name')})")
    return changed


def font_files(data_dir: Path) -> list[Path]:
    """File có thể chứa font TMP: .assets ở thư mục _Data và bundle trong StreamingAssets."""
    out = sorted(data_dir.glob("*.assets"))
    sa = data_dir / "StreamingAssets"
    if sa.is_dir():
        out += sorted(p for p in sa.rglob("*.bundle") if p.stat().st_size < 400e6)
    return out


def patch_game(data_dirs: list[Path], backup, log=lambda m: None) -> int:
    """Thêm font dự phòng có chữ Việt cho các font TMP thiếu; sao lưu file trước khi ghi. -> số file đã sửa."""
    from .unity import UnityPy, _load, _save_env
    if not UnityPy:
        return 0
    n = 0
    for d in data_dirs:
        for f in font_files(d):
            try:
                env = _load(f)
                if not any(o.type.name == "Font" for o in env.objects):
                    continue                    # font động cần file TTF nguồn trong cùng file
                changed = add_vi_fallbacks(env)
                if not changed:
                    continue
                backup.backup(f)
                _save_env(env, f)
                backup.record_written(f)
                n += 1
                log(f"Font TextMeshPro trong {f.name}: thêm font dự phòng có chữ Việt cho {', '.join(changed)}")
            except Exception as e:
                log(f"Không sửa được font TextMeshPro trong {f.name}: {e}")
    return n
