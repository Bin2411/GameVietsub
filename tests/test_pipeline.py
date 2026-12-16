import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from vietsub.config import Settings
from vietsub.detect import detect
from vietsub.pipeline import Pipeline
from vietsub.steam import list_games, parse_vdf
from vietsub.tm import TranslationMemory
from vietsub.translator import Translator, build_request
from conftest import FakeTranslator, make_rpgmaker_mz


def _digest(root: Path):
    return {p.relative_to(root).as_posix(): hashlib.md5(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_steam_library(tmp_path):
    steam = tmp_path / "Steam"
    lib2 = tmp_path / "Games"
    (steam / "steamapps" / "common" / "Alpha").mkdir(parents=True)
    (lib2 / "steamapps" / "common" / "Beta Game").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n'
        '\t\t"apps"\n\t\t{\n\t\t\t"20"\t\t"1"\n\t\t}\n\t}\n}\n'
        % (str(steam).replace("\\", "\\\\"), str(lib2).replace("\\", "\\\\")))
    (steam / "steamapps" / "appmanifest_10.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"10"\n\t"name"\t\t"Alpha"\n\t"installdir"\t\t"Alpha"\n}\n')
    (lib2 / "steamapps" / "appmanifest_20.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"20"\n\t"name"\t\t"Beta Game"\n\t"installdir"\t\t"Beta Game"\n}\n')
    games = list_games(steam)
    assert [(g.appid, g.name) for g in games] == [("10", "Alpha"), ("20", "Beta Game")]
    assert parse_vdf('"a" { "b" "c\\"d" }') == {"a": {"b": 'c"d'}}


def test_detect_engines(tmp_path):
    rp = tmp_path / "rp"
    (rp / "renpy").mkdir(parents=True)
    (rp / "game").mkdir()
    (rp / "game" / "script.rpy").write_text('label start:\n    "Hello world."\n')
    assert detect(rp).engine == "Ren'Py" and len(detect(rp).targets) == 1
    assert detect(make_rpgmaker_mz(tmp_path / "mz")).engine == "RPG Maker MZ"
    un = tmp_path / "un"
    (un / "Game_Data" / "StreamingAssets").mkdir(parents=True)
    (un / "UnityPlayer.dll").write_bytes(b"")
    (un / "Game_Data" / "StreamingAssets" / "localization_en.json").write_text('{"a": "Hello there"}')
    (un / "Game_Data" / "StreamingAssets" / "localization_fr.json").write_text('{"a": "Bonjour"}')
    info = detect(un)
    assert info.engine == "Unity" and [t.path.name for t in info.targets if t.path.suffix == ".json"] == ["localization_en.json"]
    ue = tmp_path / "ue"
    (ue / "MyGame" / "Content" / "Paks").mkdir(parents=True)
    (ue / "MyGame" / "Content" / "Paks" / "pakchunk0-Windows.pak").write_bytes(b"x")
    assert detect(ue).engine == "Unreal Engine" and detect(ue).warnings


def test_full_run_backup_restore_and_memory(tmp_path):
    root = make_rpgmaker_mz(tmp_path / "game")
    before = _digest(root)
    s = Settings(budget_usd=5)
    tm = TranslationMemory(tmp_path / "tm.sqlite")
    fake = FakeTranslator()
    pl = Pipeline("Dragon", root, "dragon", s, tm=tm, translator=fake, log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    assert plan.from_tm == 0 and plan.estimate.usd > 0
    models = {m for m, _ in plan.batches}
    assert models == {"claude-haiku-5-5", "claude-opus-5-5"}  # ngắn -> Haiku, dài -> Opus
    rep = pl.translate(plan)
    rep = pl.apply(plan, rep)
    assert rep.failed == 0 and rep.files_written == 4
    m = json.loads((root / "data" / "Map001.json").read_text(encoding="utf-8"))
    lines = [c["parameters"][0] for c in m["events"][1]["pages"][0]["list"] if c["code"] == 401]
    assert lines[0] == "VI:Welcome, \\N[1]!"  # mã điều khiển giữ nguyên
    sysj = json.loads((root / "data" / "System.json").read_text(encoding="utf-8"))
    assert sysj["terms"]["messages"]["actionFailure"] == "VI:There was no effect on %1!"
    assert sysj["terms"]["commands"][2] is None
    # Lần chạy thứ hai: mọi chuỗi đã nằm trong bộ nhớ dịch, không tốn lô nào.
    pl2 = Pipeline("Dragon", root, "dragon", s, tm=tm, translator=fake, log=lambda *_: None)
    pl.restore()
    assert _digest(root) == before
    info2, units2 = pl2.scan()
    plan2 = pl2.plan(info2, units2)
    assert plan2.batches == [] and plan2.from_tm + plan2.from_dict + plan2.kept_names == len(plan2.items)


def test_budget_stop(tmp_path):
    root = make_rpgmaker_mz(tmp_path / "game")
    s = Settings(budget_usd=0.0005, batch_max_items=2)
    fake = FakeTranslator(usd_per_batch=0.0001)
    pl = Pipeline("Dragon", root, "dragon", s, tm=TranslationMemory(tmp_path / "tm.sqlite"), translator=fake,
                  log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    rep = pl.translate(plan, workers=1)
    assert rep.stopped_by_budget and rep.skipped_budget > 0
    assert rep.spent_usd <= s.budget_usd


def test_placeholder_damage_is_retried(tmp_path):
    root = make_rpgmaker_mz(tmp_path / "game")
    fake = FakeTranslator(drop_placeholder_ids={"There was no effect on ⟦0⟧!"})
    pl = Pipeline("Dragon", root, "dragon", Settings(), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=fake, log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    rep = pl.translate(plan)
    assert rep.failed == 1  # hỏng ký hiệu cả 2 lần -> giữ nguyên tiếng Anh thay vì làm hỏng game
    assert plan.items["There was no effect on %1!"].translation is None


def test_renpy_rpyc_removed_and_restored(tmp_path):
    rp = tmp_path / "rp"
    (rp / "renpy").mkdir(parents=True)
    (rp / "game").mkdir()
    (rp / "game" / "script.rpy").write_text('label start:\n    e "Hello world, friend."\n')
    (rp / "game" / "script.rpyc").write_bytes(b"compiled")
    before = _digest(rp)
    pl = Pipeline("RP", rp, "rp", Settings(), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=FakeTranslator(), log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    pl.apply(plan, pl.translate(plan))
    assert not (rp / "game" / "script.rpyc").exists()
    assert 'e "VI:Hello world, friend."' in (rp / "game" / "script.rpy").read_text(encoding="utf-8")
    pl.restore()
    assert _digest(rp) == before


def test_request_shapes_and_fallbacks():
    sent = []

    class Msgs:
        def create(self, **kw):
            sent.append(("plain", kw))
            return _msg()

    class BetaMsgs:
        def create(self, **kw):
            sent.append(("beta", kw))
            return _msg()

    def _msg():
        return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"translations":[{"id":"0","text":"Chào"}]}')],
                               usage=SimpleNamespace(input_tokens=100, output_tokens=50, cache_creation_input_tokens=0,
                                                     cache_read_input_tokens=900),
                               stop_reason="end_turn", model="claude-opus-5-5")

    client = SimpleNamespace(messages=Msgs(), beta=SimpleNamespace(messages=BetaMsgs()))
    tr = Translator(Settings(), client=client)
    r = tr.translate("claude-opus-5-5", "sys", [{"id": "0", "text": "Hello"}])
    assert r.translations == {"0": "Chào"} and r.usd > 0
    kind, kw = sent[-1]
    assert kind == "beta" and kw["fallbacks"] == "default" and "thinking" not in kw
    assert kw["output_config"]["effort"] == "low" and kw["system"][0]["cache_control"]["type"] == "ephemeral"
    tr.translate("claude-haiku-5-5", "sys", [{"id": "0", "text": "Hello"}])
    kind, kw = sent[-1]
    assert kind == "plain" and kw["thinking"] == {"type": "disabled"}
    req = build_request("claude-sonnet-5-5", "sys", [])
    assert req["thinking"] == {"type": "between_tools"}
