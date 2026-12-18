"""Chế độ bảo vệ máy: nghỉ giữa lô, tạm dừng khi GPU nóng, dừng khi hết thời gian buổi (đồng hồ giả, không chờ thật)."""
from vietsub.config import Settings
from vietsub.gpu_guard import GpuGuard


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def make(temps, **kw):
    s = Settings()
    for k, v in kw.items():
        setattr(s, k, v)
    c, logs, seq = Clock(), [], list(temps)
    g = GpuGuard(s, logs.append, read_temp=lambda: seq.pop(0) if len(seq) > 1 else seq[0], sleep=c.sleep, clock=c.now)
    return g, c, logs


def test_pause_between_batches():
    g, c, _ = make([50], protect_pause_s=3)
    assert g.before_batch() and c.t == 0          # lô đầu: không nghỉ
    assert g.before_batch() and c.t == 3


def test_waits_until_cool():
    g, c, logs = make([85, 82, 75, 69], protect_max_temp=80, protect_resume_temp=70, protect_pause_s=0)
    assert g.before_batch()
    assert c.t == 30 and g.cool_waits == 1 and "69°C" in logs[-1]


def test_session_limit_stops():
    g, c, logs = make([50], protect_session_min=1, protect_pause_s=0)
    assert g.before_batch()
    c.t = 61
    assert not g.before_batch() and "1 phút" in logs[-1]


def test_no_sensor_and_disabled():
    g, c, logs = make([None], protect_pause_s=0)
    assert g.before_batch() and g.before_batch() and len(logs) == 1
    g2, c2, _ = make([99], protect_enabled=False)
    assert g2.before_batch() and c2.t == 0


def test_pipeline_stops_by_guard(tmp_path):
    from vietsub.pipeline import Pipeline
    from vietsub.formats.base import TextUnit
    from vietsub.detect import EngineInfo

    class FakeLocal:
        def translate(self, model, system, items):
            from vietsub.translator import BatchResult
            return BatchResult({i["id"]: "Việt " + i["text"] for i in items}, 0.0, model)

    s = Settings()
    s.engine, s.local_batch_items, s.protect_session_min, s.keep_names = "ollama", 1, 1, False
    pl = Pipeline("G", tmp_path, "kguard", s, translator=FakeLocal(), log=lambda m: None)
    lines = ["Open the old wooden door", "The river is cold tonight", "Bring me the silver key",
             "We sail at dawn tomorrow", "Your sword looks very sharp"]
    units = [TextUnit(tmp_path / "f", str(i), t) for i, t in enumerate(lines)]
    plan = pl.plan(EngineInfo("X", tmp_path), units)
    import vietsub.gpu_guard as gg
    t = {"now": 0.0}

    def clock():
        t["now"] += 25                               # mỗi lần xem giờ trôi 25 giây: hết 1 phút sau vài lô
        return t["now"]
    orig = gg.GpuGuard.__init__

    def init(self, settings, log=print, cancelled=lambda: False, **k):
        orig(self, settings, log, cancelled, read_temp=lambda: 40, sleep=lambda x: None, clock=clock)
    gg.GpuGuard.__init__ = init
    try:
        rep = pl.translate(plan)
    finally:
        gg.GpuGuard.__init__ = orig
    assert rep.stopped_by_guard and 0 < rep.translated < 5
