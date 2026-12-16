"""Gọi Claude API để dịch từng lô chuỗi, trả về bản dịch và chi phí thực tế."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .config import Settings
from .cost import cost_usd

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}

FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


@dataclass
class GameContext:
    name: str
    engine: str = ""
    genres: str = ""
    description: str = ""
    glossary: str = ""   # mỗi dòng: "Nguồn = Bản dịch"
    names: list[str] = field(default_factory=list)   # tên riêng app tự nhận ra trong chữ của game
    vi_terms: list[str] = field(default_factory=list)  # tên riêng tiếng Việt bản Việt hóa có sẵn đã dùng


def build_system_prompt(ctx: GameContext) -> str:
    # Giữ nội dung cố định trong suốt một lần chạy để prompt caching phát huy tác dụng.
    parts = [
        f"You are a senior game localizer translating the video game \"{ctx.name}\" from its source language "
        "into Vietnamese for Vietnamese players.",
    ]
    if ctx.engine:
        parts.append(f"Engine: {ctx.engine}.")
    if ctx.genres:
        parts.append(f"Genres: {ctx.genres}.")
    if ctx.description:
        parts.append(f"Store description: {ctx.description}")
    parts.append("""
Rules:
1. Translate each item's "text" into natural, fluent, idiomatic Vietnamese that fits the game's genre and tone
   (fantasy and wuxia can use a slightly literary register, sci-fi and modern settings use contemporary wording,
   comedy stays playful). Write full Vietnamese diacritics in Unicode NFC. Never leave English words when a common
   Vietnamese equivalent exists; widely used gaming terms (HP, MP, EXP, Buff, Combo, Boss) may stay as-is.
2. Tokens shaped like ⟦0⟧, ⟦1⟧ ... are protected placeholders for variables, formatting tags or control codes.
   Copy every placeholder exactly once into the translation, at the grammatically right position. Never translate,
   renumber, merge, add or drop placeholders.
3. Preserve line breaks: if the source has N lines, prefer N lines, each about as long as the source line,
   because text boxes have fixed width.
4. Dialogue: pick Vietnamese pronouns (tôi, tớ, cậu, anh, em, chị, ông, bà, ta, ngươi, mày, tao...) from the speaker
   note and the situation, and keep them consistent for the same character. Use the "note" field as context only.
5. UI strings (menus, buttons, item names, stats) must be short and conventional: e.g. New Game -> Chơi mới,
   Continue -> Tiếp tục, Options/Settings -> Cài đặt, Quit -> Thoát, Save -> Lưu, Load -> Tải.
