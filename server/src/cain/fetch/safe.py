"""SSRF-hardened HTTP GET used by every outbound fetch (SEC-02).

Guarantees:
* only http/https on ports 80/443 (unless ``CAIN_FETCH_ALLOW_PRIVATE`` — tests only);
* the host is resolved once and *every* address is checked against the non-global ranges (private,
  loopback, link-local, carrier-grade NAT / Tailscale, multicast, reserved) and the metadata
  addresses; the request is then sent to that validated IP (Host header + TLS SNI keep the original
  hostname) so DNS rebinding cannot swap the address between check and connect;
* redirects are followed manually and re-validated, bounded by ``max_redirects``;
* ``timeout_s`` is a total budget for the whole call (DNS + every hop + the streamed body), so a
  server that trickles bytes can hold a connection open for at most that long;
* the body is streamed and aborted past ``max_bytes``, counting *decompressed* bytes
  (decompression bombs);
* failures are classified ``transient`` / ``permanent`` / ``rights`` so the queue can decide
  whether to retry (ARCHITECTURE §2).
"""
from __future__ import annotations

import ipaddress
import re
import socket
import threading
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
#: A response is refused past this many header lines (h11 caps a single line at 64 kB but not the
#: count, so one response could otherwise hand us tens of thousands of dict entries).
MAX_HEADER_LINES = 100
#: extra slack the watchdog gives the request thread before the client is closed under it
WATCHDOG_GRACE_S = 0.5
#: IPv6 ranges that embed an IPv4 address inside themselves (464XLAT/NAT64, 6to4, Teredo). Reaching
#: them needs a translator, which a fetch worker has no business talking to, so the embedded IPv4 is
#: checked the same way as a plain address.
_V6_EMBEDDERS: tuple[tuple[str, int], ...] = (("64:ff9b:1::", 48), ("64:ff9b::", 96), ("2002::", 16),
                                             ("2001:0000::", 32))
