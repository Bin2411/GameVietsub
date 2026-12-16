"""Câu phổ biến (menu, nút, câu thoại ngắn) dịch bằng từ điển: không tốn token."""
from vietsub import common_phrases as C


def test_lookup_whole_sentence_only():
    assert C.lookup("New Game") == "Trò chơi mới"
    assert C.lookup("  Continue  ") == "Tiếp tục"
    assert C.lookup("NEW GAME") == "TRÒ CHƠI MỚI"
    assert C.lookup("Thanks!") == "Cảm ơn!"
    assert C.lookup("Continue?") == "Tiếp tục?"
    assert C.lookup("Loading...") == "Đang tải..."
    assert C.lookup("Okay") == "Được"
    # câu dài / có ngữ cảnh: để AI dịch
    assert C.lookup("Continue the fight, Hornet") is None
    assert C.lookup("Fire") is None and C.lookup("") is None


def test_plan_uses_dictionary_before_ai(tmp_path):
    from vietsub.config import Settings
    from vietsub.detect import EngineInfo
    from vietsub.formats.base import TextUnit
    from vietsub.pipeline import Pipeline
    from vietsub.tm import TranslationMemory
    units = [TextUnit("f", str(i), s) for i, s in enumerate(
        ["New Game", "Continue", "Options", "Quit", "Yes", "No", "Thank you!",
         "The old king sealed the gate with the blood of his own son."])]
    pl = Pipeline("G", tmp_path, "g", Settings(), tm=TranslationMemory(tmp_path / "tm.sqlite"), log=lambda *_: None)
    plan = pl.plan(EngineInfo("Unity", tmp_path), units)
    assert plan.from_dict == 7 and plan.estimate.items == 1          # chỉ câu thoại dài cần AI
    assert plan.items["Thank you!"].translation == "Cảm ơn!"


def test_proper_names_kept_but_english_words_translated():
    from vietsub import optimize as O
    vocab = O.corpus_vocab(["the pilgrims of Pharloom sing", "a huge flea jumps"])
    names = {"Hornet"}
    keep = lambda s: O.is_proper_name(s, names, vocab)
    for s in ["Brushflit", "Pharloom", "Tipp of Bellhart", "Hornet", "Skarrsinger Karmelita"]:
        assert keep(s), s
    for s in ["Winter", "Huge Flea", "Congratulations", "Special Thanks", "Localisation", "Master Volume",
              "TRADE", "Hello there!", "Grow or die!", "Wisp Thicket"]:
        assert not keep(s), s


def test_official_vietnamese_fills_only_gaps(tmp_path):
    """Game có sẵn bản tiếng Việt chính thức (thiếu vài câu): chỉ gửi AI phần thiếu, thuật ngữ chính thức vào prompt."""
    import json
    from vietsub.config import Settings
    from vietsub.pipeline import Pipeline
    from vietsub.tm import TranslationMemory
    from conftest import FakeTranslator
    g = tmp_path / "Game"
    loc = g / "Game_Data" / "StreamingAssets" / "LanguageFiles"
    loc.mkdir(parents=True)
    en = {"NewGame": "New Game", "Cyclops": "Cyclops", "Peeper": "Peeper",
          "CyclopsDesc": "The Cyclops is a large submarine that can carry the Peeper samples you collect.",
          "Tip": "Press any button to continue", "Hint": "Avoid the Peeper schools near the reef at night."}
    vi = dict(en, NewGame="Chơi mới", Cyclops="Tàu ngầm Cyclops", Peeper="Cá mỏ chim",
              CyclopsDesc="Cyclops là tàu ngầm lớn có thể chở mẫu Cá mỏ chim bạn thu thập.")
    (loc / "English.json").write_text(json.dumps(en), encoding="utf-8")
    (loc / "Vietnamese.json").write_text(json.dumps(vi), encoding="utf-8")
    pl = Pipeline("G", g, "g-off", Settings(), tm=TranslationMemory(tmp_path / "tm.sqlite"),
                  translator=FakeTranslator(), log=lambda *_: None)
    info, units = pl.scan()
    plan = pl.plan(info, units)
    assert plan.from_official == 4
    todo = {it.core for _, b in plan.batches for it in b}
    assert todo == {"Avoid the Peeper schools near the reef at night."} or \
        todo == {"Avoid the Peeper schools near the reef at night.", "Press any button to continue"}
    assert "Peeper = Cá mỏ chim" in plan.system_prompt
    assert "Cyclops = Tàu ngầm Cyclops" not in plan.system_prompt     # không xuất hiện trong câu còn phải dịch
    assert plan.items["Cyclops"].translation == "Tàu ngầm Cyclops"
