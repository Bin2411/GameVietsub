"""Font TextMeshPro: font thiếu chữ Việt được thêm font động (nguồn đủ chữ Việt) cùng file làm dự phòng."""
from types import SimpleNamespace

from vietsub import vi_fonts
from vietsub.formats import unity_tmp


class Obj:
    def __init__(self, pid, kind, name="", tree=None, font=b""):
        self.path_id, self.type, self._name, self.tree, self._font = pid, SimpleNamespace(name=kind), name, tree, font
        self.saved = False

    def peek_name(self):
        return self._name

    def read_typetree(self):
        return self.tree

    def save_typetree(self, d):
        self.tree, self.saved = d, True

    def read(self):
        return SimpleNamespace(m_FontData=self._font, m_Name=self._name)


def tmp(pid, name, mode, src=0, fallbacks=(), chars=""):
    return Obj(pid, "MonoBehaviour", name, {
        "m_Name": name, "m_AtlasPopulationMode": mode, "m_SourceFontFile": {"m_FileID": 0, "m_PathID": src},
        "m_FallbackFontAssetTable": [{"m_FileID": 0, "m_PathID": f} for f in fallbacks],
        "m_CharacterTable": [{"m_Unicode": ord(c)} for c in chars]})


def test_title_font_gets_vietnamese_fallback():
    vi = vi_fonts.font_bytes()
    objs = [
        Obj(1, "Font", "Roboto", font=vi),
        Obj(2, "Font", "Pixel", font=b"not a font"),
        tmp(10, "Roboto SDF_F", 1, src=1),                       # font động đủ chữ Việt
        tmp(11, "Body SDF", 0, fallbacks=[10], chars="abc"),     # đã có dự phòng đủ chữ: giữ nguyên
        tmp(12, "Title SDF_F", 1, src=2),                        # font động nguồn thiếu chữ Việt
        tmp(13, "Title SDF", 0, fallbacks=[12], chars="abc"),    # font tiêu đề: thiếu
    ]
    env = SimpleNamespace(objects=objs)
    changed = unity_tmp.add_vi_fallbacks(env)
    by = {o.path_id: o for o in objs}
    assert changed[0] == "Title SDF_F" and len(changed) == 2           # sửa cuối chuỗi là đủ cho Title SDF
    assert {"m_FileID": 0, "m_PathID": 10} in by[12].tree["m_FallbackFontAssetTable"]
    assert not by[11].saved and not by[13].saved and not by[10].saved


def test_no_vietnamese_source_no_change():
    objs = [Obj(2, "Font", "Pixel", font=b"x"), tmp(12, "Title SDF_F", 1, src=2), tmp(13, "Title SDF", 0, [12])]
    assert unity_tmp.add_vi_fallbacks(SimpleNamespace(objects=objs)) == []
