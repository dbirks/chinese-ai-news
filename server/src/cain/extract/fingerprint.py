"""Content fingerprints: exact dedupe plus cheap near-duplicate detection (ING-04).

simhash runs over character 3-grams, which needs no word segmentation and therefore works on
Chinese text as well as Latin text.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

ZERO_WIDTH_CHARS = "\u200b\u200c\u200d\u2060\ufeff\u00ad"
_ZERO_WIDTH = {ord(c): None for c in ZERO_WIDTH_CHARS}
_WHITESPACE = re.compile(r"\s+")
_MASK64 = (1 << 64) - 1


def sha256_text(s: str) -> str:
    """Hex sha256 of the text as UTF-8 (exact-content dedupe)."""
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()


def normalize_text(s: str) -> str:
    """NFKC, drop zero-width/soft-hyphen characters, collapse whitespace."""
    s = (s or "").translate(_ZERO_WIDTH)
    s = unicodedata.normalize("NFKC", s)
    return _WHITESPACE.sub(" ", s).strip()


_ANY_WS = re.compile(r"\s+")


def _shingles(text: str, size: int = 3) -> list[str]:
    chars = list(text)
    if not chars:
        return []
    if len(chars) <= size:
        return ["".join(chars)]
    return ["".join(chars[i : i + size]) for i in range(len(chars) - size + 1)]


def _hash64(shingle: str) -> int:
    return int.from_bytes(hashlib.blake2b(shingle.encode("utf-8"), digest_size=8).digest(), "big")


def simhash64(text: str) -> int:
    """64-bit simhash of ``text`` as a *signed* int (Postgres bigint).

    Character 3-gram shingles, so it behaves the same for Chinese and Latin text. Simhash only
    separates reliably at article length: for a few-sentence snippet the bit variance is high, so
    short items are deduplicated exactly with `sha256_text` and near-dup checks are advisory
    (ING-04). Typical distances here: same article edited ~2-5 bits, different articles ~25-35.
    """
    # Whitespace is dropped for shingling (layout noise must not move the fingerprint) but the
    # gram size stays small so a Chinese text needs no word segmentation.
    shingles = _shingles(_ANY_WS.sub("", normalize_text(text)))
    if not shingles:
        return 0
    weights = [0] * 64
    for shingle in shingles:
        h = _hash64(shingle)
        for bit in range(64):
            weights[bit] += 1 if (h >> bit) & 1 else -1
    value = 0
    for bit in range(64):
        if weights[bit] > 0:
            value |= 1 << bit
    if value > _MASK64 >> 1:  # keep the result inside signed bigint range
        value -= 1 << 64
    return value


def hamming(a: int, b: int) -> int:
    """Differing bits between two 64-bit fingerprints (signed or unsigned inputs)."""
    return ((a ^ b) & _MASK64).bit_count()


def near_duplicate(a: int, b: int, threshold: int = 6) -> bool:
    """True when two simhashes are within ``threshold`` differing bits."""
    return hamming(a, b) <= threshold
