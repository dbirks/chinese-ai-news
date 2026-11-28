"""Opaque, sortable IDs: '<prefix>_<base32 time+random>'. Never derived from titles or names."""
import os
import time

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def _b32(n: int, width: int) -> str:
    out = []
    for _ in range(width):
        out.append(_ALPHABET[n & 31])
        n >>= 5
    return "".join(reversed(out))


def new_id(prefix: str) -> str:
    t = int(time.time() * 1000)
    r = int.from_bytes(os.urandom(10), "big")
    return f"{prefix}_{_b32(t, 10)}{_b32(r, 16)}"
