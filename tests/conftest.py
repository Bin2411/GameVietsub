import atexit
import json
import os
import shutil
import socket
import sys
import tempfile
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


# Luồng nền của test giao diện còn chạy sau khi test xong, nên khóa cho cả phiên chứ không theo từng test:
# không gọi hàm mạng thật và không ghi vào thư mục dữ liệu thật của app.
os.environ["GAMEVIETSUB_HOME"] = tempfile.mkdtemp(prefix="gamevietsub-test-")
atexit.register(shutil.rmtree, os.environ["GAMEVIETSUB_HOME"], ignore_errors=True)

from vietsub import freshness, news, sources  # noqa: E402

REAL_GET = sources._get                       # cho test cần thử chính hàm này


def _offline(*_a, **_k):
    raise OSError("mạng bị tắt trong test")


sources._get = sources._post_json = freshness._get = news._fetch = _offline


@pytest.fixture(autouse=True)
def app_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("apphome")   # tách khỏi tmp_path để luồng nền không làm bẩn thư mục của test
    monkeypatch.setenv("GAMEVIETSUB_HOME", str(home))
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
