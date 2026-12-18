"""Dịch bằng AI trên máy (Ollama): gửi đúng yêu cầu, đọc kết quả, không tốn tiền; không gọi mạng thật."""
import io
import json
import urllib.error

from vietsub import local_llm
from vietsub.config import Settings
from vietsub.cost import cost_usd


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_translate_sends_schema_and_parses(monkeypatch):
    sent = []

    def fake(req, timeout=0):
        body = json.loads(req.data.decode("utf-8"))
        sent.append(body)
        items = json.loads(body["messages"][1]["content"])["items"]
        out = {"translations": [{"id": it["id"], "text": "Việt " + it["text"]} for it in items]}
        return FakeResp(json.dumps({"message": {"content": json.dumps(out, ensure_ascii=False)},
                                    "prompt_eval_count": 50, "eval_count": 20, "done_reason": "stop"}).encode())

    monkeypatch.setattr(local_llm.urllib.request, "urlopen", fake)
    tr = local_llm.OllamaTranslator()
    res = tr.translate("ollama:qwen3:8b", "SYSTEM", [{"id": "0", "text": "New Game ⟦0⟧"}, {"id": "1", "text": "Exit"}])
    assert res.translations == {"0": "Việt New Game ⟦0⟧", "1": "Việt Exit"} and res.usd == 0.0
    b = sent[0]
    assert b["model"] == "qwen3:8b" and b["format"]["required"] == ["translations"] and b["stream"] is False
    assert b["think"] is False and b["messages"][0]["content"].startswith("SYSTEM")


def test_retry_without_think_and_bad_json(monkeypatch):
    calls = []

    def fake(req, timeout=0):
        body = json.loads(req.data.decode("utf-8"))
        calls.append(body)
        if "think" in body:
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b'{"error":"does not support thinking"}'))
        return FakeResp(json.dumps({"message": {"content": "not json"}}).encode())

    monkeypatch.setattr(local_llm.urllib.request, "urlopen", fake)
    res = local_llm.OllamaTranslator().translate("ollama:gemma3:4b", "S", [{"id": "0", "text": "Hi"}])
    assert res.translations == {} and len(calls) == 2 and "think" not in calls[1]


def test_list_models_offline(monkeypatch):
    def boom(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(local_llm.urllib.request, "urlopen", boom)
    assert local_llm.list_models() is None


def test_local_is_free_and_settings():
    assert cost_usd("ollama:qwen3:8b", 10**6, 10**6) == 0.0
    s = Settings()
    s.api_key, s.engine = "", "ollama"
    assert s.can_translate()


def test_pipeline_uses_local_model(tmp_path, monkeypatch):
    from vietsub.pipeline import Pipeline
    s = Settings()
    s.engine, s.ollama_model = "ollama", "qwen3:8b"
    pl = Pipeline("G", tmp_path, "k1", s, log=lambda m: None)
    assert pl.model_for("short") == pl.model_for("long") == "ollama:qwen3:8b"
    assert type(pl.translator).__name__ == "OllamaTranslator"
