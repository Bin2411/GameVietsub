"""Bảng giá, ước tính token và theo dõi ngân sách."""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

# USD / 1 triệu token (giá API trực tiếp của Anthropic, tháng 11/2026). Ghi tiền cache = 1,25 x giá vào.
PRICES = {
    "claude-opus-5-5": {"in": 4.00, "out": 20.00, "cache_read": 0.20},
    "claude-sonnet-5-5": {"in": 2.00, "out": 10.00, "cache_read": 0.10},
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_read": 0.01},
    # model dự phòng khi model chính từ chối (fallbacks)
    "claude-opus-5": {"in": 5.00, "out": 25.00, "cache_read": 0.50},
    "claude-opus-4-8": {"in": 5.00, "out": 25.00, "cache_read": 0.50},
    "claude-sonnet-5": {"in": 2.00, "out": 10.00, "cache_read": 0.20},
}
# Phần token "suy nghĩ" ước tính thêm vào đầu ra (Opus 5.5 luôn bật suy nghĩ, effort low giữ nó nhỏ).
THINKING_OVERHEAD = {"claude-opus-5-5": 0.25, "claude-sonnet-5-5": 0.0, "claude-haiku-5-5": 0.0}


def price(model: str) -> dict:
    if model.startswith("ollama:"):                 # AI chạy trên máy: miễn phí
        return {"in": 0.0, "out": 0.0, "cache_read": 0.0}
    return PRICES.get(model) or PRICES["claude-opus-5-5"]


def est_tokens(text: str) -> int:
    n = 0.0
    for ch in text:
        o = ord(ch)
        if o < 128:
            n += 1 / 3.6
        elif 0x3000 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF:  # chữ Hán, kana, Hangul
            n += 1.0
        else:
            n += 0.6
    return math.ceil(n)


def est_output_tokens(source: str) -> int:
    # Tiếng Việt có dấu tốn token hơn tiếng Anh; cộng phần khung JSON cho mỗi mục.
    return math.ceil(est_tokens(source) * 1.7) + 12


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_write: int = 0, cache_read: int = 0,
             batch: bool = False) -> float:
    p = price(model)
    c = (input_tokens * p["in"] + cache_write * p["in"] * 1.25 + cache_read * p["cache_read"]
         + output_tokens * p["out"]) / 1e6
    return c * (0.5 if batch else 1.0)


@dataclass
class Estimate:
    items: int
    chars: int
    input_tokens: int
    output_tokens: int
    usd: float
    by_model: dict


class Budget:
    """Giữ chỗ chi phí ước tính trước mỗi yêu cầu; dừng khi vượt trần."""

    def __init__(self, limit_usd: float):
        self.limit = float(limit_usd)
        self.spent = 0.0
        self.reserved = 0.0
        self._lock = threading.Lock()

    def try_reserve(self, amount: float) -> bool:
        with self._lock:
            if self.spent + self.reserved + amount > self.limit:
                return False
            self.reserved += amount
            return True

    def settle(self, reserved: float, actual: float) -> None:
        with self._lock:
            self.reserved -= reserved
            self.spent += actual

    @property
    def remaining(self) -> float:
        return max(0.0, self.limit - self.spent - self.reserved)
