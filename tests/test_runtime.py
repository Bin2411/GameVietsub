"""Chế độ "Không sửa file game": cài/gỡ BepInEx + XUnity, file bản dịch, dịch khi đang chơi."""
import hashlib
import io
import urllib.request
import zipfile

import pytest

from vietsub import runtime as R


def _zip(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


@pytest.fixture
def fake_packages(monkeypatch):
    be = _zip({"winhttp.dll": b"MZ", "doorstop_config.ini": "x", "changelog.txt": "c",
               "BepInEx/core/BepInEx.dll": b"MZ"})
    xu = _zip({"BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.Core.dll": b"MZ",
               "BepInEx/plugins/XUnity.AutoTranslator/Translators/GoogleTranslate.dll": b"MZ",
               "BepInEx/plugins/XUnity.AutoTranslator/Translators/CustomTranslate.dll": b"MZ",
               "BepInEx/plugins/XUnity.AutoTranslator/Translators/FullNET/Lec.ExtProtocol.exe": b"MZ",
               "BepInEx/plugins/README (AutoTranslator).md": "r"})
    data = {"bepinex5": be, "xunity": xu, "bepinex6_il2cpp": be, "xunity_il2cpp": xu}
    monkeypatch.setattr(R, "PACKAGES", {k: R.Package(f"{k}.zip", f"https://example.invalid/{k}.zip",
                                                     hashlib.sha256(v).hexdigest()) for k, v in data.items()})

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    return lambda req, timeout=0: Resp(data[req.full_url.rsplit("/", 1)[1][:-4]])


def make_unity(tmp_path, il2cpp=False):
    g = tmp_path / "Game"
    (g / "Game_Data" / "Managed").mkdir(parents=True)
    (g / "UnityPlayer.dll").write_bytes(b"MZ")
    (g / "Game.exe").write_bytes(b"MZ")
    if il2cpp:
        (g / "GameAssembly.dll").write_bytes(b"MZ")
    else:
        (g / "Game_Data" / "Managed" / "Assembly-CSharp.dll").write_bytes(b"MZ")
        (g / "Game_Data" / "Managed" / "netstandard.dll").write_bytes(b"MZ")
    return g


def test_escape_round_trip():
    for s in ["a=b", "line1\nline2", "http://x.com", "back\\slash", "tab\there", "Chào bạn!", "r\r\nn"]:
        assert R._split_line(R.escape(s) + "=" + R.escape("v=1")) == (s, "v=1"), s
    assert R.escape("a//b") == "a\\/\\/b"


def test_install_write_uninstall(tmp_path, fake_packages):
    g = make_unity(tmp_path)
    before = {p for p in g.rglob("*")}
    assert R.backend(g) == "mono" and R.status(g) == "none"
    added = R.install(g, live=True, opener=fake_packages)
    assert R.status(g) == "ours" and (g / "winhttp.dll").exists()
    names = " ".join(added)
    assert "CustomTranslate.dll" in names and "GoogleTranslate" not in names and ".exe" not in names
    assert "changelog" not in names and ".md" not in names
    cfg = (g / R.CONFIG_FILE).read_text(encoding="utf-8")
    assert "Endpoint=CustomTranslate" in cfg and "Language=vi" in cfg and "127.0.0.1" in cfg
    R.write_translations(g, {"New Game": "Trò chơi mới", "Hello=World": "Chào=Thế giới"})
    R.write_translations(g, {"Quit": "Thoát"})                       # gộp, không mất câu cũ
    assert R.read_translations(g) == {"New Game": "Trò chơi mới", "Hello=World": "Chào=Thế giới", "Quit": "Thoát"}
    (g / "BepInEx" / "LogOutput.log").write_text("log")             # file BepInEx tạo ra khi chạy
    R.uninstall(g)
    assert {p for p in g.rglob("*")} == before and R.status(g) == "none"


def test_refuse_foreign_and_non_unity(tmp_path, fake_packages):
    g = make_unity(tmp_path)
    (g / "BepInEx").mkdir()                                          # đã có bản Việt hóa plugin khác (vd. NguyeZ)
    with pytest.raises(R.RuntimeError_):
        R.install(g, opener=fake_packages)
    stripped = make_unity(tmp_path / "s")                           # thư viện bị cắt bớt: plugin làm game văng
    (stripped / "Game_Data" / "Managed" / "netstandard.dll").unlink()
    assert R.unsupported_reason(stripped)
    with pytest.raises(R.RuntimeError_):
        R.install(stripped, opener=fake_packages)
    other = tmp_path / "NotUnity"; other.mkdir()
    assert R.backend(other) is None
    with pytest.raises(R.RuntimeError_):
        R.install(other, opener=fake_packages)


def test_bad_download_hash_rejected(tmp_path, fake_packages, monkeypatch):
    monkeypatch.setitem(R.PACKAGES, "bepinex5", R.Package("bepinex5.zip", "https://example.invalid/bepinex5.zip",
                                                          "0" * 64))
    with pytest.raises(R.RuntimeError_):
        R.install(make_unity(tmp_path), opener=fake_packages)


def test_live_server_batches_and_answers():
    calls, saved = [], []

    def tr(texts):
        calls.append(list(texts))
        return {t: "VI:" + t for t in texts if t != "skip"}

    srv = R.LiveServer(tr, saved.append, port=0, gather=0.2, wait=10)
    srv.start()
    port = srv.httpd.server_address[1]
    import threading
    results = {}

    def get(t):
        u = f"http://127.0.0.1:{port}/translate?from=en&to=vi&text=" + urllib.request.quote(t)
        try:
            results[t] = urllib.request.urlopen(u, timeout=10).read().decode("utf-8")
        except Exception as e:
            results[t] = type(e).__name__

    ths = [threading.Thread(target=get, args=(t,)) for t in ("Hello", "Open the door", "skip", "Bắt Đầu", "100")]
    for t in ths: t.start()
    for t in ths: t.join()
    srv.stop()
    assert results["Hello"] == "VI:Hello" and results["Open the door"] == "VI:Open the door"
    assert results["skip"] == "HTTPError"                            # chưa dịch được: plugin giữ tiếng Anh
    assert results["Bắt Đầu"] == "Bắt Đầu" and results["100"] == "100"        # đã là tiếng Việt / số: không gửi AI
    assert len(calls) == 1 and sorted(calls[0]) == ["Hello", "Open the door", "skip"]   # gom một lô
    assert saved and set(saved[0]) == {"Hello", "Open the door"}


def test_pipeline_runtime_apply_and_live(tmp_path, fake_packages, monkeypatch):
    from conftest import FakeTranslator
    from vietsub.config import Settings
    from vietsub.formats.base import TextUnit
    from vietsub.detect import EngineInfo
    from vietsub.pipeline import Pipeline
    from vietsub.tm import TranslationMemory
    g = make_unity(tmp_path)
    monkeypatch.setattr(R, "package_path", lambda k, d=True, o=None, _p=R.package_path: _p(k, d, fake_packages))
    pl = Pipeline("G", g, "g", Settings(budget_usd=5), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=FakeTranslator(), log=lambda *_: None)
    units = [TextUnit(g / "x", str(i), s) for i, s in enumerate(["New Game", "The gate is sealed by old magic."])]
    plan = pl.plan(EngineInfo("Unity", g), units)
    rep = pl.apply_runtime(plan, pl.translate(plan))
    tr = R.read_translations(g)
    assert rep.files_written == 1 and tr["New Game"] == "Trò chơi mới"
    assert tr["The gate is sealed by old magic."].startswith("VI:")
    res, spent = pl.translate_texts(["  The gate is sealed by old magic.", "A brand new line appears here."])
    assert res["  The gate is sealed by old magic."] == "  " + tr["The gate is sealed by old magic."]  # bộ nhớ dịch
    assert res["A brand new line appears here."].startswith("VI:") and spent > 0
