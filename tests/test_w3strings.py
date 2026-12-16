"""The Witcher 3 .w3strings: bản cũ (UTF-16) và Remastered (UTF-8)."""
import io

import pytest

from vietsub.formats.w3strings import EN_KEY, W3Strings, W3StringsHandler, read_bit6, write_bit6


@pytest.mark.parametrize("n", [0, 1, 63, 64, 100, 8191, 96978, 6342216, 2 ** 20 + 7])
def test_bit6_roundtrip(n):
    assert read_bit6(io.BytesIO(write_bit6(n))) == n


@pytest.mark.parametrize("wide", [True, False])
def test_roundtrip_and_handler(tmp_path, wide):
    w = W3Strings(164, EN_KEY, {1185681: "Basket of carrots", 7: "Northerners - whaddaya got…"}, [(123, 7)], wide)
    src = tmp_path / "content0" / "en.w3strings"
    src.parent.mkdir()
    src.write_bytes(w.dump())
    back = W3Strings.load(src.read_bytes())
    assert (back.strings, back.keys, back.wide) == (w.strings, w.keys, wide)
    h = W3StringsHandler([src])
    units = h.extract(tmp_path / "mod" / "en.w3strings")
    assert sorted(u.source for u in units) == sorted(w.strings.values())
    out = tmp_path / "mod" / "en.w3strings"
    assert h.write(out, units, {"Basket of carrots": "Giỏ cà rốt"})
    assert W3Strings.load(out.read_bytes()).strings == {1185681: "Giỏ cà rốt"}
