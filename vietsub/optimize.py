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
