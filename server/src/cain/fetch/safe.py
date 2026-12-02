"""SSRF-hardened HTTP GET used by every outbound fetch (SEC-02).

Guarantees:
* only http/https on ports 80/443 (unless ``CAIN_FETCH_ALLOW_PRIVATE`` — tests only);
* the host is resolved once and *every* address is checked against the non-global ranges (private,
  loopback, link-local, carrier-grade NAT / Tailscale, multicast, reserved) and the metadata
  addresses; the request is then sent to that validated IP (Host header + TLS SNI keep the original
  hostname) so DNS rebinding cannot swap the address between check and connect;
* redirects are followed manually and re-validated, bounded by ``max_redirects``;
* the body is streamed and aborted past ``max_bytes``, counting *decompressed* bytes
  (decompression bombs);
* failures are classified ``transient`` / ``permanent`` / ``rights`` so the queue can decide
  whether to retry (ARCHITECTURE §2).
"""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from cain.config import settings

ALLOWED_SCHEMES = ("http", "https")
DEFAULT_PORTS = {"http": 80, "https": 443}
ALLOWED_PORTS = (80, 443)
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
# Cloud metadata endpoints. Some are covered by ipaddress' private/link-local ranges, but we
# match them explicitly so the rule survives Python version changes.
BLOCKED_IP_LITERALS = {"169.254.169.254", "fd00:ec2::254", "fd00:ec2:0:0:0:0:0:254"}
RIGHTS_STATUSES = (401, 403, 451)
TRANSIENT_STATUSES = (429, 503)


class FetchError(Exception):
    """A fetch that failed. ``error_class`` drives retry policy (ARCHITECTURE §2)."""

    def __init__(
        self,
        error_class: str,
        message: str = "",
        *,
        retry_after_s: int | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(f"{error_class}: {message}" if message else error_class)
        self.error_class = error_class
        self.retry_after_s = retry_after_s
        self.status = status


@dataclass
class FetchResult:
    url: str  # the URL we were asked for
    final_url: str  # URL after redirects (never an IP-pinned URL)
    status: int
    headers: dict[str, str] = field(default_factory=dict)  # keys lowercased
    body: bytes = b""
    not_modified: bool = False
    retry_after_s: int | None = None
    elapsed_s: float = 0.0


def _blocked_ip(ip: str) -> bool:
    """True when an address must never be contacted.

    The rule is allowlist-shaped — anything that is not globally routable is blocked — so carrier-grade
    NAT / Tailscale space (100.64.0.0/10, where ipaddress reports ``is_private`` False) and any future
    reserved range are covered without a list to maintain. Multicast is blocked explicitly because
    ipaddress still calls 224.0.0.0/4 "global".
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True  # unparseable address -> treat as blocked
    if str(addr) in BLOCKED_IP_LITERALS or addr.compressed in BLOCKED_IP_LITERALS:
        return True
    if addr.is_multicast:
        return True
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        return _blocked_ip(str(mapped))
    return not addr.is_global


def _split(url: str) -> tuple[str, str, int]:
    """scheme, host, port for an http(s) URL; raises FetchError permanent on anything odd."""
    try:
        parts = urlsplit(url)
    except ValueError as exc:  # pragma: no cover - malformed URL
        raise FetchError("permanent", f"malformed url: {exc}") from exc
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise FetchError("permanent", f"scheme not allowed: {parts.scheme or '(none)'}")
    try:
        host = parts.hostname
    except ValueError as exc:
        raise FetchError("permanent", f"malformed host: {exc}") from exc
    if not host:
        raise FetchError("permanent", "url has no host")
    try:
        port = parts.port
    except ValueError as exc:
        raise FetchError("permanent", f"malformed port: {exc}") from exc
    port = port if port is not None else DEFAULT_PORTS[scheme]
    if port not in ALLOWED_PORTS and not settings().fetch_allow_private:
        raise FetchError("permanent", f"port not allowed: {port}")
    return scheme, host, port


def _resolve(host: str, port: int) -> list[str]:
    """All TCP addresses for host (validating an IP literal without touching DNS)."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return [host]
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, socket.herror, UnicodeError, OSError) as exc:
        raise FetchError("transient", f"dns lookup failed for {host}: {exc}") from exc
    addresses: list[str] = []
    for info in infos:
        addr = str(info[4][0])
        # strip IPv6 scope id (fe80::1%eth0)
        addr = addr.split("%", 1)[0]
        if addr not in addresses:
            addresses.append(addr)
    if not addresses:
        raise FetchError("transient", f"no addresses for {host}")
    return addresses


