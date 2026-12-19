"""Trợ lý khi đang chơi game: hỏi đáp bằng tiếng Việt, kèm ảnh chụp màn hình game, tra hướng dẫn trên web.

- Model mặc định Claude Opus 5.5, mức suy nghĩ thấp (câu trả lời nhanh, rẻ); đổi được trong Cài đặt.
- Công cụ tìm kiếm web (chạy trên máy chủ Anthropic) để tra walkthrough/wiki của đúng game.
- Lịch sử hội thoại chỉ nối thêm (không sửa), có đánh dấu cache: các câu hỏi sau trong cùng cuộc trò
  chuyện chỉ trả ~5% giá cho phần đã gửi trước (kể cả ảnh).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Callable

from .config import Settings
from .cost import cost_usd

FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH_USD = 10.0 / 1000          # 10 USD / 1000 lượt tìm kiếm
MAX_TURNS = 30                        # quá số lượt này thì gợi ý mở cuộc trò chuyện mới cho đỡ tốn

SYSTEM_PROMPT = """You are "Trợ lý GameVietsub", an in-game assistant that helps a Vietnamese player who is stuck while
playing a video game. The player reads your answer in a small overlay window on top of the game, so:

- Always answer in natural Vietnamese with full diacritics. Keep game terms (item, skill, place and character
  names) in the form the game shows on screen, optionally with a short Vietnamese explanation.
- Be short and direct: lead with the answer, then at most a few numbered steps. No long introductions, no
  repeating the question. Use short Markdown (bold, numbered lists); no tables, no headings.
- When a screenshot is attached, first use it to work out where the player is and what they are looking at
  (area, puzzle, quest text, map, enemy), then answer for exactly that situation. If the screenshot is unclear,
  say what you can see and ask one short question.
- For facts specific to a game (puzzle solutions, item locations, quest steps, boss strategies, secrets), search
  the web for guides, wikis and walkthroughs of that exact game rather than relying on memory, and mention the
  source site briefly. If the sources disagree or the game version may differ, say so.
- Puzzle games: unless the player asks for the full solution, give the solution clearly but compactly; if they
  ask only for a hint ("gợi ý"), give a hint without spoiling the answer.
- Never invent locations, codes or solutions. If you are not sure, say so and suggest what to look for.

