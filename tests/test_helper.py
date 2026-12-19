"""Trợ lý chơi game: gọi AI (giả lập, không tốn tiền), lịch sử chỉ nối thêm, ảnh, cửa sổ chat nổi."""
import os
import time
from pathlib import Path
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from vietsub.config import Settings
from vietsub.helper import GameHelper, user_content


def msg(text, stop="end_turn", searches=0):
    return NS(content=[NS(type="text", text=text)], stop_reason=stop, model="claude-opus-5-5", container=None,
              usage=NS(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=0,
                       cache_read_input_tokens=0, server_tool_use=NS(web_search_requests=searches)))


class FakeStream:
    def __init__(self, m):
        self.m = m
        self.text_stream = iter([b.text for b in m.content])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.m


class FakeClient:
    def __init__(self, replies, fail_fallback=False):
        self.replies = list(replies)
        self.calls = []
        self.fail_fallback = fail_fallback
        self.beta = NS(messages=NS(stream=self._beta_stream))
        self.messages = NS(stream=self._stream)

    def _beta_stream(self, **kw):
        if self.fail_fallback:
            import anthropic
            import httpx2
            req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.BadRequestError("fallbacks not supported", response=httpx2.Response(400, request=req),
                                            body=None)
        return self._stream(**kw)

    def _stream(self, **kw):
        # chụp lại lịch sử lúc gọi (danh sách sẽ được nối thêm sau đó)
        self.calls.append({**kw, "messages": list(kw["messages"])})
        return FakeStream(self.replies.pop(0))


def test_user_content_puts_images_first_and_names_game():
    c = user_content("mở cửa thế nào?", [b"jpg"], "Hollow Knight", first=True)
    assert c[0]["type"] == "image" and c[0]["source"]["media_type"] == "image/jpeg"
    assert c[-1]["text"].startswith("[Game đang chơi: Hollow Knight]")
    assert "màn hình game" in user_content("", [b"x"], "G")[-1]["text"]


