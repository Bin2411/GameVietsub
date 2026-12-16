"""So sánh model trên chữ thật của game: dịch thử vài câu bằng từng model, xem chất lượng và chi phí cả game.

Không có model nào "rẻ mà tốt nhất" cho mọi game: Haiku 5.5 rẻ hơn Opus 5.5 khoảng 40 lần và thường đủ cho
menu, nút bấm; lời thoại giàu cảm xúc, văn phong cổ trang... thì model lớn hơn dịch tự nhiên hơn. Dịch thử
12 câu tốn vài trăm đồng, giúp người dùng tự chọn bằng mắt thay vì đoán.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MODELS = [("claude-haiku-5-5", "Haiku 5.5"), ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-opus-5-5", "Opus 5.5")]


@dataclass
class ModelResult:
    model: str
    label: str
    translations: list[str | None] = field(default_factory=list)   # bản dịch đã điền lại biến (để hiển thị)
    raw: list[str | None] = field(default_factory=list)            # bản dịch còn ký hiệu ⟦i⟧ (để lưu)
    sample_usd: float = 0.0
    projected_usd: float = 0.0
    error: str = ""


def pick_samples(items: list, n: int = 12) -> list:
    """Chọn câu mẫu trải đều trong game: khoảng 1/3 chuỗi ngắn (menu, tên), 2/3 lời thoại / mô tả."""
    def ok(it):
        return 3 <= len(it.core) <= 260 and it.protected.count("⟦") <= 3

    short = [it for it in items if it.kind == "short" and ok(it)]
    long_ = [it for it in items if it.kind != "short" and ok(it)]

    def spread(xs, k):
        if len(xs) <= k:
            return list(xs)
        step = len(xs) / k
        return [xs[int(i * step + step / 2)] for i in range(k)]

    k_short = min(len(short), max(n // 3, n - len(long_)))
    out = spread(short, k_short) + spread(long_, n - k_short)
    return out[:n]


def sample_items(samples: list) -> list[dict]:
    return [{"id": str(i), "text": it.protected, **({"note": it.context} if it.context else {})}
            for i, it in enumerate(samples)]


def sample_estimate(pipeline, plan, samples: list, models=MODELS) -> float:
    """Chi phí ước tính để dịch thử mẫu bằng tất cả model (để hỏi người dùng trước khi chạy)."""
    return sum(pipeline._estimate([(m, samples)], plan.system_prompt).usd for m, _ in models)


def projected(pipeline, plan, model: str) -> float:
    """Chi phí dự kiến cả game nếu dùng một model cho mọi chuỗi."""
    return pipeline._estimate([(model, b) for _, b in plan.batches], plan.system_prompt).usd


def run_compare(pipeline, plan, samples: list, models=MODELS, progress=lambda d, t: None) -> list[ModelResult]:
    from . import placeholders
    out = []
    items = sample_items(samples)
    for k, (model, label) in enumerate(models):
        r = ModelResult(model, label, projected_usd=projected(pipeline, plan, model))
        try:
            res = pipeline.translator.translate(model, plan.system_prompt, items)
            r.sample_usd = res.usd
            for i, it in enumerate(samples):
                raw = res.translations.get(str(i))
                shown = placeholders.restore(raw, it.found + it.nums) if raw is not None else None
                r.raw.append(raw if shown is not None else None)
                r.translations.append(shown)
        except Exception as e:                    # lỗi mạng / key: vẫn hiện kết quả các model khác
            r.error = str(e)[:200]
            r.translations = [None] * len(samples)
            r.raw = [None] * len(samples)
        out.append(r)
        progress(k + 1, len(models))
    return out


def choose_model(pipeline, plan, samples: list, result: ModelResult) -> None:
    """Dùng một model cho cả game: lưu luôn bản dịch thử của model đó (không trả tiền lại), dựng lại các lô."""
    for it, raw in zip(samples, result.raw):
        if raw is not None:
            pipeline._accept(it, raw, result.model)
    batches = [(result.model, [it for it in b if it.translation is None]) for _, b in plan.batches]
    plan.batches = [(m, b) for m, b in batches if b]
    plan.estimate = pipeline._estimate(plan.batches, plan.system_prompt)