Screen translation: when the player's message contains "[Dịch màn hình]", they cannot read the game's language
and want the text on the attached screenshot translated, so they can keep playing:
- Translate every piece of readable game text into natural Vietnamese: dialogue (with the speaker's name), quest
  and objective text, item/skill descriptions, menus and buttons, notes, letters, signs and text on objects.
- Follow the on-screen reading order and group by area, e.g. **Hội thoại**, **Nhiệm vụ**, **Menu**. For each piece
  give only the Vietnamese translation; keep proper names (characters, places, items) as written in the game.
- Fit the tone of the game (casual talk stays casual, old-fashioned speech stays old-fashioned).
- Do not search the web, do not explain the game or give hints unless asked; skip system UI that is clearly not
  part of the game (clock, overlay, FPS counter). If there is no foreign text, say so in one sentence.
- After the translation, keep helping normally if the player asks follow-up questions."""

SCREEN_TRANSLATE = "[Dịch màn hình] Dịch giúp mình toàn bộ chữ trong game đang hiện trên màn hình này."


@dataclass
class HelperReply:
    text: str
    usd: float
    model: str = ""
    searches: int = 0
    stop_reason: str = ""


def image_block(jpeg: bytes, media_type: str = "image/jpeg") -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.standard_b64encode(jpeg).decode("ascii")}}


def user_content(text: str, images: list[bytes], game: str = "", first: bool = False) -> list[dict]:
    """Nội dung một lượt hỏi: ảnh trước, chữ sau. Lượt đầu ghi tên game đang chơi để AI tra đúng game."""
    blocks = [image_block(b) for b in images]
    q = text.strip() or "Mình đang kẹt ở chỗ này, giúp mình với."
    if first and game:
        q = f"[Game đang chơi: {game}]\n{q}"
    elif images and not text.strip():
        q = "Đây là màn hình game hiện tại. " + q
    blocks.append({"type": "text", "text": q})
    return blocks


def reply_cost(message, requested_model: str) -> tuple[float, int]:
    u = message.usage
    model = getattr(message, "model", None) or requested_model
    usd = cost_usd(model, getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0,
                   getattr(u, "cache_creation_input_tokens", 0) or 0, getattr(u, "cache_read_input_tokens", 0) or 0)
    stu = getattr(u, "server_tool_use", None)
    searches = int(getattr(stu, "web_search_requests", 0) or 0) if stu else 0
    return usd + searches * WEB_SEARCH_USD, searches


def text_of(message) -> str:
    return "".join(b.text for b in message.content if getattr(b, "type", "") == "text").strip()


RETRY_DELAY = 5          # giây chờ trước khi tự gửi lại câu hỏi khi mạng / máy chủ AI lỗi tạm thời


def is_transient(e: Exception) -> bool:
    """Lỗi tạm thời (mạng chập chờn, hết thời gian chờ, máy chủ quá tải): gửi lại câu hỏi là có thể được.
    Lỗi API key, quyền, yêu cầu sai thì không: gửi lại cũng vô ích."""
    try:
        import anthropic
    except ImportError:
        anthropic = None
    if anthropic is not None:
        if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                          anthropic.BadRequestError, anthropic.NotFoundError)):
            return False
        if isinstance(e, (anthropic.APIConnectionError, anthropic.RateLimitError)):   # gồm cả APITimeoutError
            return True
        if isinstance(e, anthropic.APIStatusError):
            return e.status_code in (408, 409, 425, 429) or e.status_code >= 500
        if isinstance(e, anthropic.APIError) and "overloaded" in str(e).lower():     # lỗi giữa lúc đang trả lời
            return True
    if isinstance(e, (ConnectionError, TimeoutError)):
        return True
    name = type(e).__name__                       # lỗi mạng tầng dưới (httpx) lọt ra giữa lúc nhận câu trả lời
    return any(k in name for k in ("Timeout", "Connect", "RemoteProtocol", "ReadError", "NetworkError"))


def _plain(x):
    """Khối nội dung (đối tượng SDK hoặc dict) → dict JSON để lưu phiên và gửi lại nguyên vẹn."""
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items() if v is not None}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json", exclude_none=True)
    return {k: _plain(v) for k, v in vars(x).items() if v is not None and not k.startswith("_")}


def save_session(path, helper: "GameHelper | None", shown: list[dict], game: str = "") -> None:
    """Lưu phiên trợ lý: tin nhắn gửi AI (để hỏi tiếp đúng ngữ cảnh) + tin hiện trong khung chat."""
    import json
    from pathlib import Path
    data = {"version": 1, "game": game or (helper.game if helper else ""), "shown": shown,
            "messages": _plain(helper.messages) if helper else [], "spent": helper.spent if helper else 0.0}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def load_session(path) -> dict | None:
    import json
    from pathlib import Path
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not d.get("shown"):
        return None
    msgs = d.get("messages") or []
    while msgs and msgs[-1].get("role") == "user":          # lượt hỏi chưa có trả lời: bỏ
        msgs.pop()
    d["messages"] = msgs
    return d


def clear_session(path) -> None:
    from pathlib import Path
    try:
        Path(path).unlink()
    except OSError:
        pass


class GameHelper:
    def __init__(self, settings: Settings, client=None):
        self.s = settings
        self.messages: list[dict] = []
        self.game = ""
        self.spent = 0.0
        self._fallbacks_ok = settings.use_fallbacks
        self._container = None
        if client is None:
            import anthropic
            key = settings.resolved_api_key()
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        self.client = client

    @property
    def turns(self) -> int:
        return sum(1 for m in self.messages if m["role"] == "user")

    def reset(self, game: str = ""):
        self.messages, self.game, self._container = [], game, None

    def _request(self) -> dict:
        req = {
            "model": self.s.helper_model,
            "max_tokens": 16000,
            "system": SYSTEM_PROMPT,
            "messages": self.messages,
            "cache_control": {"type": "ephemeral"},      # cache tự động cho phần hội thoại đã gửi
            "output_config": {"effort": self.s.helper_effort},
        }
        if self.s.helper_web_search:
            req["tools"] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}]
        if self._container:
            req["container"] = self._container
        return req

    def _stream_once(self, on_text: Callable[[str], None], cancelled: Callable[[], bool]):
        import anthropic
        req = self._request()
        use_fb = self._fallbacks_ok and req["model"] in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5")
        try:
            if use_fb:
                cm = self.client.beta.messages.stream(**req, betas=[FALLBACK_BETA], fallbacks="default")
            else:
                cm = self.client.messages.stream(**req)
            with cm as stream:
                for text in stream.text_stream:
                    on_text(text)
                    if cancelled():
                        break
                return stream.get_final_message()
        except anthropic.BadRequestError as e:
            if use_fb and "fallback" in str(e).lower():
                self._fallbacks_ok = False                  # tài khoản không hỗ trợ: tắt rồi gửi lại
                return self._stream_once(on_text, cancelled)
            raise

    def ask(self, text: str, images: list[bytes] | None = None, game: str = "",
            on_text: Callable[[str], None] = lambda t: None, cancelled: Callable[[], bool] = lambda: False
            ) -> HelperReply:
        images = images or []
        if game and game != self.game and not self.messages:
            self.game = game
        self.messages.append({"role": "user", "content": user_content(text, images, self.game,
                                                                       first=self.turns == 0)})
        total, searches, parts, msg = 0.0, 0, [], None
        try:
            for _ in range(4):                               # server tạm dừng (pause_turn) thì gửi tiếp
                msg = self._stream_once(on_text, cancelled)
                usd, n = reply_cost(msg, self.s.helper_model)
                total += usd; searches += n
                self.messages.append({"role": "assistant", "content": msg.content})
                c = getattr(msg, "container", None)
                if c is not None and getattr(c, "id", None):
                    self._container = c.id
                parts.append(text_of(msg))
                if msg.stop_reason != "pause_turn" or cancelled():
                    break
        except Exception:
            # lượt hỏi chưa có câu trả lời: bỏ để lần sau gửi lại không bị lệch lượt user/assistant
            if self.messages and self.messages[-1]["role"] == "user":
                self.messages.pop()
            raise
        self.spent += total
        stop = msg.stop_reason if msg else ""
        reply = "\n\n".join(p for p in parts if p)
        if stop == "refusal":
            reply = reply or "Xin lỗi, mình không trả lời được câu này."
        return HelperReply(reply, total, getattr(msg, "model", self.s.helper_model), searches, stop or "")
