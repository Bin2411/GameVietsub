"""Tối ưu chi phí: gộp chuỗi khác số, nhận diện tên riêng, đưa tên riêng vào prompt."""
import json

from vietsub.config import Settings
from vietsub.optimize import find_proper_names, is_name_only, number_template
from vietsub.pipeline import Pipeline
from vietsub.tm import TranslationMemory
from vietsub.translator import GameContext, build_system_prompt
from conftest import FakeTranslator


def test_number_template_keeps_existing_placeholders_and_skips_words():
    t, nums = number_template("⟦0⟧ deals 25 damage for 3.5 seconds")
    assert t == "⟦0⟧ deals ⟦1⟧ damage for ⟦2⟧ seconds" and nums == ["25", "3.5"]
    assert number_template("Play in 2D with MP3 x2 v1.2")[1] == []      # số dính chữ: không đụng
    assert number_template("1,000 Geo")[1] == ["1,000"]


def test_proper_names_need_mid_sentence_use_and_never_lowercase():
    texts = ["You should talk to Hornet now.", "You can ask Hornet about the bell.", "Then follow Hornet home.",
             "Use your Stamina wisely.", "Low stamina slows you.", "Restore Stamina here.", "More Stamina."]
    names = find_proper_names(texts)
    assert "Hornet" in names and "Stamina" not in names                # có dạng viết thường -> không phải tên
    titles = ["Lead Animation Director", "Senior Animation Artist", "Animation Team Lead"]
    assert find_proper_names(titles) == []                             # dòng credits viết hoa mọi từ
    assert is_name_only("Hornet", {"Hornet"}) and not is_name_only("Hornet's needle is sharp", {"Hornet"})
    assert "Hornet" in build_system_prompt(GameContext("G", names=["Hornet"]))


def test_pipeline_sends_one_template_for_numbered_strings(tmp_path):
    root = tmp_path / "g"; root.mkdir()
    data = {f"lvl{i}": f"Reach level {i} to unlock" for i in range(1, 21)}
    data.update(a="Talk to Hornet at the gate.", b="Then ask Hornet again.", c="You must find Hornet quickly.")
    (root / "strings_en.json").write_text(json.dumps(data), encoding="utf-8")
    fake = FakeTranslator()
    pl = Pipeline("G", root, "g", Settings(budget_usd=5), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=fake, log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    sent = [it for _, b in plan.batches for it in b]
    assert sum(1 for it in sent if "level" in it.core) == 1             # 20 chuỗi -> 1 mẫu
    assert "Hornet" in plan.system_prompt
    rep = pl.translate(plan)
    assert rep.translated == 23 and rep.failed == 0
    assert plan.items["Reach level 17 to unlock"].translation == "VI:Reach level 17 to unlock"
    sent_texts = [i["text"] for _, items in fake.calls for i in items]
    assert "Reach level ⟦0⟧ to unlock" in sent_texts and not any("17" in t for t in sent_texts)
    pl.apply(plan)
    out = json.loads((root / "strings_en.json").read_text(encoding="utf-8"))
    assert out["lvl5"] == "VI:Reach level 5 to unlock" and out["lvl20"] == "VI:Reach level 20 to unlock"


def test_compare_models_and_choose(tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from vietsub import compare
    root = tmp_path / "g"; root.mkdir()
    data = {f"k{i}": (f"Line number {i} of the story goes here, friend." if i % 2 else f"Menu {chr(65 + i)}")
            for i in range(30)}
    (root / "text_en.json").write_text(json.dumps(data), encoding="utf-8")
    fake = FakeTranslator(usd_per_batch=0.001)
    pl = Pipeline("G", root, "g", Settings(budget_usd=5), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=fake, log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    samples = compare.pick_samples([it for _, b in plan.batches for it in b])
    assert 1 <= len(samples) <= 12 and any(s.kind == "short" for s in samples)
    costs = {m: compare.projected(pl, plan, m) for m, _ in compare.MODELS}
    assert costs["claude-haiku-5-5"] < costs["claude-sonnet-5-5"] < costs["claude-opus-5-5"]
    res = compare.run_compare(pl, plan, samples)
    assert [r.model for r in res] == [m for m, _ in compare.MODELS] and len(fake.calls) == 3
    assert all(t and t.startswith("VI:") for t in res[0].translations)
    before = sum(len(b) for _, b in plan.batches)
    compare.choose_model(pl, plan, samples, res[0])
    assert {m for m, _ in plan.batches} == {"claude-haiku-5-5"}
    assert sum(len(b) for _, b in plan.batches) == before - len(samples)   # câu đã dịch thử không trả tiền lại
    assert all(s.translation for s in samples)


def test_fix_generated_string_array_nodes():
    from types import SimpleNamespace as N
    from vietsub.formats.unity import fix_string_arrays
    nodes = [N(m_Level=0, m_Type="TermData", m_Name="data"),
             N(m_Level=1, m_Type="string", m_Name="Term"), N(m_Level=2, m_Type="Array", m_Name="Array"),
             N(m_Level=3, m_Type="int", m_Name="size"), N(m_Level=3, m_Type="char", m_Name="data"),
             N(m_Level=1, m_Type="string", m_Name="Languages"), N(m_Level=2, m_Type="Array", m_Name="Array"),
             N(m_Level=3, m_Type="int", m_Name="size"), N(m_Level=3, m_Type="string", m_Name="data")]
    fix_string_arrays(nodes)
    assert nodes[1].m_Type == "string" and nodes[5].m_Type == "vector"     # string[] -> vector, string giữ nguyên
