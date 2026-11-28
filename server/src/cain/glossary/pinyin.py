"""Pinyin normalization, tone-stripping, and candidate suggestion utilities."""
from __future__ import annotations

import re
import unicodedata

from pypinyin import Style
from pypinyin import pinyin as _pypinyin

_UMLAUT_MAP = str.maketrans({
    "ü": "v",
    "ǖ": "v",
    "ǘ": "v",
    "ǚ": "v",
    "ǜ": "v",
    "Ü": "v",
    "Ǖ": "v",
    "Ǘ": "v",
    "Ǚ": "v",
    "Ǜ": "v",
})

_COMBINING_TONE_TO_NUM = {
    "\u0304": "1",  # macron
    "\u0301": "2",  # acute
    "\u030c": "3",  # caron
    "\u0300": "4",  # grave
}


def plain(pinyin: str) -> str:
    """Strip tone marks and spaces, map ü variants to v, and lowercase for search."""
    if not pinyin:
        return ""
    mapped = pinyin.translate(_UMLAUT_MAP)
    decomposed = unicodedata.normalize("NFKD", mapped)
    # Handle any pre-decomposed u + combining diaeresis (\u0308)
    chars: list[str] = []
    for ch in decomposed:
        if ch == "\u0308" and chars and chars[-1].lower() == "u":
            chars[-1] = "v"
        elif unicodedata.category(ch) == "Mn":
            continue
        elif ch.isascii() and ch.isalnum():
            chars.append(ch.lower())
    return "".join(chars)


def numbered(pinyin: str) -> str:
    """Convert tone-marked pinyin tokens into numbered-tone ASCII pinyin (e.g. 'tuīlǐ' -> 'tui1li3' or token-wise)."""
    if not pinyin:
        return ""
    out_tokens: list[str] = []
    for raw_token in re.split(r"[\s']+", pinyin.strip()):
        if not raw_token:
            continue
        mapped = raw_token.translate(_UMLAUT_MAP)
        decomposed = unicodedata.normalize("NFKD", mapped)
        buf: list[str] = []
        tone = ""
        for ch in decomposed:
            if ch == "\u0308" and buf and buf[-1].lower() == "u":
                buf[-1] = "v"
            elif ch in _COMBINING_TONE_TO_NUM:
                tone = _COMBINING_TONE_TO_NUM[ch]
            elif unicodedata.category(ch) == "Mn":
                continue
            elif ch.isascii() and ch.isalnum():
                buf.append(ch.lower())
        if buf:
            out_tokens.append("".join(buf) + (tone or "5"))
    return " ".join(out_tokens)


def suggest(hanzi: str) -> str:
    """Suggest tone-marked pinyin via pypinyin (for unreviewed candidates only, never seed overrides)."""
    if not hanzi or not hanzi.strip():
        return ""
    syllables = _pypinyin(hanzi.strip(), style=Style.TONE, heteronym=False)
    return " ".join(item[0].strip() for item in syllables if item and item[0].strip())
