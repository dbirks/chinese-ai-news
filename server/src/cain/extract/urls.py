"""Canonical URL normalization (ING-04).

Identity must survive tracking parameters but not lose identity-bearing ones, so only an explicit
denylist is removed; everything else is kept (sorted for a stable string).
"""
from __future__ import annotations

import re
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "spm",
    "from",
    "source",
    "share_token",
    "scene",
    "ref",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "isappinstalled",
    "nsukey",
    "wfr",
}
TRACKING_PREFIXES = ("utm_",)
DEFAULT_PORTS = {"http": 80, "https": 443}
_PCT = re.compile(r"%([0-9A-Fa-f]{2})")


def _normalize_pct(text: str) -> str:
    """Upper-case hex escapes so %2f and %2F compare (and store) equal."""
    return _PCT.sub(lambda m: f"%{m.group(1).upper()}", text)


def _is_tracking(key: str) -> bool:
    low = key.lower()
    return low in TRACKING_PARAMS or low.startswith(TRACKING_PREFIXES)


def canonicalize(url: str, base: str | None = None) -> str:
    """Absolute, lowercase-scheme/host, no fragment, no default port, no tracking params."""
    url = (url or "").strip()
    if base:
        url = urljoin(base.strip(), url)
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    scheme = (parts.scheme or "").lower()
    if not scheme:
        # scheme-relative ("//host/path") or a bare path: urljoin with no base could not resolve it
        return _normalize_pct(url)

    try:
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return url
    if not host:
        return _normalize_pct(url)

    netloc = host
    if port is not None and DEFAULT_PORTS.get(scheme) != port:
        netloc = f"{host}:{port}"
    if parts.username:
        userinfo = parts.username
        if parts.password:
            userinfo = f"{userinfo}:{parts.password}"
        netloc = f"{userinfo}@{netloc}"

    path = _normalize_pct(parts.path or "")
    if scheme in DEFAULT_PORTS:
        if not path:
            path = "/"
        elif path.endswith("/") and path != "/":
            path = path.rstrip("/") or "/"

    # Keep each surviving pair verbatim (never re-quote: identity-bearing values must not change),
    # just drop tracking noise and sort by key for a stable string.
    kept: list[tuple[str, str]] = []
    for segment in parts.query.split("&"):
        if not segment:
            continue
        key = unquote(segment.split("=", 1)[0])
        if _is_tracking(key):
            continue
        kept.append((key.lower(), segment))
    query = "&".join(seg for _, seg in sorted(kept, key=lambda kv: (kv[0], kv[1])))
    query = _normalize_pct(query)
    return urlunsplit((scheme, netloc, path, query, ""))


def host_of(url: str) -> str:
    """Lowercased hostname (no port) of an absolute or relative URL."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return ""
    return (host or "").lower()
