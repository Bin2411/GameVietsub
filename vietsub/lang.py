"""Nhận biết ngôn ngữ: app chỉ dịch nguồn TIẾNG ANH sang tiếng Việt.

- Tên file / tên mục chứa ngôn ngữ khác (French.json, DE_Menu, zh-cn...) thì bỏ qua.
- Thẻ XML / cột CSV theo ngôn ngữ: chỉ lấy cột tiếng Anh.
- Chuỗi viết bằng chữ không phải Latin (Trung, Nhật, Hàn, Nga, Thái...) thì bỏ qua.
"""
from __future__ import annotations

import re

# Tên ngôn ngữ (viết thường, bỏ khoảng trắng/dấu ngoặc) coi là TIẾNG ANH / nguồn gốc
ENGLISH_NAMES = {"english", "en", "eng", "enus", "engb", "en_us", "en-us", "en_gb", "en-gb", "general",
                 "default", "base", "source", "original", "englishus", "englishuk", "usenglish", "ukenglish"}
VIETNAMESE_NAMES = {"vietnamese", "vi", "vn", "vivn", "vi_vn", "vi-vn", "tiengviet", "tiếngviệt"}

# Tên đầy đủ của các ngôn ngữ khác
OTHER_FULL = {
    "afrikaans", "arabic", "basque", "belarusian", "bulgarian", "catalan", "chinese", "simplifiedchinese",
    "traditionalchinese", "simchinese", "tradchinese", "schinese", "tchinese", "croatian", "czech", "danish",
    "dutch", "nederlands", "estonian", "filipino", "finnish", "french", "francais", "français", "galician",
    "german", "deutsch", "greek", "hebrew", "hindi", "hungarian", "icelandic", "indonesian", "irish", "italian",
    "italiano", "japanese", "korean", "koreana", "latvian", "lithuanian", "malay", "norwegian", "persian",
    "polish", "polski", "portuguese", "brazilian", "romanian", "russian", "serbian", "slovak", "slovenian",
    "spanish", "espanol", "español", "latam", "swedish", "thai", "turkish", "ukrainian", "welsh",
    "japan", "korea", "china", "taiwan", "mexican", "germany", "france", "italy", "spain", "russia", "turkey",
    "poland", "chinesetraditional", "chinesesimplified", "portuguesebrazil",
}
# Mã ngôn ngữ 2-3 chữ (chỉ tính khi đứng thành một "từ" riêng ở đầu/cuối tên)
OTHER_CODES = {
    "ar", "bg", "br", "ca", "cn", "cs", "cz", "da", "de", "el", "es", "esmx", "et", "fi", "fr", "he", "hi",
    "hr", "hu", "it", "ja", "jp", "ko", "kr", "lt", "lv", "nl", "pl", "pt", "ptbr", "ro", "ru", "sk", "sl",
    "sr", "sv", "th", "tr", "tw", "uk", "ua", "zh", "zhcn", "zhtw", "zhs", "zht", "chs", "cht", "jpn", "kor",
    "rus", "ger", "fre", "fra", "deu", "ita", "spa", "esp", "pol", "por", "tur", "chi", "zho",
}

_SPLIT = re.compile(r"[^0-9A-Za-zÀ-ỹ]+|(?<=[a-z])(?=[A-Z])")


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-()\[\].]", "", s.lower())


def tokens(name: str) -> list[str]:
    return [t.lower() for t in _SPLIT.split(name) if t]


_GENERIC_SOURCE = {"general", "default", "base", "source", "original"}


def language_of_name(name: str, strict: bool = False) -> str | None:
    """'en' | 'vi' | 'other' | None (không rõ) cho tên file / tên thẻ / tên cột / tên mục.
    strict=True (tên file/thư mục): không coi các tên chung chung như "base", "default" là tiếng Anh."""
    n = _norm(name)
    if n in ENGLISH_NAMES and not (strict and n in _GENERIC_SOURCE):
        return "en"
    if n in VIETNAMESE_NAMES:
        return "vi"
    if n in OTHER_FULL or n in OTHER_CODES:
        return "other"
    toks = tokens(name)
    if not toks:
        return None
    if any(t in OTHER_FULL for t in toks) or _norm("".join(toks)) in OTHER_FULL:
        return "other"
    if any(t in ("vietnamese", "tiengviet") for t in toks):
        return "vi"
    if any(t == "english" for t in toks):
        return "en"
    edge = {toks[0], toks[-1]}
    if len(toks) >= 2 and toks[-2] + toks[-1] in OTHER_CODES:   # zh_cn, pt-br
        return "other"
    if edge & OTHER_CODES:
        return "other"
    if edge & {"vi", "vn"}:
        return "vi"
    if edge & {"en", "eng", "enus"}:
        return "en"
    return None


def is_other_language_name(name: str) -> bool:
    return language_of_name(name) in ("other", "vi")


# Chữ viết không phải Latin: Hy Lạp, Kirin, Armenia, Do Thái, Ả Rập, Thái, Hangul, Kana, CJK...
_NON_LATIN = re.compile(r"[Ͱ-ϿЀ-ԯ԰-֏֐-׿؀-ۿ฀-๿"
                        r"ᄀ-ᇿ぀-ヿ㐀-䶿一-鿿가-힯ｦ-ﾟ]")


def has_non_latin(s: str) -> bool:
    return bool(_NON_LATIN.search(s))


_VI_CHARS = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


VI_NOTE = "File chữ tiếng Anh của game đã chứa tiếng Việt: game có thể đã được Việt hóa trước đó."


def looks_vietnamese(text: str) -> bool:
    """Văn bản phần lớn là tiếng Việt (game đã được Việt hóa, chính thức hoặc cộng đồng)."""
    sample = text[:200000]
    letters = sum(1 for c in sample if c.isalpha())
    return letters > 200 and len(_VI_CHARS.findall(sample)) > letters * 0.03
