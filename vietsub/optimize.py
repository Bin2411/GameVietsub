"""Giảm số chữ phải gửi đi dịch mà không giảm chất lượng.

1. Gộp chuỗi chỉ khác nhau ở con số: "Level 1", "Level 2"... chỉ dịch mẫu "Level ⟦0⟧" một lần
   (số được bảo vệ như biến, mỗi chuỗi tự điền lại số của nó).
2. Tên riêng (nhân vật, địa danh, tên riêng của vật phẩm): tự nhận ra trong chữ của game, giữ nguyên
   không dịch; chuỗi chỉ gồm tên riêng thì không gửi đi dịch; danh sách tên được đưa vào prompt để
   AI giữ nguyên tên trong câu.
"""
from __future__ import annotations

import re
from collections import Counter

# số đứng riêng: 12, 3.5, 1,000 (không dính chữ như 2D, MP3, x2, v1.2)
NUMBER = re.compile(r"(?<![\w.,⟦])\d+(?:[.,]\d+)*(?![\w⟧])")

_WORD = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’\-]*")
_CAP = re.compile(r"^[A-Z][a-zà-ÿ]+(?:[-'’][A-Za-zà-ÿ]+)*$")
# Từ tiếng Anh hay viết hoa giữa câu nhưng không phải tên riêng
_STOP = {
    "I", "I'm", "I'll", "I've", "I'd", "OK", "Ok", "Mr", "Mrs", "Ms", "Dr", "Sir", "Lady", "Lord", "King", "Queen",
    "Prince", "Princess", "God", "Gods", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
    "Sunday", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
    "November", "December", "English", "French", "German", "Spanish", "Italian", "Japanese", "Chinese", "Korean",
    "Russian", "Portuguese", "Polish", "Turkish", "Vietnamese", "Steam", "Xbox", "PlayStation", "Windows",
    "Press", "Hold", "Click", "Select", "Use", "Equip", "Open", "Close", "Back", "Exit", "Yes", "No", "New",
    "Level", "Chapter", "Act", "Part", "Day", "Night", "Health", "Attack", "Defense", "Damage", "Gold",
}


def number_template(protected: str) -> tuple[str, list[str]]:
    """Thay các số đứng riêng (ngoài ký hiệu bảo vệ ⟦i⟧ đã có) bằng ⟦i⟧ tiếp theo.
    Trả về (mẫu, các số theo thứ tự) - dùng chung với placeholders.restore."""
    base = len(re.findall(r"⟦\d+⟧", protected))
    nums: list[str] = []

    def sub(m: re.Match) -> str:
        nums.append(m.group(0))
        return f"⟦{base + len(nums) - 1}⟧"

    return NUMBER.sub(sub, protected), nums


def _clean(t: str) -> str:
    """Bỏ biến, thẻ định dạng ({...}, <...>, [..], ⟦i⟧) trước khi tìm tên riêng."""
    from .placeholders import protect
    return re.sub(r"⟦\d+⟧", " | ", protect(t)[0])


def find_proper_names(texts: list[str], min_count: int = 3, limit: int = 300) -> list[str]:
    """Tên riêng: từ viết hoa đứng ngay sau một từ viết thường ("talk to Hecate", "the Crossroads of
    Erebus"), gặp ở ít nhất `min_count` chuỗi khác nhau, và không bao giờ xuất hiện dạng viết thường.
    Dòng kiểu tiêu đề/credits (mọi từ đều viết hoa) không được tính. Xếp theo số lần gặp."""
    cap_mid: Counter = Counter()
    lower: set[str] = set()
    for t in texts:
        seen_here = set()
        for sent in re.split(r"(?<=[.!?…:;|])\s+|\n+|\s\|\s", _clean(t)):
            words = _WORD.findall(sent)
            for i, w in enumerate(words):
                if w.islower():
                    lower.add(w.lower())
                    continue
                if i == 0 or not _CAP.match(w) or not words[i - 1].islower():
                    continue
                w2 = re.sub(r"['’]s$", "", w)
                if w2 not in seen_here:
                    seen_here.add(w2)
                    cap_mid[w2] += 1
    out = []
    for w, n in cap_mid.most_common():
        if n < min_count or len(out) >= limit:
            break
        if w in _STOP or w.lower() in lower or len(w) < 3:
            continue
        out.append(w)
    return out


def is_name_only(core: str, names: set[str]) -> bool:
    """Chuỗi chỉ gồm tên riêng (vd. "Melinoë", "Hecate", "Lady Maria")? -> giữ nguyên, khỏi dịch."""
    words = _WORD.findall(core)
    if not words or len(words) > 3 or len(core) > 40:
        return False
    if re.search(r"[^\w\s'’\-.]", core):
        return False
    return all(re.sub(r"['’]s$", "", w) in names or w in ("of", "the", "de", "von", "van") and len(words) > 1
               for w in words) and any(re.sub(r"['’]s$", "", w) in names for w in words)


