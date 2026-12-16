"""Cấu hình người dùng, lưu ở <data_dir>/config.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .paths import data_dir

# Các gói cấu hình sẵn. Người dùng chọn trong phần Cài đặt.
PRESETS = {
    # Mặc định: câu ngắn (menu, nút) dùng Haiku 5.5, lời thoại dùng Opus 5.5 ở mức suy nghĩ thấp.
    "chat_luong": {"model_short": "claude-haiku-5-5", "model_long": "claude-opus-5-5", "effort_long": "low"},
    # Cân bằng: lời thoại dùng Sonnet 5.5 (rẻ hơn Opus một nửa).
    "can_bang": {"model_short": "claude-haiku-5-5", "model_long": "claude-sonnet-5-5", "effort_long": "low"},
    # Tiết kiệm tối đa: tất cả dùng Haiku 5.5.
    "tiet_kiem": {"model_short": "claude-haiku-5-5", "model_long": "claude-haiku-5-5", "effort_long": "low"},
}


@dataclass
class Settings:
    api_key: str = ""                 # để trống thì dùng biến môi trường ANTHROPIC_API_KEY / ant auth login
    preset: str = "chat_luong"
    model_short: str = "claude-haiku-5-5"
    model_long: str = "claude-opus-5-5"
    effort_long: str = "low"
    budget_usd: float = 2.0           # trần chi phí cho MỘT lần chạy
    batch_api: bool = False           # dùng Message Batches (rẻ 50%, chờ tới 24h)
    use_fallbacks: bool = True        # tự chuyển model khi model chính từ chối
    live_translate: bool = True       # chế độ dịch khi game chạy: dịch thêm câu mới gặp khi chơi (theo trần chi phí)
    keep_names: bool = True           # tên riêng (nhân vật, quái, địa danh) giữ nguyên, không dịch
    short_max_chars: int = 40         # chuỗi <= số ký tự này coi là "chuỗi ngắn"
    batch_max_items: int = 60
    batch_max_chars: int = 6000
    strip_diacritics: bool = False    # bỏ dấu khi font game không hiển thị được tiếng Việt
    fetch_steam_genre: bool = True
    custom_steam_path: str = ""
    extra_library_paths: list[str] = field(default_factory=list)
    manual_games: list[dict] = field(default_factory=list)  # game thêm tay: {"name","path"}
    check_updates: bool = True   # tự kiểm tra bản mới khi mở app
    community_lookup: bool = True     # tra tiếng Việt chính thức trên Steam và bản Việt hóa của các nhóm
    virustotal_api_key: str = ""      # tùy chọn: tra mã băm file trên VirusTotal (chỉ gửi mã băm, không gửi file)
    # trợ lý khi đang chơi game (cửa sổ nổi trên game)
    helper_hotkey: bool = True        # Ctrl+Shift+G mở/ẩn trợ lý ở bất kỳ đâu
    helper_auto_screenshot: bool = True   # mở bằng phím tắt thì tự chụp màn hình game kèm theo câu hỏi
    helper_web_search: bool = True    # cho AI tra hướng dẫn, wiki của game trên web
    helper_model: str = "claude-opus-5-5"
    helper_effort: str = "low"

    def apply_preset(self, name: str) -> None:
        if name in PRESETS:
            self.preset = name
            for k, v in PRESETS[name].items():
                setattr(self, k, v)

    def resolved_api_key(self) -> str | None:
        return self.api_key.strip() or os.environ.get("ANTHROPIC_API_KEY") or None


def config_path() -> Path:
    return data_dir() / "config.json"


def load_settings() -> Settings:
    p = config_path()
    s = Settings()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            for k, v in raw.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
    return s


def save_settings(s: Settings) -> None:
    config_path().write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