6. Keep personal names and unique place names in their original form unless the glossary says otherwise.
   Translate descriptive names (e.g. "Dark Forest" -> "Khu Rừng Bóng Tối", "Reaper Leviathan" -> "Thuỷ quái
   Tử thần"). When a kept coined name refers to a thing (vehicle, machine, item, creature, building, faction) and
   the player could not tell what it is, put a short Vietnamese type word before it on its first mention in an
   item name or heading: "Cyclops" -> "Tàu ngầm Cyclops", "Prawn suit" -> "Bộ giáp Prawn", "Medkit" -> "Bộ sơ
   cứu". Never add a type word to people's names, and never when the glossary already gives the translation.
7. If an item is not human language (code, an ID, a file name), return it unchanged.
8. Return exactly one translation per input item, with the same "id". Add no notes or explanations.""")
    if ctx.names:
        parts.append("Words that look like proper names in this game (characters, places, creatures, factions, "
                     "named items). Keep the names of people, places and creatures exactly as written; if one of "
                     "these is actually a common game term or game mechanic (e.g. Stamina, Overheat), translate it "
                     "normally:\n" + ", ".join(ctx.names))
    if ctx.vi_terms:
        parts.append("This game already has a partial Vietnamese translation; you are filling in its missing lines. "
                     "Match its style and reuse its Vietnamese names exactly whenever the English text refers to the "
                     "same thing (e.g. an item, skill, place or character). Names it uses:\n" + "; ".join(ctx.vi_terms))
    if ctx.glossary.strip():
        parts.append("Glossary (always use these translations):\n" + ctx.glossary.strip())
    return "\n".join(parts)


@dataclass
class BatchResult:
    translations: dict[str, str]
    usd: float
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str = ""


def _thinking_and_effort(model: str, effort_long: str):
    """Thiết lập rẻ nhất cho từng model mà vẫn hợp lệ với API."""
    if model.startswith("claude-haiku-5"):
        return {"type": "disabled"}, "low"          # Haiku 5.5: tắt suy nghĩ được ở mức effort <= high
    if model.startswith("claude-sonnet-5-5"):
        return {"type": "between_tools"}, effort_long  # Sonnet 5.5: cách tắt suy nghĩ, chỉ hợp lệ ở effort <= high
    return None, effort_long                           # Opus 5.5: suy nghĩ luôn bật, chỉ chỉnh effort


def build_request(model: str, system: str, items: list[dict], effort_long: str = "low",
                  max_tokens: int = 16000) -> dict:
    thinking, effort = _thinking_and_effort(model, effort_long)
    req = {
        "model": model,
        "max_tokens": max_tokens,
        # Prompt hệ thống được đánh dấu cache: các lô sau chỉ trả ~5% giá cho phần này.
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": json.dumps({"items": items}, ensure_ascii=False)}],
        "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
    }
    if thinking:
        req["thinking"] = thinking
    return req


def parse_response(message) -> dict[str, str]:
    text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
    if not text:
        return {}
    data = json.loads(text)
    return {str(t["id"]): t["text"] for t in data.get("translations", []) if "id" in t and "text" in t}


def usage_cost(message, requested_model: str, batch: bool = False) -> tuple[float, int, int]:
    u = message.usage
    model = getattr(message, "model", None) or requested_model
    inp = getattr(u, "input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    cw = getattr(u, "cache_creation_input_tokens", 0) or 0
    cr = getattr(u, "cache_read_input_tokens", 0) or 0
    return cost_usd(model, inp, out, cw, cr, batch=batch), inp + cw + cr, out


class Translator:
    def __init__(self, settings: Settings, client=None, log=print):
        self.s = settings
        self.log = log
        self._fallbacks_ok = settings.use_fallbacks
        if client is None:
            import anthropic

            key = settings.resolved_api_key()
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        self.client = client

    # ------------------------------------------------------------ dịch trực tiếp (realtime)
    def translate(self, model: str, system: str, items: list[dict]) -> BatchResult:
        import anthropic

        req = build_request(model, system, items, self.s.effort_long)
        for attempt in range(3):
            try:
                if self._fallbacks_ok and model in FALLBACK_MODELS:
                    msg = self.client.beta.messages.create(**req, betas=[FALLBACK_BETA], fallbacks="default")
                else:
                    msg = self.client.messages.create(**req)
                break
            except anthropic.BadRequestError as e:
                if "fallback" in str(e).lower() and self._fallbacks_ok:
                    self._fallbacks_ok = False  # tài khoản/nền tảng không hỗ trợ: tắt và thử lại
                    continue
                raise
            except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError):
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        usd, inp, out = usage_cost(msg, model)
        if msg.stop_reason == "refusal":
            return BatchResult({}, usd, model, inp, out, "refusal")
        if msg.stop_reason == "max_tokens":
            return BatchResult({}, usd, model, inp, out, "max_tokens")
        try:
            tr = parse_response(msg)
        except (ValueError, KeyError, TypeError):
            tr = {}
        return BatchResult(tr, usd, getattr(msg, "model", model), inp, out, msg.stop_reason or "")

    # ------------------------------------------------------------ Message Batches (rẻ 50%)
    def submit_batch(self, requests: list[tuple[str, dict]]) -> str:
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request

        batch = self.client.messages.batches.create(
            requests=[Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**req)) for cid, req in requests]
        )
        return batch.id

    def wait_batch(self, batch_id: str, progress=None, cancelled=lambda: False, poll: float = 30.0):
        while True:
            b = self.client.messages.batches.retrieve(batch_id)
            if progress:
                rc = b.request_counts
                progress(rc.succeeded + rc.errored + rc.canceled + rc.expired,
                         rc.processing + rc.succeeded + rc.errored + rc.canceled + rc.expired)
            if b.processing_status == "ended":
                return
            if cancelled():
                self.client.messages.batches.cancel(batch_id)
                cancelled = lambda: False  # chờ hủy xong rồi lấy phần đã xong
            time.sleep(poll)

    def batch_results(self, batch_id: str, models: dict[str, str]):
        """Sinh ra (custom_id, BatchResult) cho các yêu cầu thành công."""
        for r in self.client.messages.batches.results(batch_id):
            if r.result.type != "succeeded":
                continue
            msg = r.result.message
            usd, inp, out = usage_cost(msg, models.get(r.custom_id, ""), batch=True)
            try:
                tr = parse_response(msg) if msg.stop_reason not in ("refusal", "max_tokens") else {}
            except (ValueError, KeyError, TypeError):
                tr = {}
            yield r.custom_id, BatchResult(tr, usd, msg.model, inp, out, msg.stop_reason or "")
