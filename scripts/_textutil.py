"""Shared text helpers for the tracker scripts."""

from __future__ import annotations

import re

# CJK ideographs (+ext A), Kana, Hangul, Thai: no spaces between words, so
# each character counts as one unit. Latin/number runs count as one word.
_CJK_CHAR = (
    r"㐀-䶿一-鿿豈-﫿"  # Han
    r"぀-ゟ゠-ヿ"  # Hiragana, Katakana
    r"가-힯"  # Hangul syllables
    r"฀-๿"  # Thai
)
_UNIT_RE = re.compile(rf"[{_CJK_CHAR}]|[^\W_{_CJK_CHAR}]+(?:['’\-][^\W_{_CJK_CHAR}]+)*")


def count_words(text: str) -> int:
    """Count CJK/Kana/Hangul characters individually and Latin/number runs as words.

    ``text.split()`` counted a whole Chinese post as 1-3 words, which skewed
    every length-based signal.
    """
    if not text:
        return 0
    return len(_UNIT_RE.findall(text))