_HOST_OK = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,251}[a-z0-9])?")
#: Raw whitespace, control characters and backslashes never appear in a URL we should be asking for
#: (they are percent-encoded in real ones). In a browser a backslash ends the authority just like a
#: slash, so ``http://169.254.169.254\@host`` and ``http://host\@169.254.169.254`` are read "the
#: other way round" from our own parser: rejecting them outright beats reasoning about the difference.
_UNSAFE_IN_URL = re.compile(r"[\s\x00-\x1f\x7f\\]")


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
    if isinstance(addr, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(addr)
        if embedded is not None:
            return _blocked_ip(str(embedded))
    return not addr.is_global


def _embedded_ipv4(addr: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address carried inside a 6to4 / Teredo / NAT64 address, if any."""
    packed = addr.packed
    for prefix, prefix_bits in _V6_EMBEDDERS:
        network = ipaddress.IPv6Network(f"{prefix}/{prefix_bits}")
        if addr in network:
            host_bits = 128 - prefix_bits
            if host_bits < 32:
                continue
            octets = packed[prefix_bits // 8 : prefix_bits // 8 + 4]
            if prefix_bits == 32:  # Teredo carries it inverted
                octets = bytes(b ^ 0xFF for b in packed[12:16])
            try:
                return ipaddress.IPv4Address(octets)
            except ValueError:  # pragma: no cover - four bytes always parse
                return None
    teredo = getattr(addr, "teredo", None)
    if teredo is not None and getattr(teredo, "client_ipv4", None):
        return teredo.client_ipv4
    return None


def _split(url: str) -> tuple[str, str, int]:
    """scheme, ascii host, port for an http(s) URL; raises FetchError permanent on anything odd."""
    if not isinstance(url, str) or not url:
        raise FetchError("permanent", "empty url")
    if _UNSAFE_IN_URL.search(url):
        raise FetchError("permanent", "url contains whitespace, control characters or a backslash")
    try:
        parts = urlsplit(url)
    except ValueError as exc:  # pragma: no cover - malformed URL
        raise FetchError("permanent", f"malformed url: {exc}") from exc
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise FetchError("permanent", f"scheme not allowed: {parts.scheme or '(none)'}")
    if parts.username or parts.password:
        # We never authenticate to a source, and userinfo is the classic way to make a human, a
        # browser and our own parser disagree about which host is being contacted.
        raise FetchError("permanent", "userinfo in url is not allowed")
    try:
        host = parts.hostname
    except ValueError as exc:
        raise FetchError("permanent", f"malformed host: {exc}") from exc
    if not host:
        raise FetchError("permanent", "url has no host")
    host = _ascii_host(host)
    try:
        port = parts.port
    except ValueError as exc:
        raise FetchError("permanent", f"malformed port: {exc}") from exc
    port = port if port is not None else DEFAULT_PORTS[scheme]
    if port not in ALLOWED_PORTS and not settings().fetch_allow_private:
        raise FetchError("permanent", f"port not allowed: {port}")
    return scheme, host, port


def _ascii_host(host: str) -> str:
    """IDNA-encoded, lowercase hostname. Non-ASCII or malformed names are refused, not guessed at."""
    host = host.lower()
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii").lower()
        except (UnicodeError, ValueError) as exc:  # unassigned codepoints, empty or over-long labels
            raise FetchError("permanent", f"host is not IDNA-encodable: {host!r}") from exc
        if not _HOST_OK.fullmatch(host):
            raise FetchError("permanent", f"host is not IDNA-encodable: {host!r}")
        return host
    if "%" in host:
        raise FetchError("permanent", f"malformed host: {host}")
    if ":" not in host and not _HOST_OK.fullmatch(host):  # IPv6 literals are checked by ipaddress
        raise FetchError("permanent", f"malformed host: {host}")
    return host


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
    if len(headers) > MAX_HEADER_LINES:
        raise FetchError("permanent", f"too many response headers: {len(headers)}", status=status)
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


def _read_body(response: httpx.Response, max_bytes: int, deadline: float, timeout_s: float) -> bytes:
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
        _check_deadline(deadline, timeout_s)  # a slowloris drip never trips a per-read timeout
    return b"".join(chunks)


def _check_deadline(deadline: float, timeout_s: float) -> None:
    if time.monotonic() >= deadline:
        raise FetchError("transient", f"timeout after {timeout_s}s in total", status=None)


def _remaining(deadline: float, timeout_s: float) -> float:
    """Per-socket-operation timeout for the next hop: the slice of the total budget still left."""
    _check_deadline(deadline, timeout_s)
    return max(0.001, min(timeout_s, deadline - time.monotonic()))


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
    """GET ``url`` safely. Raises FetchError for transport/HTTP failures.

    ``timeout_s`` is a *total* budget for the whole call — DNS, every redirect hop and the streamed
    body included — because httpx timeouts are per socket operation and a server that trickles one
    byte every few seconds would otherwise hold a worker open indefinitely.
    """
    started = time.monotonic()
    deadline = started + timeout_s
    headers: dict[str, str] = {"Accept": accept}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    client = httpx.Client(follow_redirects=False, timeout=timeout_s,
                          headers={"User-Agent": settings().user_agent})
    # httpx timeouts are per socket *operation*, so a server that keeps trickling (a byte every few
    # seconds, or header lines one at a time) never trips one. This watchdog waits out the total
    # budget and then closes the client out from under the request, which turns the blocked read into
    # an ordinary connection error; the worker thread is a daemon and its result is discarded.
    outcome: dict[str, object] = {}

    def _run() -> None:
        try:
            outcome["result"] = _request_chain(client, url, headers, deadline, timeout_s, max_bytes,
                                              max_redirects, started)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the calling thread
            outcome["error"] = exc

    with client:
        thread = threading.Thread(target=_run, name="cain-fetch", daemon=True)
        thread.start()
        thread.join(timeout=max(0.001, deadline - time.monotonic()) + WATCHDOG_GRACE_S)
        if thread.is_alive():
            raise FetchError("transient", f"timeout after {timeout_s}s in total", status=None)
    if "error" in outcome:
        raise outcome["error"]  # type: ignore[misc]
    return outcome["result"]  # type: ignore[return-value]


def _request_chain(
    client: httpx.Client,
    url: str,
    base_headers: dict[str, str],
    deadline: float,
    timeout_s: float,
    max_bytes: int,
    max_redirects: int,
    started: float,
) -> FetchResult:
    """Follow the redirect chain of ``url`` by hand, honouring the budget in ``deadline``."""
    current = url
    seen_hops = 0
    # accept anything httpx itself can decode; a server offering more is refused
    decodable = _decodable_encodings(client)
    while True:
        pinned_url, host_header, sni = _pinned_request_url(current)
        request_headers = dict(base_headers)
        request_headers["Host"] = host_header
        request_timeout = _remaining(deadline, timeout_s)
        try:
            with client.stream(
                "GET", pinned_url, headers=request_headers, extensions={"sni_hostname": sni},
                timeout=request_timeout,
            ) as response:
                status = response.status_code
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
                if len(resp_headers) > MAX_HEADER_LINES:
                    raise FetchError("permanent", f"too many response headers: {len(resp_headers)}", status=status)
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
                    _check_deadline(deadline, timeout_s)
                    current = urljoin(current, location.strip())
                    continue
                _raise_for_status(status, response.headers)
                _check_content_encoding(response.headers, decodable)
                body = _read_body(response, max_bytes, deadline, timeout_s)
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