def test_ask_streams_resumes_pause_and_keeps_history_append_only():
    fc = FakeClient([msg("Đang tra...", stop="pause_turn", searches=1), msg("Đi sang trái rồi nhảy."),
                     msg("Dùng chìa khóa vàng.")])
    h = GameHelper(Settings(), client=fc)
    got = []
    rep = h.ask("kẹt ở đây", [b"img"], "Hollow Knight", on_text=got.append)
    assert "Đi sang trái" in rep.text and rep.searches == 1 and rep.usd > 0.01   # có tiền tra web
    assert got == ["Đang tra...", "Đi sang trái rồi nhảy."]
    assert len(fc.calls) == 2                                 # pause_turn: gửi tiếp, không thêm lượt user
    req = fc.calls[0]
    assert req["model"] == "claude-opus-5-5" and req["output_config"] == {"effort": "low"}
    assert req["tools"][0]["type"] == "web_search_20260318" and req["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in req                              # Opus 5.5: không gửi tham số suy nghĩ
    before = list(h.messages)
    h.ask("còn cửa thứ hai?")
    assert h.messages[:len(before)] == before                 # lượt trước giữ nguyên (cache, preserved thinking)
    assert h.turns == 2 and h.messages[-1]["role"] == "assistant"


def test_failed_request_drops_unanswered_turn_and_fallback_off():
    fc = FakeClient([], fail_fallback=False)
    h = GameHelper(Settings(), client=fc)
    with pytest.raises(IndexError):
        h.ask("a")
    assert h.messages == []
    fc2 = FakeClient([msg("ok")], fail_fallback=True)
    h2 = GameHelper(Settings(), client=fc2)
    assert h2.ask("b").text == "ok" and h2._fallbacks_ok is False


def test_game_for_exe(tmp_path):
    from gui.winapi import game_for_exe
    a = tmp_path / "common" / "Game"; (a / "bin").mkdir(parents=True)
    g = NS(name="Game", path=a)
    other = NS(name="Khác", path=tmp_path / "common" / "Other")
    assert game_for_exe(a / "bin" / "game.exe", [other, g]) is g
    assert game_for_exe(tmp_path / "x.exe", [g]) is None


def test_to_jpeg_downscales():
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.overlay import to_jpeg
    img = QImage(3840, 2160, QImage.Format_RGB32); img.fill(QColor("#336699"))
    data = to_jpeg(img)
    out = QImage.fromData(data)
    assert data[:2] == b"\xff\xd8" and max(out.width(), out.height()) == 1568


def test_overlay_send_and_new_chat(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.overlay import HelperOverlay
    fc = FakeClient([msg("**Gợi ý:** đi lối bên phải.")])
    ov = HelperOverlay(Settings(), helper_factory=lambda: GameHelper(Settings(), client=fc))
    ov.game_name = "Hollow Knight"
    img = QImage(800, 450, QImage.Format_RGB32); img.fill(QColor("#224466"))
    ov._attach(img)
    assert len(ov.pending) == 1 and not ov.attach_box.isHidden()
    ov.input.setPlainText("đi đường nào?")
    QTest.keyClick(ov.input, Qt.Key_Return)                   # Enter = gửi
    t0 = time.time()
    while ov._busy and time.time() - t0 < 5:
        app.processEvents()
    assert not ov._busy and ov.pending == [] and ov.input.toPlainText() == ""
    assert "đi lối bên phải" in ov._bubble.label.text() and "₫" in ov._bubble.meta.text()
    first = fc.calls[0]["messages"][0]["content"]
    assert first[0]["type"] == "image" and "[Game đang chơi: Hollow Knight]" in first[-1]["text"]
    ov.new_chat()
    assert ov.helper.turns == 0 and ov.msgs.count() == 2      # lời chào + khoảng trống
    ov.close()


@pytest.mark.skipif(os.name != "nt", reason="phím tắt toàn cục chỉ có trên Windows")
def test_global_hotkey_message():
    import ctypes
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        pytest.skip("chế độ offscreen không có cửa sổ Windows thật")
    from gui.overlay import GlobalHotkey
    hk = GlobalHotkey()
    hits = []
    hk.activated.connect(lambda: hits.append(1))
    ctypes.windll.user32.PostMessageW(int(hk.winId()), 0x0312, hk.hid, 0)   # WM_HOTKEY giả, không bấm phím thật
    t0 = time.time()
    while not hits and time.time() - t0 < 3:
        app.processEvents()
    assert hits == [1]


def test_overlay_translate_screen(monkeypatch):
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import gui.overlay as O
    from vietsub.helper import SCREEN_TRANSLATE, SYSTEM_PROMPT
    shot = QImage(1280, 720, QImage.Format_RGB32); shot.fill(QColor("#335577"))
    monkeypatch.setattr(O, "grab_window", lambda hwnd: shot)          # không chụp màn hình thật
    monkeypatch.setattr(O.winapi, "exclude_from_capture", lambda hwnd: True)
    fc = FakeClient([msg("**Hội thoại** — Lão thợ rèn: Mang quặng tới đây.")])
    ov = O.HelperOverlay(Settings(), helper_factory=lambda: GameHelper(Settings(), client=fc))
    ov.translate_screen()                                     # chưa biết game nào: chỉ nhắc, không gọi AI
    assert fc.calls == [] and "Ctrl+Shift+T" in ov.msgs.itemAt(ov.msgs.count() - 2).widget().label.text()
    ov.prev_hwnd, ov.game_name = 1234, "Hollow Knight"
    ov.input.setPlainText("câu đang gõ dở")
    ov.translate_screen()
    t0 = time.time()
    while ov._busy and time.time() - t0 < 5:
        app.processEvents()
    sent = fc.calls[0]["messages"][0]["content"]
    assert sent[0]["type"] == "image" and SCREEN_TRANSLATE in sent[-1]["text"]
    assert "[Dịch màn hình]" in SYSTEM_PROMPT and "Lão thợ rèn" in ov._bubble.label.text()
    assert ov.input.toPlainText() == "câu đang gõ dở"           # không xóa chữ người chơi đang gõ
    ov.close()


def test_is_transient():
    import anthropic
    import httpx2 as httpx
    from vietsub.helper import is_transient
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    assert is_transient(anthropic.APIConnectionError(request=req))
    assert is_transient(anthropic.APITimeoutError(request=req))
    assert is_transient(anthropic.InternalServerError("overloaded", response=httpx.Response(529, request=req), body=None))
    assert is_transient(httpx.ReadError("connection reset"))
    assert not is_transient(anthropic.AuthenticationError("bad key", response=httpx.Response(401, request=req), body=None))
    assert not is_transient(ValueError("x"))


def test_overlay_retries_on_network_error(monkeypatch):
    import httpx2 as httpx
    import anthropic
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import vietsub.helper as hp
    from gui.overlay import HelperOverlay
    monkeypatch.setattr(hp, "RETRY_DELAY", 0.2)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    class Flaky(FakeClient):
        def __init__(self):
            super().__init__([msg("Có câu trả lời rồi.")])
            self.fails = 2

        def _stream(self, **kw):
            if self.fails:
                self.fails -= 1
                raise anthropic.APIConnectionError(request=req)
            return super()._stream(**kw)

    fc = Flaky()
    ov = HelperOverlay(Settings(), helper_factory=lambda: GameHelper(Settings(), client=fc))
    retries = []
    ov.retrying.connect(lambda n, e: retries.append(n))
    ov.send("boss này đánh sao?")
    t0 = time.time()
    while ov._busy and time.time() - t0 < 10:
        app.processEvents()
    assert retries == [1, 2] and "Có câu trả lời rồi" in ov._bubble.label.text()
    assert ov.helper.turns == 1                     # lượt hỏi lỗi không bị nhân đôi trong lịch sử
    ov.close()


def test_overlay_session_persists_until_end(tmp_path):
    """Thu nhỏ / tắt app vẫn giữ cuộc trò chuyện; chỉ "Kết thúc" mới xóa."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.overlay import HelperOverlay
    path = tmp_path / "session.json"
    fc = FakeClient([msg("Đi lối bên trái."), msg("Rồi leo lên thang.")])
    ov = HelperOverlay(Settings(), helper_factory=lambda: GameHelper(Settings(), client=fc), session_path=path)
    ov.game_name = "Hollow Knight"
    ov.input.setPlainText("đi đường nào?")
    ov.send()
    t0 = time.time()
    while ov._busy and time.time() - t0 < 5:
        app.processEvents()
    ov.dismiss()                                               # thu nhỏ: phiên vẫn còn
    assert path.is_file()
    ov.close()
    # mở lại app: khung chat hiện lại tin cũ, câu hỏi tiếp gửi kèm ngữ cảnh cũ
    ov2 = HelperOverlay(Settings(), helper_factory=lambda: GameHelper(Settings(), client=fc), session_path=path)
    texts = [ov2.msgs.itemAt(i).widget().label.text() for i in range(ov2.msgs.count() - 1)]
    assert any("đi đường nào?" in t for t in texts) and any("Đi lối bên trái." in t for t in texts)
    ov2.input.setPlainText("rồi sao nữa?")
    ov2.send()
    t0 = time.time()
    while ov2._busy and time.time() - t0 < 5:
        app.processEvents()
    sent = fc.calls[-1]["messages"]
    assert len(sent) == 3 and sent[1]["role"] == "assistant" and sent[1]["content"][0]["text"] == "Đi lối bên trái."
    ov2.end_chat()                                             # kết thúc: xóa phiên
    assert not path.exists() and ov2.helper.turns == 0
    ov2.close()
    ov3 = HelperOverlay(Settings(), session_path=path)
    assert ov3.shown == [] and ov3.msgs.count() == 2
    ov3.close()