# Từ tiếng Anh thường gặp trong chữ giao diện của game: game ít lời thoại có thể không có dạng viết
# thường của chúng, nên không được coi là "từ tự đặt" của game (tránh giữ nguyên nhầm chữ menu).
_UI_WORDS = set("""
new game start continue load save quit exit options settings menu main pause resume play back next cancel
confirm apply yes no ok close select inventory map journal quest quests skills skill equipment items item
shop buy sell sound music audio video graphics display controls control language volume master effects
brightness quality resolution fullscreen windowed keyboard mouse controller gamepad subtitles difficulty
easy normal hard achievements credits extras help tutorial level levels chapter stage world area zone
health mana stamina gold coins coin money key keys door attack defense defence speed power damage armor
armour weapon weapons shield sword bow magic spell spells potion potions upgrade upgrades unlock unlocked
locked complete completed collected found lost total time score best high low medium ultra very on off
enabled disabled default reset restore delete empty slot slots auto profile player players character
characters stats status info information tips hint hints objective objectives mission missions task tasks
reward rewards bonus life lives retry restart victory defeat game over the of and a an to in for with by
from at your my our their his her its this that all any none more less up down left right top bottom
walkthrough playthrough gameplay screenshot screenshots trophies leaderboard leaderboards multiplayer
singleplayer checkpoint savegame hotkey hotkeys keybind keybinds fps vsync hud minimap
""".split())

_EN: set[str] | None = None


def english_words() -> set[str]:
    """Danh sách từ tiếng Anh (SCOWL qua LibreOffice, xem data/en_words_LICENSE.txt)."""
    global _EN
    if _EN is None:
        from pathlib import Path
        try:
            _EN = set((Path(__file__).parent / "data" / "en_words.txt").read_text(encoding="utf-8").split())
        except OSError:
            _EN = set()
    return _EN


def looks_english(s: str, min_ratio: float = 0.6) -> bool:
    """Câu mà phần lớn từ là từ tiếng Anh (để lọc câu của ngôn ngữ khác nằm lẫn trong dữ liệu game)."""
    words = re.findall(r"[A-Za-zÀ-ÿ']{2,}", re.sub(r"<[^>]*>|\[[^\]]*\]|\{[^}]*\}", " ", s))
    if not words or re.search(r"[À-ÖØ-öø-ÿ]", s):
        return False
    low = [w.lower() for w in words]
    foreign = sum(w in _FOREIGN for w in low)
    if foreign and foreign >= sum(w in _EN_FUNC for w in low):
        return False
    return sum(is_english_word(w) for w in words) >= min_ratio * len(words)


# từ chức năng rất hay gặp của Pháp/Tây Ban Nha/Ý/Đức/Bồ Đào Nha mà không phải từ tiếng Anh
_FOREIGN = set("""le la les des du une et est pas avec sur dans pour plus vous votre nous mais ou
el los las una del que por para con muy esta este pulsa presiona il di che gli della delle premi sei
und der das mit ein eine nicht zu auf für ist ich sie wir drücke não com uma em seu sua você ao aos pressione""".split())
_EN_FUNC = set("the a an to of and you your is are in on with for this that it be at by from or not".split())


def is_english_word(w: str) -> bool:
    """Từ tiếng Anh bình thường, kể cả dạng số nhiều / -ed / -ing / -er / -ly."""
    en = english_words()
    w = w.lower().replace("’", "'")
    w = re.sub(r"'s$", "", w)
    if w in en or w in _UI_WORDS:
        return True
    for suf, add in (("ies", "y"), ("es", ""), ("s", ""), ("ied", "y"), ("ed", ""), ("ed", "e"), ("ing", ""),
                     ("ing", "e"), ("ers", ""), ("er", ""), ("er", "e"), ("est", ""), ("ly", ""), ("ness", ""),
                     ("ment", ""), ("ments", ""), ("ions", "ion")):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and (w[:-len(suf)] + add) in en:
            return True
    if "-" in w:
        return all(is_english_word(x) for x in w.split("-") if x)
    # cách viết Anh-Anh: localisation, colour, centre, traveller
    for a, b in (("is", "iz"), ("our", "or"), ("tre", "ter"), ("ll", "l"), ("ys", "yz")):
        if a in w:
            v = w.replace(a, b)
            if v != w and is_english_word(v):
                return True
    return False
_CONNECT = {"of", "the", "and", "&", "de", "von", "van", "du", "la", "le"}


def corpus_vocab(texts) -> set[str]:
    """Mọi từ xuất hiện ở dạng viết thường trong chữ của game: đó là từ tiếng Anh bình thường."""
    vocab: set[str] = set()
    for t in texts:
        for w in _WORD.findall(t):
            if w.islower():
                vocab.add(re.sub(r"['’]s$", "", w))
    return vocab


def is_proper_name(core: str, names: set[str], vocab: set[str]) -> bool:
    """Chuỗi chỉ là tên riêng (nhân vật, quái, địa danh, người làm game): giữ nguyên, khỏi dịch.
    Điều kiện: ngắn (<= 4 từ), mọi từ viết hoa chữ đầu, không có dấu câu của câu nói, và mọi từ là tên
    đã nhận ra trong câu thoại của game, hoặc là từ tự đặt (không có trong từ điển tiếng Anh, không bao giờ
    xuất hiện viết thường trong game). "Brushflit", "Tipp of Bellhart" -> giữ; "Winter", "Huge Flea" -> dịch."""
    if not core or len(core) > 40 or re.search(r"[.!?…:;,\"()\[\]{}<>/\\|=+*#%\d]", core):
        return False
    words = core.split()
    if len(words) > 4:
        return False
    real = [w for w in words if w.lower() not in _CONNECT]
    if not real or len(real) < len(words) - 1:
        return False
    for w in real:
        if not _CAP.match(w):               # phải dạng "Hornet", không phải "TRADE" hay "iPhone"
            return False
        base = re.sub(r"['’]s$", "", w)
        if base in names:
            continue
        low = base.lower()
        if low in vocab or base in _STOP or is_english_word(base):
            return False
    return True
