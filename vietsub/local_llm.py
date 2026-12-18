"""Dịch bằng AI chạy trên máy người dùng qua Ollama (http://localhost:11434): miễn phí, không cần mạng.

Cùng giao diện với translator.Translator.translate(model, system, items) -> BatchResult, nên toàn bộ quy trình
(bảo vệ thẻ ⟦n⟧, giữ tên riêng, bộ nhớ dịch, kiểm tra và dịch lại câu lỗi, ghi vào game) dùng chung. Model ghi dạng
"ollama:<tên model>" (vd. "ollama:qwen3:8b"); giá = 0. Đầu ra ép theo JSON schema (structured outputs của Ollama).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .translator import OUTPUT_SCHEMA, BatchResult

PREFIX = "ollama:"
DEFAULT_URL = "http://localhost:11434"

_VI_HINT = ("\nReply with JSON only: {\"translations\": [{\"id\": ..., \"text\": ...}]}, one entry per input item, "
            "same ids, Vietnamese text with full diacritics.")


def is_local(model: str) -> bool:
    return model.startswith(PREFIX)


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def list_models(url: str = DEFAULT_URL, timeout: float = 3.0) -> list[str] | None:
    """Tên các model đã tải trong Ollama; None nếu Ollama chưa chạy / chưa cài."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return [m.get("name", "") for m in data.get("models", []) if m.get("name")]


class OllamaTranslator:
    def __init__(self, url: str = DEFAULT_URL, log=print, timeout: float = 900.0, num_ctx: int = 8192):
        self.url = url.rstrip("/")
        self.log = log
        self.timeout = timeout
        self.num_ctx = num_ctx
        self._think_ok = True

    def translate(self, model: str, system: str, items: list[dict]) -> BatchResult:
        name = model[len(PREFIX):] if is_local(model) else model
        body = {
            "model": name,
            "stream": False,
            "format": OUTPUT_SCHEMA,
            "messages": [{"role": "system", "content": system + _VI_HINT},
                         {"role": "user", "content": json.dumps({"items": items}, ensure_ascii=False)}],
            "options": {"temperature": 0.2, "num_ctx": self.num_ctx},
        }
        data = None
        for attempt in range(3):
            if self._think_ok:
                body["think"] = False           # model có chế độ suy nghĩ (Qwen3...): tắt cho nhanh
            else:
                body.pop("think", None)
            try:
                data = _post(self.url + "/api/chat", body, self.timeout)
                break
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace") if hasattr(e, "read") else str(e)
                if "think" in msg.lower() and self._think_ok:
                    self._think_ok = False      # model không hỗ trợ tham số think: gửi lại không có nó
                    continue
                if e.code == 404:
                    raise RuntimeError(f"Ollama chưa có model \"{name}\". Chạy: ollama pull {name}") from e
                raise RuntimeError(f"Ollama báo lỗi: {msg[:300]}") from e
            except (urllib.error.URLError, OSError) as e:
                if attempt == 2:
                    raise RuntimeError(f"Không kết nối được Ollama tại {self.url}: {e}. Hãy mở Ollama.") from e
                time.sleep(3 * (attempt + 1))
        text = ((data or {}).get("message") or {}).get("content", "")
        tr: dict[str, str] = {}
        try:
            parsed = json.loads(text)
            tr = {str(t["id"]): t["text"] for t in parsed.get("translations", [])
                  if isinstance(t, dict) and "id" in t and isinstance(t.get("text"), str)}
        except (ValueError, AttributeError, TypeError):
            pass
        return BatchResult(tr, 0.0, model, (data or {}).get("prompt_eval_count", 0) or 0,
                           (data or {}).get("eval_count", 0) or 0, (data or {}).get("done_reason", "") or "")
