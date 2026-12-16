"""Từ điển câu phổ biến trong game (menu, nút, câu thoại ngắn): dịch miễn phí, không gọi AI.

Chỉ khớp NGUYÊN câu (bỏ qua hoa/thường và dấu câu cuối), nên "Continue" được dịch sẵn còn
"Continue the fight, Hornet" vẫn để AI dịch theo ngữ cảnh. Từ dễ hiểu sai theo ngữ cảnh
(Fire, Light, Right, Spring...) cố ý không có trong từ điển.
"""
from __future__ import annotations

import re

# khóa viết thường, không dấu câu cuối
PHRASES: dict[str, str] = {
    # --- menu chính
    "new game": "Trò chơi mới", "start game": "Bắt đầu", "start": "Bắt đầu", "play": "Chơi",
    "continue": "Tiếp tục", "resume": "Tiếp tục", "resume game": "Tiếp tục chơi",
    "load game": "Tải màn chơi", "load": "Tải", "save game": "Lưu màn chơi", "save": "Lưu",
    "save and quit": "Lưu và thoát", "save & quit": "Lưu và thoát", "save and exit": "Lưu và thoát",
    "quit": "Thoát", "exit": "Thoát", "quit game": "Thoát game", "exit game": "Thoát game",
    "quit to main menu": "Về menu chính", "return to main menu": "Về menu chính",
    "quit to desktop": "Thoát ra màn hình chính", "exit to desktop": "Thoát ra màn hình chính",
    "main menu": "Menu chính", "menu": "Menu", "pause": "Tạm dừng", "paused": "Đang tạm dừng",
    "options": "Tùy chọn", "settings": "Cài đặt", "credits": "Danh sách thực hiện", "extras": "Nội dung thêm",
    "achievements": "Thành tựu", "help": "Trợ giúp", "tutorial": "Hướng dẫn", "how to play": "Cách chơi",
    "restart": "Chơi lại", "restart level": "Chơi lại màn", "retry": "Thử lại", "try again": "Thử lại",
    "select level": "Chọn màn", "level select": "Chọn màn", "chapter select": "Chọn chương",
    "new game+": "Trò chơi mới+", "new game plus": "Trò chơi mới+", "difficulty": "Độ khó",
    "easy": "Dễ", "normal": "Thường", "hard": "Khó", "very hard": "Rất khó",
    # --- nút, hộp thoại
    "ok": "OK", "okay": "Được", "yes": "Có", "no": "Không", "cancel": "Hủy", "confirm": "Xác nhận",
    "accept": "Đồng ý", "decline": "Từ chối", "apply": "Áp dụng", "back": "Quay lại", "next": "Tiếp",
    "previous": "Trước", "close": "Đóng", "done": "Xong", "skip": "Bỏ qua", "delete": "Xóa",
    "are you sure?": "Bạn có chắc không?", "are you sure": "Bạn có chắc không?",
    "reset to default": "Khôi phục mặc định", "reset to defaults": "Khôi phục mặc định",
    "restore defaults": "Khôi phục mặc định", "default": "Mặc định", "defaults": "Mặc định",
    "loading": "Đang tải", "loading...": "Đang tải...", "saving": "Đang lưu", "saving...": "Đang lưu...",
    "press any key": "Nhấn phím bất kỳ", "press any button": "Nhấn nút bất kỳ",
    "press any key to continue": "Nhấn phím bất kỳ để tiếp tục",
    "press any button to continue": "Nhấn nút bất kỳ để tiếp tục",
    "empty": "Trống", "empty slot": "Ô trống", "new save": "Bản lưu mới", "autosave": "Tự động lưu",
    "game saved": "Đã lưu game", "game over": "Thua cuộc", "you died": "Bạn đã chết", "victory": "Chiến thắng",
    "defeat": "Thất bại", "level complete": "Hoàn thành màn", "mission complete": "Hoàn thành nhiệm vụ",
    "mission failed": "Nhiệm vụ thất bại", "unlocked": "Đã mở khóa", "locked": "Đã khóa",
    "on": "Bật", "off": "Tắt", "enabled": "Bật", "disabled": "Tắt", "none": "Không có", "unknown": "Không rõ",
    # --- cài đặt
    "graphics": "Đồ họa", "video": "Hình ảnh", "display": "Hiển thị", "audio": "Âm thanh", "sound": "Âm thanh",
    "controls": "Điều khiển", "gameplay": "Lối chơi", "language": "Ngôn ngữ", "accessibility": "Trợ năng",
    "keyboard": "Bàn phím", "mouse": "Chuột", "controller": "Tay cầm", "gamepad": "Tay cầm",
    "key bindings": "Gán phím", "keybindings": "Gán phím", "resolution": "Độ phân giải",
    "fullscreen": "Toàn màn hình", "full screen": "Toàn màn hình", "windowed": "Cửa sổ",
    "borderless": "Không viền", "borderless window": "Cửa sổ không viền", "vsync": "VSync",
    "brightness": "Độ sáng", "gamma": "Gamma", "quality": "Chất lượng", "texture quality": "Chất lượng texture",
    "shadow quality": "Chất lượng bóng", "shadows": "Bóng đổ", "anti-aliasing": "Khử răng cưa",
    "frame rate": "Tốc độ khung hình", "framerate": "Tốc độ khung hình", "fps limit": "Giới hạn FPS",
    "low": "Thấp", "medium": "Trung bình", "high": "Cao", "ultra": "Rất cao", "very low": "Rất thấp",
    "master volume": "Âm lượng tổng", "music volume": "Âm lượng nhạc", "sfx volume": "Âm lượng hiệu ứng",
    "voice volume": "Âm lượng lồng tiếng", "volume": "Âm lượng", "music": "Âm nhạc",
    "sound effects": "Hiệu ứng âm thanh", "subtitles": "Phụ đề", "subtitle size": "Cỡ phụ đề",
    "mouse sensitivity": "Độ nhạy chuột", "sensitivity": "Độ nhạy", "invert y axis": "Đảo trục Y",
    "invert y-axis": "Đảo trục Y", "vibration": "Rung", "camera shake": "Rung camera",
    "screen shake": "Rung màn hình", "field of view": "Góc nhìn", "motion blur": "Làm mờ chuyển động",
    # --- trong game
    "inventory": "Túi đồ", "map": "Bản đồ", "journal": "Nhật ký", "quests": "Nhiệm vụ", "quest": "Nhiệm vụ",
    "skills": "Kỹ năng", "equipment": "Trang bị", "items": "Vật phẩm", "shop": "Cửa hàng", "buy": "Mua",
    "sell": "Bán", "equip": "Trang bị", "unequip": "Tháo ra", "use": "Dùng", "drop": "Vứt bỏ",
    "level up": "Lên cấp", "level up!": "Lên cấp!", "new item": "Vật phẩm mới", "health": "Máu", "gold": "Vàng",
    "loading screen": "Màn hình tải", "checkpoint": "Điểm lưu", "checkpoint reached": "Đã tới điểm lưu",
    # --- câu thoại ngắn phổ biến
    "hello": "Xin chào", "hello there": "Xin chào", "hi": "Chào", "hey": "Này", "goodbye": "Tạm biệt",
    "bye": "Tạm biệt", "see you": "Hẹn gặp lại", "see you later": "Hẹn gặp lại sau",
    "thank you": "Cảm ơn", "thanks": "Cảm ơn", "thank you very much": "Cảm ơn rất nhiều",
    "you're welcome": "Không có gì", "sorry": "Xin lỗi", "i'm sorry": "Tôi xin lỗi", "please": "Làm ơn",
    "help me": "Giúp tôi với", "help!": "Cứu với!", "wait": "Chờ đã", "wait!": "Khoan đã!",
    "what?": "Gì cơ?", "what": "Gì cơ", "why?": "Tại sao?", "really?": "Thật sao?", "huh?": "Hả?",
    "who are you?": "Ngươi là ai?", "where am i?": "Mình đang ở đâu?", "what happened?": "Chuyện gì đã xảy ra?",
    "let's go": "Đi thôi", "let's go!": "Đi thôi!", "come on": "Nào", "come on!": "Nhanh lên!",
    "hurry up": "Nhanh lên", "run!": "Chạy đi!", "look out!": "Coi chừng!", "watch out!": "Cẩn thận!",
    "follow me": "Theo tôi", "be careful": "Cẩn thận nhé", "good luck": "Chúc may mắn",
    "good job": "Làm tốt lắm", "well done": "Làm tốt lắm", "nice": "Hay lắm", "great": "Tuyệt",
    "awesome": "Tuyệt vời", "of course": "Tất nhiên", "sure": "Chắc chắn rồi", "alright": "Được rồi",
    "all right": "Được rồi", "fine": "Được thôi", "maybe": "Có lẽ", "i see": "Ra vậy", "i don't know": "Tôi không biết",
    "no way": "Không đời nào", "no!": "Không!", "yes!": "Đúng vậy!", "...": "...", "?": "?", "!": "!",
}

_TRAIL = re.compile(r"([.!?…:]+)$")


def _match_case(src: str, vi: str) -> str:
    letters = [c for c in src if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(letters) > 1:
        return vi.upper()                                     # "NEW GAME" -> "TRÒ CHƠI MỚI"
    if src[:1].islower():
        return vi[:1].lower() + vi[1:]
    return vi


def lookup(text: str) -> str | None:
    """Bản dịch có sẵn cho cả câu, hoặc None nếu không có (để AI dịch)."""
    s = text.strip()
    if not s or len(s) > 40:
        return None
    key = re.sub(r"\s+", " ", s.lower())
    if key in PHRASES:
        return _match_case(s, PHRASES[key])
    m = _TRAIL.search(key)                                    # "Continue?" / "Thanks!" / "Loading..."
    if m and key[:m.start()] in PHRASES:
        vi = PHRASES[key[:m.start()]]
        tail = s[len(s) - len(m.group(1)):]
        return _match_case(s, _TRAIL.sub("", vi) + tail)
    return None
