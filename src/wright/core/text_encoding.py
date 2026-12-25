"""Which encoding a text file has, so that it can be shown and written back as it was.

Almost every file is UTF-8, and anything that decodes as UTF-8 is taken to be.
The rest are older files. Bytes do not say what they mean, so the guess goes by
what real text looks like; when nothing fits well the answer is UTF-8, which
shows the unknown bytes as replacement characters and lets no edit through.
"""

from __future__ import annotations

import codecs

# Enough to judge by; the rest of a larger file is not looked at.
SAMPLE_BYTES = 1_000_000

_COMMON_KOREAN = frozenset("이다는을가의에로고하지서기사시도를인자정은대해과한일어수있보부전제나리스그장으상아원만주라구구성용니화들오트정파설동위입력실패습확오류명번호")
_COMMON_CHINESE = frozenset(
    "的一是不了在有中人大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所得经进着等部度家"
    "里如高自理起小现实加量都两体制机当使点从业本去把性好应开合还因由其些前外事平全表间样与关重新线内数正看原利比或但质第向变条只没结解问"
    "建无系最代通提直题程果位入文总次品式设及管件长基资路级图统接知将组见计别期运指区放做必先回则任取据处价格标测试始库连失败请码错误名称"
)


def text_encoding(data: bytes) -> str:
    """The Python name of the encoding of a file that starts with ``data``."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if _decoded(data, "utf-8") is not None or b"\0" in data:
        return "utf-8"
    for encoding, likely in (("cp932", _japanese), ("cp949", _korean), ("gb18030", _chinese), ("big5", _traditional)):
        text = _decoded(data, encoding)
        if text is not None and likely(text):
            return encoding
    western = _decoded(data, "cp1252")
    return "cp1252" if western is not None and _western(western) else "utf-8"


def _decoded(data: bytes, encoding: str) -> str | None:
    """The text, or None when it is not in this encoding. A character cut off at the end is fine."""
    try:
        return codecs.getincrementaldecoder(encoding)().decode(data, final=len(data) < SAMPLE_BYTES)
    except UnicodeDecodeError:
        return None


def _share(text: str, belongs) -> float:
    """How many of the characters beyond ASCII belong to the usual ones of a language."""
    foreign = [char for char in text if char > "\x7f"]
    return sum(map(belongs, foreign)) / len(foreign) if foreign else 0.0


def _punctuation(char: str) -> bool:
    return "\u3000" <= char <= "\u303f" or "\uff01" <= char <= "\uff5e" or char in "“”‘’…—·×℃"


def _japanese(text: str) -> bool:
    # Real Japanese is full of kana; the half-width ones are what other encodings turn into.
    kana = _share(text, lambda char: "\u3041" <= char <= "\u30fe")
    return kana > 0.25 and _share(text, lambda char: "\uff61" <= char <= "\uff9f") < 0.1


def _chinese(text: str) -> bool:
    return _share(text, lambda char: _punctuation(char) or _in_rows(char, "gb2312", 0xB0, 0xD7)) > 0.8


def _traditional(text: str) -> bool:
    return _share(text, lambda char: _punctuation(char) or _in_rows(char, "big5", 0xA4, 0xC6)) > 0.8


def _korean(text: str) -> bool:
    # The same bytes are Chinese characters too, though odd ones: see whose common characters turn up.
    if _share(text, lambda char: _punctuation(char) or _in_rows(char, "euc-kr", 0xB0, 0xC8)) < 0.95:
        return False
    chinese = text.encode("cp949").decode("gb18030", errors="replace")
    return _share(text, _COMMON_KOREAN.__contains__) > _share(chinese, _COMMON_CHINESE.__contains__)


def _in_rows(char: str, charset: str, first: int, last: int) -> bool:
    """Among the characters the standard put first because they are the common ones."""
    try:
        code = char.encode(charset)
    except UnicodeEncodeError:
        return False
    return len(code) == 2 and first <= code[0] <= last


def _western(text: str) -> bool:
    """Accented letters and typographic marks between plain letters, not runs of symbols."""
    return "\x7f" not in text and _share(text, lambda char: char.isalpha() or char in "€‚„…‘’“”•–—™©®°±²³·«»¿¡£§ ") > 0.9


__all__ = ["SAMPLE_BYTES", "text_encoding"]