def _pinned_request_url(url: str) -> tuple[str, str, str]:
    """Validate the destination and return (url to connect to, Host header, SNI hostname).

    With ``fetch_allow_private`` (tests against local fixture servers) DNS pinning is skipped;
    in production the URL is rewritten to the validated IP.
    """
    scheme, host, port = _split(url)
    host_header = host if port == DEFAULT_PORTS[scheme] else f"{host}:{port}"
    if settings().fetch_allow_private:  # tests only: connect by name, no IP pinning
        return url, host_header, host
    addresses = _resolve(host, port)
    for addr in addresses:
        if _blocked_ip(addr):
            raise FetchError("permanent", f"blocked address for {host}: {addr}")
    chosen = addresses[0]
    netloc = f"[{chosen}]" if ":" in chosen else chosen
    if port != DEFAULT_PORTS[scheme]:  # only reachable with allow_private, kept for completeness
        netloc = f"{netloc}:{port}"
    parts = urlsplit(url)
    pinned = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
    return pinned, host_header, host


def _parse_retry_after(value: str | None) -> int | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return int(value)
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return max(0, int((dt - datetime.now(UTC)).total_seconds()))


def _raise_for_status(status: int, headers: httpx.Headers) -> None:
    """Error statuses never return a FetchResult; 304 is handled by the caller."""
    retry_after_s = _parse_retry_after(headers.get("retry-after"))
    if status in RIGHTS_STATUSES:
        raise FetchError("rights", f"http {status}", status=status)
    if status in TRANSIENT_STATUSES:
        raise FetchError("transient", f"http {status}", retry_after_s=retry_after_s, status=status)
    if 400 <= status < 500:
        raise FetchError("permanent", f"http {status}", status=status)
    if status >= 500:
        raise FetchError("transient", f"http {status}", retry_after_s=retry_after_s, status=status)


def _decodable_encodings(client: httpx.Client) -> set[str]:
    """Exactly what httpx advertises and can decode — nothing more is accepted."""
    advertised = client.headers.get("accept-encoding", "")
    return {"", "identity", *(token.strip().lower() for token in advertised.split(","))}


def _check_content_encoding(headers: httpx.Headers, allowed: set[str]) -> None:
    for token in (t.strip().lower() for t in headers.get("content-encoding", "").split(",")):
        if token not in allowed:
            raise FetchError("permanent", f"content-encoding not supported: {token}", status=None)


def _read_body(response: httpx.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise FetchError("permanent", f"response too large: {declared} bytes", status=response.status_code)
    chunks: list[bytes] = []
    total = 0
    # iter_bytes() decodes gzip/deflate/br, so we count decompressed bytes (bomb defence).
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise FetchError(
                "permanent", f"response too large: more than {max_bytes} decompressed bytes", status=response.status_code
            )
        chunks.append(chunk)
    return b"".join(chunks)


def fetch(
    url: str,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    max_bytes: int = 5_000_000,
    timeout_s: float = 30,
    max_redirects: int = 5,
    accept: str = "*/*",
) -> FetchResult:
    """GET ``url`` safely. Raises FetchError for transport/HTTP failures."""
    started = time.monotonic()
    current = url
    seen_hops = 0
    headers: dict[str, str] = {"Accept": accept}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    with httpx.Client(follow_redirects=False, timeout=timeout_s, headers={"User-Agent": settings().user_agent}) as client:
        # accept anything httpx itself can decode; a server offering more is refused
        decodable = _decodable_encodings(client)
        while True:
            pinned_url, host_header, sni = _pinned_request_url(current)
            request_headers = dict(headers)
            request_headers["Host"] = host_header
            try:
                with client.stream(
                    "GET", pinned_url, headers=request_headers, extensions={"sni_hostname": sni}
                ) as response:
                    status = response.status_code
                    resp_headers = {k.lower(): v for k, v in response.headers.items()}
                    if status == 304:
                        return FetchResult(
                            url=url,
                            final_url=current,
                            status=304,
                            headers=resp_headers,
                            body=b"",
                            not_modified=True,
                            elapsed_s=time.monotonic() - started,
                        )
                    if status in REDIRECT_STATUSES:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("permanent", f"redirect without location (http {status})", status=status)
                        seen_hops += 1
                        if seen_hops > max_redirects:
                            raise FetchError("permanent", f"too many redirects (> {max_redirects})", status=status)
                        current = urljoin(current, location.strip())
                        continue
                    _raise_for_status(status, response.headers)
                    _check_content_encoding(response.headers, decodable)
                    body = _read_body(response, max_bytes)
            except FetchError:
                raise
            except httpx.TimeoutException as exc:
                raise FetchError("transient", f"timeout after {timeout_s}s: {exc}") from exc
            except (httpx.NetworkError, httpx.RemoteProtocolError, httpx.ProtocolError) as exc:
                raise FetchError("transient", f"connection error: {exc}") from exc
            except httpx.InvalidURL as exc:
                raise FetchError("permanent", f"invalid url: {exc}") from exc
            except httpx.HTTPError as exc:  # pragma: no cover - defensive
                raise FetchError("transient", f"http error: {exc}") from exc

            # success
            retry_after_s = _parse_retry_after(resp_headers.get("retry-after"))
            return FetchResult(
                url=url,
                final_url=current,
                status=status,
                headers=resp_headers,
                body=body,
                not_modified=False,
                retry_after_s=retry_after_s,
                elapsed_s=time.monotonic() - started,
            )
