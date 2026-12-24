"""PHẦN TEST - tính năng: đọc nhãn một từ trong bản ghi nhiều ngôn ngữ của Unity (vd. Settings, Language của Ori).
Sẽ xóa sau khi người dùng xác nhận tính năng đã hoàn chỉnh. Dữ liệu tự tạo, không dùng dữ liệu game."""
import struct

from vietsub.formats.unity import _aligned_string as S, language_labels, raw_strings

HEAD = b"\0" * 28
RES = ["Resolution", "Résolution", "Risoluzione", "Auflösung", "Resolución", "解像度"]
LANG = ["Language", "Langue", "Lingua", "Sprache", "Idioma", "言語"]


def _rec(*langs):
    return struct.pack("<i", len(langs)) + b"".join(S(s) for rec in langs for s in rec)


def _words(raw):
    return [s for _a, _b, s in raw_strings(raw)]


def test_single_word_label():
    raw = HEAD + S("resolutionTextMessageProvider") + _rec(RES) + b"\0" * 12
    assert _words(raw) == ["Resolution"]
    a, b, _ = language_labels(raw)[0]
    assert raw[a:b] == S("Resolution")


def test_several_records():
    assert _words(HEAD + S("twoLabels") + _rec(RES, LANG)) == ["Resolution", "Language"]


def test_technical_names_are_ignored():
    names = ["Idle", "Walk", "Jump", "Attack", "Death", "Spawn"]
    assert _words(HEAD + S("states") + _rec(names)) == []                 # danh sách tên ASCII: không phải bản dịch
    assert _words(HEAD + S("short") + _rec(["Idle", "Café"])) == []       # quá ít ngôn ngữ


def test_sentence_still_found_once():
    rec = ["Press any key to continue", "Appuyez sur une touche", "Premi un tasto", "Drücke eine Taste", "Pulsa", "押す"]
    assert _words(HEAD + S("pressAnyKey") + _rec(rec)).count(rec[0]) == 1


def test_label_with_slash():
    rec = ["GRAB/GLIDE", "SAISIR/PLANER", "AFFERRA/PLANA", "GREIFEN/GLEITEN", "AGARRAR", "つかむ"]
    assert _words(HEAD + S("grabGlide") + _rec(rec)) == ["GRAB/GLIDE"]
