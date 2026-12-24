import json
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

# Chặn mạng cho cả phiên test, kể cả luồng nền còn chạy sau khi test của nó đã xong (monkeypatch lúc đó đã gỡ).
_getaddrinfo = socket.getaddrinfo


def _local_only(host, *args, **kwargs):
    if host in (None, "", "localhost", "127.0.0.1", "::1"):
        return _getaddrinfo(host, *args, **kwargs)
    raise OSError("mạng bị tắt trong test")


socket.getaddrinfo = _local_only


@pytest.fixture(autouse=True)
def app_home(tmp_path, monkeypatch):
    home = tmp_path / "apphome"
    monkeypatch.setenv("GAMEVIETSUB_HOME", str(home))
    from vietsub import sources                       # test không gọi Nexus / Steam Community thật

    def offline(*_a, **_k):
        raise OSError("mạng bị tắt trong test")
    monkeypatch.setattr(sources, "_get", offline)
    monkeypatch.setattr(sources, "_post_json", offline)
    from vietsub import freshness, news
    monkeypatch.setattr(freshness, "_get", offline)
    monkeypatch.setattr(news, "_fetch", offline)
    return home


class FakeTranslator:
    """Giả lập Claude: thêm tiền tố 'VI:' và giữ nguyên ký hiệu bảo vệ. Tính phí cố định mỗi lô."""

    def __init__(self, usd_per_batch=0.01, drop_placeholder_ids=()):
        self.calls = []
        self.usd = usd_per_batch
        self.drop = set(drop_placeholder_ids)

    def translate(self, model, system, items):
        from vietsub.translator import BatchResult

        self.calls.append((model, items))
        out = {}
        for it in items:
            t = it["text"]
            if it["text"] in self.drop:
                t = t.replace("⟦0⟧", "")
            out[it["id"]] = "VI:" + t
        return BatchResult(out, self.usd, model, 100, 100, "end_turn")


@pytest.fixture
def fake_translator():
    return FakeTranslator()


def make_rpgmaker_mz(root: Path) -> Path:
    (root / "js").mkdir(parents=True)
    (root / "js" / "rmmz_core.js").write_text("//")
    data = root / "data"
    data.mkdir()
    (data / "System.json").write_text(json.dumps({
        "gameTitle": "Dragon Quest Lite", "currencyUnit": "G", "elements": ["", "Physical", "Fire"],
        "skillTypes": ["", "Magic"], "weaponTypes": ["", "Sword"], "armorTypes": ["", "Shield"],
        "equipTypes": ["", "Weapon"],
        "terms": {"basic": ["Level", "Lv"], "commands": ["Fight", "Escape", None, "Item"],
                  "params": ["Max HP"], "messages": {"actionFailure": "There was no effect on %1!",
                                                     "alwaysDash": "Always Dash"}},
    }))
    (data / "Actors.json").write_text(json.dumps([None, {"id": 1, "name": "Reid", "nickname": "The Brave",
                                                         "profile": "A young swordsman from the village."}]))
    (data / "Items.json").write_text(json.dumps([None, {"id": 1, "name": "Potion",
                                                        "description": "Restores 100 HP to one ally."}]))
    (data / "Map001.json").write_text(json.dumps({"displayName": "Dark Forest", "events": [None, {
        "id": 1, "pages": [{"list": [
            {"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, "Elder"]},
            {"code": 401, "indent": 0, "parameters": ["Welcome, \\N[1]!"]},
            {"code": 401, "indent": 0, "parameters": ["The forest is dangerous at night."]},
            {"code": 102, "indent": 0, "parameters": [["Tell me more", "Goodbye"], 1, 0, 2, 0]},
            {"code": 402, "indent": 0, "parameters": [0, "Tell me more"]},
            {"code": 0, "indent": 1, "parameters": []},
            {"code": 0, "indent": 0, "parameters": []},
        ]}]}]}))
    (root / "fonts").mkdir()
    return root
