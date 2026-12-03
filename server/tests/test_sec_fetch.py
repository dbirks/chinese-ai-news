"""Security review of fetching and parsing untrusted source content (SEC-02, round 2026-12-03).

Sources are third-party sites: any of them — or a domain that has been hijacked — is an adversary.
Every case here is reproducible offline: ``http.server`` / raw sockets on 127.0.0.1 for the HTTP
layer, respx for the pinned-request assertions, a private DNS table for the rest. Nothing in this
file may reach the network, and every payload is obviously synthetic.

Angles covered: SSRF (address families, encoded literals, userinfo, backslash authorities, IDN,
rebinding, redirects), resource exhaustion (total timeout vs slowloris, header count, decompression
bombs, parser nesting depth), parser entity handling (billion laughs / XXE through feedparser and
trafilatura), hostile text reaching Postgres (NUL and invisible characters), hostile links reaching
the site as ``<a href>`` (``javascript:``/``data:``/userinfo/backslash), and robots.txt honoured
after a cross-origin redirect.
"""
from __future__ import annotations

import gzip
import http.server
import ipaddress
import random
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import respx
from psycopg.types.json import Jsonb

from cain import config, db, ids
from cain.fetch import robots, safe
from cain.pipeline import extract as extract_job
from cain.sources.adapters import html_list, rss
from cain.sources.adapters.base import (
    MAX_PARSE_DEPTH,
    MAX_TITLE_CHARS,
    VALIDATOR_MAX_CHARS,
    carry_validators,
    clean_ws,
    decode_html,
    item_url,
    markup_within_limits,
    parse_date,
    plain_text,
    sanitize_text,
)

pytestmark = pytest.mark.timeout(60)

PUBLIC_IP = "93.184.216.34"

# Test-only DNS: only these names exist, so a test that tries a real name fails loudly instead of
# resolving (and a hostile string can never make us dial a real host).
DNS_TABLE: dict[str, list[str]] = {
    "example.com": [PUBLIC_IP],
    "good.example": [PUBLIC_IP],
    "loopback.example": ["127.0.0.1"],
    "tailscale.example": ["100.101.102.103"],
    "ula.example": ["fd00::1"],
    "nat64.example": ["64:ff9b::7f00:1"],
    "v4mapped.example": ["::ffff:127.0.0.1"],
    "split-horizon.example": [PUBLIC_IP, "10.1.2.3"],
    "puny.example": [PUBLIC_IP],
    "xn--r8jz45g.xn--zckzah": [PUBLIC_IP],  # 例え.テスト in punycode
    "localhost": ["127.0.0.1"],
    # glibc's inet_aton accepts these spellings of 127.0.0.1; a real resolver answers, so we must block
    "2130706433": ["127.0.0.1"],
    "0x7f000001": ["127.0.0.1"],
    "0177.0.0.1": ["127.0.0.1"],
    "0177.0.0.01": ["127.0.0.1"],
    "127.1": ["127.0.0.1"],
}


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def fake_getaddrinfo(host, port=0, *args, **kwargs):
    host = str(host)
    addresses = DNS_TABLE.get(host)
    if addresses is None and _is_ip_literal(host):
        addresses = [host]
    if addresses is None:
        raise socket.gaierror(f"test DNS table has no entry for {host!r}")
    return [
        (socket.AF_INET6 if ":" in addr else socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port))
        for addr in addresses
    ]


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def production_shape():
    """The deployed setting: no private addresses, no odd ports (the default; asserted anyway)."""
    monkey = pytest.MonkeyPatch()
    monkey.setattr(config.settings(), "fetch_allow_private", False)
    yield
    monkey.undo()


@pytest.fixture
def allow_private(monkeypatch):
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)


@pytest.fixture(autouse=True)
def fresh_robots():
    robots.reset()
    yield
    robots.reset()


# ─────────────────────────────── SSRF: address families ───────────────────────────────
NEVER_CONTACT = [
    # loopback, RFC1918, CGNAT/Tailscale, benchmarking, reserved, broadcast, unspecified
    "127.0.0.1", "127.1.2.3", "10.0.0.1", "172.16.5.5", "192.168.0.1", "100.64.0.1",
    "100.127.255.255", "100.100.100.100", "198.18.0.1", "240.0.0.1", "255.255.255.255", "0.0.0.0",
    # cloud metadata and link-local
    "169.254.169.254", "169.254.0.1", "fd00:ec2::254",
    # IPv6: loopback, unspecified, link-local, ULA, multicast
    "::1", "::", "fe80::1", "fd00::1", "fc00::1", "ff02::1",
    # multicast and reserved (ipaddress calls some of these "global"-adjacent; we do not)
    "224.0.0.5", "192.0.0.1", "198.51.100.1", "203.0.113.9",
    # an IPv4 inside an IPv6 wrapper: mapped, 6to4, Teredo, NAT64 well-known prefix
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::127.0.0.1", "64:ff9b::7f00:1",
    "2002:7f00:1::", "2002:c0a8:1::", "2001:0000:0:5efe:127.0.0.1", "2001:0::1:2",
]


@pytest.mark.parametrize("address", NEVER_CONTACT)
def test_blocked_ip_matrix(address):
    assert safe._blocked_ip(address) is True, f"{address} must never be contacted"


@pytest.mark.parametrize(
    "address",
    ["1.1.1.1", "8.8.8.8", "93.184.216.34", "151.101.1.140", "2606:4700:4700::1111",
     "2001:4860:4860::8888", "2404:6800:4005:800::2003"],
)
def test_public_addresses_are_contactable(address):
    """The rule must not be a wall: sources live on the public internet."""
    assert safe._blocked_ip(address) is False


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://loopback.example/", "blocked address"),  # DNS says 127.0.0.1 (rebinding shape)
        ("http://tailscale.example/", "blocked address"),  # CGNAT: ipaddress says not private
        ("http://ula.example/", "blocked address"),
        ("http://nat64.example/", "blocked address"),  # 64:ff9b::/96 carrying 127.0.0.1
        ("http://v4mapped.example/", "blocked address"),
        ("http://split-horizon.example/", "blocked address"),  # one public answer is not enough
        ("http://127.0.0.1/", "blocked address"),
        ("http://0x7f000001/", "blocked address"),  # inet_aton form → 127.0.0.1 via DNS
        ("http://0177.0.0.1/", "blocked address"),
        ("http://169.254.169.254/latest/meta-data/", "blocked address"),
        ("http://[::ffff:127.0.0.1]/", "blocked address"),
        ("http://good@169.254.169.254/", "userinfo"),  # browser-visible host != contacted host
        ("http://user:pw@example.com/", "userinfo"),
        ("http://example.com\\@169.254.169.254/", "backslash"),  # WHATWG ends the authority at "\"
        ("http://exa mple.com/", "whitespace"),
        ("http://example.com/\x00", "control"),
        ("file:///etc/passwd", "scheme"),
        ("gopher://example.com:70/x", "scheme"),
        ("//example.com/no-scheme", "scheme"),
        ("http://example.com:8080/feed", "port"),
    ],
)
def test_refused_before_any_connection(url, reason, production_shape):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(url)
    error = excinfo.value
    assert error.error_class == "permanent", f"{url} is not a retryable mistake: {error}"
    assert reason in str(error).lower()


@respx.mock
def test_connection_is_pinned_to_the_validated_ip(production_shape):
    """Check-then-connect must not leave a gap: we dial the IP we vetted, SNI/Host keep the name."""
    route = respx.get(f"https://{PUBLIC_IP}/feed.xml").mock(return_value=httpx.Response(200, content=b"<rss/>"))
    safe.fetch("https://example.com/feed.xml")
    request = route.calls[0].request
    assert request.url.host == PUBLIC_IP  # dialled address, not the name we were given
    assert request.headers["host"] == "example.com"
    assert request.extensions.get("sni_hostname") == "example.com"


@respx.mock
def test_unicode_host_is_idna_encoded_for_host_and_sni(production_shape):
    """A source may name a host in Chinese; the bytes on the wire are punycode, never raw UTF-8."""
    route = respx.get(f"https://{PUBLIC_IP}/").mock(return_value=httpx.Response(200, content=b"x"))
    safe.fetch("https://例え.テスト/")
    request = route.calls[0].request
    assert request.headers["host"] == "xn--r8jz45g.xn--zckzah"
    assert request.extensions.get("sni_hostname") == "xn--r8jz45g.xn--zckzah"


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "//127.0.0.1/internal",
        "http://[::1]/",
        "file:///etc/passwd",
        "http://loopback.example/x",
        "http://attacker.example:8080/",
    ],
)
@respx.mock
def test_redirect_may_not_walk_into_the_internal_network(location, production_shape):
    respx.get(f"https://{PUBLIC_IP}/start").mock(return_value=httpx.Response(302, headers={"Location": location}))
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/start")
    assert excinfo.value.error_class == "permanent"


@respx.mock
def test_endless_redirect_chain_is_bounded(production_shape):
    for hop in range(12):
        respx.get(f"https://{PUBLIC_IP}/h{hop}").mock(
            return_value=httpx.Response(302, headers={"Location": f"/h{hop + 1}"})
        )
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/h0", max_redirects=5)
    assert excinfo.value.error_class == "permanent"
    assert "redirect" in str(excinfo.value).lower()


# ─────────────────────── resource exhaustion: adversarial HTTP server ───────────────────────
class RawSite:
    """A socket-level server: it can break framing rules that ``http.server`` would refuse to."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for _ in range(40):
            port = random.randint(9600, 9699)
            try:
                self.sock.bind(("127.0.0.1", port))
                break
            except OSError:
                continue
        else:
            raise RuntimeError("no free port in 9600-9699")
        self.port = self.sock.getsockname()[1]
        self.sock.listen(8)
        self.mode = "ok"
        self.hits = 0
        self.running = True
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.running = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def _serve(self) -> None:
        while self.running:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(30)
            conn.recv(65536)  # the request is not interesting, only our answer is
            self.hits += 1
            mode = self.mode
            if mode == "redirect_then_drip":
                if self.hits == 1:
                    conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: /second\r\nContent-Length: 0\r\n\r\n")
                    return
                mode = "drip_body"
            if mode == "drip_body":  # slowloris: valid chunks, forever, each one within read timeout
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n")
                start = time.monotonic()
                while self.running and time.monotonic() - start < 30:
                    conn.sendall(b"8\r\nparagraph\r\n")
                    time.sleep(0.2)
            elif mode == "drip_headers":  # headers arrive one byte at a time
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Typ")
                start = time.monotonic()
                while self.running and time.monotonic() - start < 30:
                    conn.sendall(b"e")
                    time.sleep(0.2)
            elif mode == "many_headers":
                buf = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5\r\n"
                for i in range(400):
                    buf += b"X-Header-%d: value\r\n" % i
                conn.sendall(buf + b"\r\nhello")
            elif mode == "huge_header":
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nETag: \"" + b"E" * 400_000
                    + b"\"\r\nContent-Length: 5\r\n\r\nhello"
                )
            elif mode == "flood":  # no Content-Length, no end: only our own counter stops this
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n")
                chunk = b"1000\r\n" + b"b" * 4096 + b"\r\n"
                while self.running:
                    conn.sendall(chunk)
            elif mode == "bomb":  # small on the wire, enormous when inflated
                payload = gzip.compress(b"<html><body>" + b"A" * 6_000_000 + b"</body></html>")
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Encoding: gzip\r\n"
                    + b"Content-Length: %d\r\n\r\n" % len(payload) + payload
                )
            else:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5\r\n\r\nhello")
        except OSError:
            pass  # the client aborts as soon as it has read enough: that is the behaviour under test
        finally:
            try:
                conn.close()
            except OSError:
                pass


@pytest.fixture
def raw_site(allow_private):
    site = RawSite()
    yield site
    site.stop()


def test_total_timeout_beats_a_slow_drip(raw_site):
    """``timeout_s`` is a *total* budget; per-read timeouts do not stop a slowloris (BLOCKER fix)."""
    raw_site.mode = "drip_body"
    started = time.monotonic()
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x", timeout_s=2)
    elapsed = time.monotonic() - started
    assert excinfo.value.error_class == "transient"
    assert elapsed < 6, f"the fetch outlived its whole budget by far too much: {elapsed:.1f}s"


def test_total_timeout_beats_slow_headers(raw_site):
    raw_site.mode = "drip_headers"
    started = time.monotonic()
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x", timeout_s=2)
    assert excinfo.value.error_class == "transient"
    assert time.monotonic() - started < 6


def test_open_ended_body_stops_at_the_byte_cap(raw_site):
    raw_site.mode = "flood"
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x", max_bytes=100_000, timeout_s=15)
    assert excinfo.value.error_class == "permanent"
    assert "too large" in str(excinfo.value)


def test_gzip_bomb_is_measured_decompressed(raw_site):
    raw_site.mode = "bomb"
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x", max_bytes=200_000)
    assert excinfo.value.error_class == "permanent"
    assert "too large" in str(excinfo.value)


def test_header_count_is_capped(raw_site):
    """h11 caps a header *line*, not the number of them; 400 must not become 400 dict entries."""
    raw_site.mode = "many_headers"
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x")
    assert excinfo.value.error_class == "permanent"
    assert "header" in str(excinfo.value)


def test_oversized_single_header_is_refused(raw_site):
    raw_site.mode = "huge_header"
    with pytest.raises(safe.FetchError) as excinfo:  # h11: "Receive buffer too long"
        safe.fetch(f"{raw_site.base}/x")
    assert excinfo.value.error_class == "transient"


def test_redirect_hops_share_one_budget_with_the_body(raw_site):
    """The old code gave every hop a fresh ``timeout_s``: 5 hops x 30s was 150s of worker time."""
    raw_site.mode = "redirect_then_drip"
    started = time.monotonic()
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{raw_site.base}/x", timeout_s=3, max_redirects=5)
    assert excinfo.value.error_class == "transient"
    assert time.monotonic() - started < 8
    assert raw_site.hits >= 2  # it did hop, and the hops came out of the same budget


# ─────────────────────────── parsers: entities and nesting ───────────────────────────
def nested_divs(depth: int, text: str = "合成内容 synthetic text") -> str:
    return "<div>" * depth + text + "</div>" * depth


def test_markup_guard_rejects_depth_but_not_real_pages():
    assert markup_within_limits("<html><body>" + "".join(
        f"<div class='c{i}'><p>段落 {i}</p></div>" for i in range(3000)) + "</body></html>") is True
    assert markup_within_limits(nested_divs(MAX_PARSE_DEPTH + 10)) is False
    assert markup_within_limits("<div>" * 200_000 + "x" + "</div>" * 200_000) is False


def test_lexbor_is_quadratic_in_depth_which_is_why_the_guard_exists():
    """Evidence for MAX_PARSE_DEPTH: the same 2 kB of text, 25× the nesting, ~4× the time."""
    shallow, deep = nested_divs(2_000), nested_divs(20_000)
    from selectolax.lexbor import LexborHTMLParser

    started = time.perf_counter()
    LexborHTMLParser(deep)
    deep_seconds = time.perf_counter() - started
    started = time.perf_counter()
    LexborHTMLParser(shallow)
    shallow_seconds = time.perf_counter() - started
    # This is a characterisation of the library, not our code: it must stay superlinear, otherwise
    # the guard's threshold is unjustified and this test should be re-thought.
    assert deep_seconds > shallow_seconds * 3, f"{deep_seconds:.3f}s vs {shallow_seconds:.3f}s"


def test_plain_text_survives_a_nesting_bomb_quickly():
    markup = nested_divs(50_000, "真实文字 real words")
    started = time.perf_counter()
    text = plain_text(markup)
    elapsed = time.perf_counter() - started
    assert text == "真实文字 real words"
    # measured on an idle box: 6.5s for the same markup through Lexbor, 0.02s through the guard
    assert elapsed < 2.0, f"the linear fallback should not cost {elapsed:.1f}s"


def test_a_feed_that_declares_entities_is_refused_before_parsing(allow_private):
    """Billion laughs: feedparser resolves internal entities, ~10⁴× amplification before we see an item.

    External entity declarations are left alone (feedparser does not fetch them and real feeds do
    declare them); what we refuse is any ``<!ENTITY`` declaration, which no real feed needs.
    """
    payloads = {
        "billion": (
            '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
            '<!ENTITY b "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;"><!ENTITY c "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">'
            '<!ENTITY d "EXPANDED">]>'
            '<rss version="2.0"><channel><title>&a;</title>'
            '<item><title>&a;</title><link>http://example.test/1</link></item></channel></rss>'
        ),
        "xxe_file": (
            '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<rss version="2.0"><channel><title>t</title>'
            '<item><title>start &xxe; end</title><link>http://example.test/1</link></item>'
            "</channel></rss>"
        ),
        "xxe_ssrf": (
            '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "http://169.254.169.254/latest/meta-data/">]>'
            '<rss version="2.0"><channel><title>t</title>'
            '<item><title>start &xxe; end</title><link>http://example.test/1</link></item></channel></rss>'
        ),
    }
    for name, document in payloads.items():
        _mount_feed(f"/{name}.xml", document.encode())
        with pytest.raises(safe.FetchError) as excinfo:
            rss.RssAdapter().discover(_source(f"/{name}.xml"))
        error = excinfo.value
        assert error.error_class == "permanent", name
        assert "entit" in str(error).lower(), name
    # and the guard is not a sledgehammer: character references and a plain external DTD still parse
    _mount_feed("/clean.xml", (
        '<?xml version="1.0"?><!DOCTYPE rss PUBLIC "-//Netscape//DTD RSS 0.91//EN">'
        '<rss version="2.0"><channel><title>t</title><item>'
        "<title>合成 &#8203; &amp; 真内容 with a numeric character reference</title>"
        "<link>https://example.test/1</link></item></channel></rss>"
    ).encode())
    result = rss.RssAdapter().discover(_source("/clean.xml"))
    assert result.items[0].title.startswith("合成")


# ───────────────────── robots.txt: keys, limits, redirects ─────────────────────
@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("HTTP://Example.COM:80/a?b=1#c", "http://example.com"),  # default port dropped
        ("http://x@victim.example/secret", "http://victim.example"),  # userinfo is not an origin
        ("http://a@victim.example/x", "http://victim.example"),  # ... so it is not a cache key either
        ("https://example.com:443/", "https://example.com"),
        ("http://[2001:db8::1]/x", "http://[2001:db8::1]"),
        ("http://example.com:8080/a?b=1", "http://example.com:8080"),
        ("http://[2001:db8::1]:8080/x", "http://[2001:db8::1]:8080"),
    ],
)
def test_origin_of_normalizes(url, origin):
    assert robots.origin_of(url) == origin


@pytest.mark.parametrize("url", ["http://exa mple.com/x", "http://ⓔxample.com/", "http://.example.com/",
                               "http://example.com./", "/no-origin"])
def test_origin_of_refuses_what_it_cannot_name(url):
    with pytest.raises(safe.FetchError) as excinfo:
        robots.origin_of(url)
    assert excinfo.value.error_class == "permanent"


def test_robots_cache_is_bounded(monkeypatch):
    """One hostile feed can name 10 000 hosts; the cache must not grow with it."""
    calls: list[str] = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return safe.FetchResult(url=url, final_url=url, status=404, headers={}, body=b"")

    monkeypatch.setattr(safe, "fetch", fake_fetch)
    for index in range(robots.MAX_CACHED_ORIGINS + 300):
        robots.allowed(f"http://host-{index}.test/article")
    assert len(robots.cached_origins()) <= robots.MAX_CACHED_ORIGINS


def test_redirect_to_a_disallowing_origin_is_refused_after_the_fetch(monkeypatch):
    """robots.txt belongs to the origin we asked; a redirect must not smuggle us past another one."""
    rules = {
        "http://example.com": b"User-agent: *\nAllow: /\n",
        "http://quiet.example": b"User-agent: *\nDisallow: /\n",
    }

    def fake_fetch(url, **kwargs):
        origin = url.rsplit("/robots.txt", 1)[0]
        body = rules.get(origin)
        if body is None:
            return safe.FetchResult(url=url, final_url=url, status=404, headers={}, body=b"")
        return safe.FetchResult(url=url, final_url=url, status=200, headers={}, body=body)

    monkeypatch.setattr(safe, "fetch", fake_fetch)
    assert robots.allowed("http://example.com/feed.xml") is True
    assert robots.allowed("http://quiet.example/page") is False
    assert robots.redirect_disallowed("http://example.com/feed.xml", "http://example.com/feed.xml?v=2") is False
    assert robots.redirect_disallowed("http://example.com/feed.xml", "http://quiet.example/feed.xml") is True


def test_rss_adapter_refuses_a_cross_origin_redirect_that_says_no(monkeypatch, allow_private):
    """End to end through the adapter: the moved feed's own robots.txt governs the moved document."""
    seen: list[str] = []

    def fake_fetch(url, **kwargs):
        if url.endswith("/robots.txt"):
            # the origin we were asked about says yes, the origin we were redirected to says no
            allowed_origin = "127.0.0.1" in url
            body = b"User-agent: *\nAllow: /\n" if allowed_origin else b"User-agent: *\nDisallow: /\n"
            return safe.FetchResult(url=url, final_url=url, status=200, headers={}, body=body)
        seen.append(url)
        return safe.FetchResult(
            url=url, final_url="http://nowhere.example/feed.xml", status=200,
            headers={"content-type": "application/rss+xml"}, body=b"<rss><channel></channel></rss>",
        )

    monkeypatch.setattr(safe, "fetch", fake_fetch)
    with pytest.raises(safe.FetchError) as excinfo:
        rss.RssAdapter().discover(_source("/feed.xml"))
    assert excinfo.value.error_class == "rights"
    assert "redirect" in str(excinfo.value)


# ─────────────────── hostile text on its way into Postgres (NUL, invisibles) ───────────────────
def test_clean_ws_and_plain_text_strip_nul_and_invisibles():
    assert clean_ws("标题\x00尾") == "标题尾"
    assert clean_ws("a\x00b") == "ab"
    assert clean_ws("x\u200b\ufeff\u200ey") == "xy"  # zero width + BOM + RLO are invisible
    assert plain_text("<p>a\x00b</p>") == "ab"
    assert plain_text("<p>\x1b[31mred\x07</p>") == "[31mred"
    assert sanitize_text("\x00") == ""
    assert clean_ws("  \x00  ") is None  # nothing left is not a value


def test_a_feed_title_with_a_nul_byte_still_reaches_the_database(allow_private, clean_db):
    """One 0x00 used to abort the whole poll transaction: Postgres has no NUL in text (DoS by title)."""
    _mount_feed("/nul.xml", (
        '<rss version="2.0"><channel><title>t</title>'
        '<item><title>合成&#0;标题</title><link>http://example.test/nul</link></item>'
        "</channel></rss>"
    ).encode())
    result = rss.RssAdapter().discover(_source("/nul.xml"))
    assert "\x00" not in result.items[0].title, "the adapter must sanitize before the database sees it"
    import psycopg

    with pytest.raises(psycopg.DataError):  # the hazard the sanitizer removes, for the record
        _insert_article(_insert_source("sec_hazard"), "http://example.test/hazard",
                        feed_summary="合成\0标题")
    source_id = _insert_source("sec_nul")
    article_id = ids.new_id("art")
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,"
            " status, feed_summary) VALUES (%s, %s, %s, %s, %s, 'discovered', %s)",
            (article_id, source_id, result.items[0].url, "fp", result.items[0].title,
             plain_text("<p>摘要\x00摘要</p>")),
        )
        row = c.execute("SELECT original_title, feed_summary FROM articles WHERE id = %s",
                        (article_id,)).fetchone()
    assert "\x00" not in row["original_title"] and "\x00" not in row["feed_summary"]


def test_extract_revision_sanitizes_text_before_insert(monkeypatch, clean_db):
    """The extract job is where page text meets the database; it must not be a crash site."""
    source_id = _insert_source("sec_extract_nul", rights_mode="full")
    article_id = _insert_article(source_id, "http://example.test/nul-page", feed_summary=None)
    page = (
        "<html><body><article>"
        + "".join(f"<p>合成段落 {i} \x00 with a nul and a zero width space \u200b</p>" for i in range(40))
        + "</article></body></html>"
    )
    monkeypatch.setattr(robots, "allowed", lambda url, **kw: True)
    monkeypatch.setattr(
        extract_job, "fetch",
        lambda url, **kw: SimpleNamespace(status=200, headers={"content-type": "text/html"},
                                         body=page.encode(), final_url=url),
    )
    job = SimpleNamespace(payload={"article_id": article_id})
    outcome = extract_job.handle(job)
    with db.conn() as c:
        texts = [r["text"] for r in c.execute(
            "SELECT text FROM source_segments WHERE revision_id = %s", (outcome["revision_id"],)).fetchall()]
    assert texts, "the page should have produced segments"
    assert all("\x00" not in t and "\u200b" not in t for t in texts)


def test_response_headers_cannot_bloat_the_validator_columns():
    """A 300 kB ETag is stored on the source row and echoed back on every conditional GET."""
    big = SimpleNamespace(headers={"etag": '"' + "E" * 300_000 + '"', "last-modified": "now\r\nX: 1"},
                         status=200)
    etag, last_modified = carry_validators(big, {"etag": None, "last_modified": None})
    assert etag is not None and len(etag) <= VALIDATOR_MAX_CHARS
    assert "\r" not in etag and "\n" not in etag
    assert last_modified is not None and "\r" not in last_modified and "\n" not in last_modified
    # an empty header value falls back to what we already knew, still capped
    etag, _ = carry_validators(SimpleNamespace(headers={}, status=200),
                              {"etag": "F" * 5000, "last_modified": None})
    assert len(etag) <= VALIDATOR_MAX_CHARS


@pytest.mark.parametrize(
    "content_type",
    ["text/html; charset=utf-8", "text/html; charset=💩-8", "text/html; charset=utf-16",
     "text/html; charset=x-gbk", "text/html; charset=" + "A" * 300, "text/html; charset=",
     "text/html; charset='utf-8'", "charset", "text/html; charset=utf-8;charset=x"],
)
def test_decode_html_survives_any_declared_charset_without_nul(content_type):
    """A source may name any charset it likes: we may mangle the text, we may not crash or store NUL."""
    for body in ["中文".encode(), b"\x00\x00ab\x00", b"", b"\xff\xfe", "中文".encode("gbk")]:
        text = decode_html(body, {"content-type": content_type})
        assert isinstance(text, str) and "\x00" not in text


def test_decode_html_uses_the_declared_charset_when_it_is_real():
    assert decode_html("中文".encode("gbk"), {"content-type": "text/html; charset=gbk"}) == "中文"
    assert decode_html("中文".encode("gb2312"), {"content-type": "text/html; charset=gb2312"}) == "中文"
    assert decode_html("中文".encode("big5-hkscs"), {"content-type": 'charset="big5-hkscs"'}) == "中文"
    assert decode_html("中文".encode(), {"content-type": "text/html; charset=nonsense"}) == "中文"


def test_a_feed_cannot_park_a_stadium_in_the_headline(allow_private):
    """The entity guard above is the main defence; the title cap is the one behind it.

    feedparser resolves internal entities itself (up to ~800 kB per value, measured), so a headline
    must never reach the database or a prompt at source-declared length.
    """
    huge = "扩" * 40_000
    _mount_feed("/huge.xml", (
        f"<rss version='2.0'><channel><title>t</title><item><title>{huge}</title>"
        "<link>https://example.test/1</link></item></channel></rss>"
    ).encode())
    item = rss.RssAdapter().discover(_source("/huge.xml")).items[0]
    assert len(item.title) <= MAX_TITLE_CHARS + 1  # the ellipsis is the one character it may add
    assert item.title.endswith("…")  # truncated, and visibly so


def test_a_link_longer_than_a_browser_address_bar_is_not_a_link():
    assert item_url("https://example.test/" + "a" * 5000, base=BASE) is None
    assert item_url("https://example.test/" + "a" * 100, base=BASE) is not None


def test_parse_date_ignores_an_absurdly_long_candidate():
    assert parse_date("2026-05-01T09:30:00+08:00") is not None
    assert parse_date("x" * 100_000) is None


# ─────────────────── links a source hands us, later rendered on the site ───────────────────
BASE = "https://example.test/blog/feed.xml"


@pytest.mark.parametrize(
    "href",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "java\tscript:alert(1)",
        " \tjavascript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
        "data:image/svg+xml,<svg onload=alert(1)>",
        "vbscript:msgbox(1)",
        "livescript:x",
        "view-source:https://example.test",
        "file:///etc/passwd",
        "mailto:someone@example.test",
        "about:blank",
        "#fragment-only",
        "http://user:pw@example.test/a",
        "http://attacker@169.254.169.254/",
        "http://example.test\\@169.254.169.254/",
        "\\\\169.254.169.254\\share",
        "http://exa mple.test/",
        "http://ⓔxample.test/",
        "http://例え.テスト/",
        "http://2130706433/",
        "http://0177.0.0.1/",
        "http://0x7f.1/",
        "http://example.test/a\x00b",
        "http://example.test/a\nb",
        "http://example.test%2f.@x/",
        "http://.example.test/",
        "http://example..test/",
        "http://1.2.3.4.5/",
        "http://localhost/x",
    ],
)
def test_item_url_refuses_hostile_links(href):
    assert item_url(href, base=BASE) is None


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("https://example.test/post/1", "https://example.test/post/1"),
        ("/post/2?utm_source=weixin", "https://example.test/post/2"),
        ("post/3", "https://example.test/blog/post/3"),
        ("//other.example.test/post/4", "https://other.example.test/post/4"),  # same as a browser
        ("http://127.0.0.1:9399/blog/x.html", "http://127.0.0.1:9399/blog/x.html"),  # fixtures
        ("https://xn--r8jz45g.xn--zckzah/post", "https://xn--r8jz45g.xn--zckzah/post"),
        ("https://sub.domain.example.test/a%20b?keep=%2F#frag", "https://sub.domain.example.test/a%20b?keep=%2F"),
    ],
)
def test_item_url_keeps_ordinary_links(href, expected):
    assert item_url(href, base=BASE) == expected


def test_rss_adapter_drops_items_with_unsafe_links(allow_private):
    items = [
        {"title": "ok", "link": "https://example.test/ok"},
        {"title": "js", "link": "javascript:alert(1)"},
        {"title": "data", "link": "data:text/html,hi"},
        {"title": "userinfo", "link": "http://a:b@example.test/x"},
        {"title": "backslash", "link": "https://example.test\\@169.254.169.254/"},
        {"title": "unicode", "link": "https://例え.テスト/x"},
    ]
    body = ("<rss version='2.0'><channel><title>t</title>"
            + "".join(f"<item><title>{i['title']}</title><link>{i['link']}</link></item>" for i in items)
            + "</channel></rss>").encode()
    _mount_feed("/links.xml", body)
    result = rss.RssAdapter().discover(_source("/links.xml"))
    assert [item.title for item in result.items] == ["ok"]


def test_html_list_adapter_drops_unsafe_links_and_caps_items(allow_private):
    hrefs = ["ok.html", "javascript:alert(1)", "data:text/html,x", "http://u:p@example.test/a",
             "https://example.test\\@169.254.169.254/"]
    page = "<html><body>" + "".join(
        f"<article class='post'><a class='t' href='{h}'>标题 {i}</a></article>"
        for i, h in enumerate(hrefs)
    ) + "</body></html>"
    _mount_page("/nest/index.html", page.encode())
    result = html_list.HtmlListAdapter().discover(
        _list_source("/nest/index.html", title="a.t", link="a.t"))
    assert [item.title for item in result.items] == ["标题 0"]


def test_html_list_adapter_refuses_a_nesting_bomb_page(allow_private):
    """Before the fix: one 2 MB page of ``<div>`` = minutes of pinned CPU per extract attempt."""
    _mount_page("/nest/bomb.html", nested_divs(60_000, "字").encode())
    source = _list_source("/nest/bomb.html", item="article", link="a")
    started = time.perf_counter()
    with pytest.raises(safe.FetchError) as excinfo:
        html_list.HtmlListAdapter().discover(source)
    # ~15s unparsed on an idle box (and hours at the 5 MB fetch cap); the guard costs 0.03s
    assert time.perf_counter() - started < 8
    error = excinfo.value
    assert error.error_class == "permanent"
    assert "parse" in str(error)  # poll_source maps this to the parse_error outcome


def test_html_list_caps_max_items_at_a_hard_ceiling(allow_private):
    page = "<html><body>" + "".join(
        f"<article class='post'><a class='t' href='p{i}.html'>t{i}</a></article>" for i in range(500)
    ) + "</body></html>"
    _mount_page("/nest/many.html", page.encode())
    assert len(html_list.HtmlListAdapter().discover(_list_source("/nest/many.html", max_items=999999)).items) \
        == html_list.HARD_MAX_ITEMS


def test_rss_drops_a_feed_body_too_big_or_too_deep_to_parse(allow_private):
    """content:encoded rides into the extract job; it must arrive parseable or not at all."""
    deep = nested_divs(MAX_PARSE_DEPTH + 500, "正文")
    body = ("<rss version='2.0' xmlns:content='http://purl.org/rss/1.0/modules/content/'>"
            "<channel><title>t</title><item><title>deep</title><link>https://example.test/deep</link>"
            "<content:encoded><![CDATA[" + deep + "]]></content:encoded></item></channel></rss>").encode()
    _mount_feed("/deep.xml", body)
    result = rss.RssAdapter().discover(_source("/deep.xml"))
    assert [item.title for item in result.items] == ["deep"]  # the item is still discovered
    assert result.items[0].content_html is None  # but the body is fetched from the page, not the feed


def test_extract_job_degrades_a_bomb_page_to_the_feed_text(monkeypatch, clean_db):
    monkeypatch.setattr(robots, "allowed", lambda url, **kw: True)
    source_id = _insert_source("sec_bomb", rights_mode="full")
    article_id = _insert_article(source_id, "http://example.test/bomb", feed_summary="订阅给出的摘要文本")
    monkeypatch.setattr(
        extract_job, "fetch",
        lambda url, **kw: SimpleNamespace(status=200, headers={"content-type": "text/html"},
                                         body=nested_divs(80_000, "字").encode(), final_url=url),
    )
    outcome = extract_job.handle(SimpleNamespace(payload={"article_id": article_id}))
    # the wall-clock claim lives in the parser tests above; this one is about the honest outcome,
    # and it shares a Postgres with six other workers right now
    assert outcome["scope"] == "feed_excerpt"
    row = None
    with db.conn() as c:
        row = c.execute("SELECT extraction_status, extraction_scope, rights_decision->>'note' AS note"
                        " FROM article_revisions WHERE id = %s", (outcome["revision_id"],)).fetchone()
    assert row["extraction_status"] == "unsupported"
    assert "parser limits" in row["note"]


def test_jsonld_of_a_100k_deep_array_says_nothing_rather_than_crashing():
    """``json.loads`` raises RecursionError, which is not a ValueError: it used to take the job down."""
    html = ('<html><body><script type="application/ld+json">'
            + "[" * 200_000 + "]" * 200_000 + "</script></body></html>")
    started = time.perf_counter()
    assert extract_job.resolve_published_at(html, {}) == (None, None, None)
    assert time.perf_counter() - started < 5


# ───────────────────────────── helpers: fixture site + rows ─────────────────────────────
# A single http.server for the feed/page tests; routes are added per test before they are used.
_ROUTES: dict[str, bytes] = {}
_FEED_URL = ""  # set by the fixture below: http://127.0.0.1:<port>/…


class _Site(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):  # a client may abort a streamed body
        pass


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n", "text/plain")
            return
        body = _ROUTES.get(path)
        if body is None:
            self._send(404, b"<html><body>no route</body></html>")
            return
        self._send(200, body)

    def _send(self, status: int, body: bytes, content_type: str = "text/html; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)


@pytest.fixture(autouse=True)
def fixture_site():
    global _FEED_URL
    httpd = None
    last: Exception | None = None
    for _ in range(40):
        port = random.randint(9700, 9799)
        try:
            httpd = _Site(("127.0.0.1", port), _Handler)
            break
        except OSError as exc:
            last = exc
    if httpd is None:
        raise RuntimeError(f"no free port in 9700-9799: {last}")
    _ROUTES.clear()
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    _FEED_URL = f"http://127.0.0.1:{port}"
    try:
        yield
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _mount_feed(path: str, body: bytes) -> str:
    _ROUTES[path] = body
    return f"{_FEED_URL}{path}"


def _mount_page(path: str, body: bytes) -> str:
    _ROUTES[path] = body
    return f"{_FEED_URL}{path}"


def _source(path: str, *, adapter: str = "rss", **overrides) -> dict:
    """A source row as the adapters see it (a plain dict from ``cain.sources.registry``)."""
    config_: dict = {"feed_url": f"{_FEED_URL}{path}"} if adapter == "rss" else {}
    source = {
        "id": "sec_fixture",
        "homepage": f"{_FEED_URL}/",
        "adapter": adapter,
        "adapter_config": config_,
        "enabled": True,
        "priority": 50,
        "rights_mode": "full",
        "allow_model_processing": True,
    }
    source.update(overrides)
    return source


def _list_source(path: str, **config_overrides) -> dict:
    config = {"list_url": f"{_FEED_URL}{path}", "item": "article.post", "link": "a.t"}
    config.update(config_overrides)
    return _source(path, adapter="html_list", adapter_config=config)


def _insert_source(source_id: str, **overrides) -> str:
    row = {
        "id": source_id,
        "name": f"{source_id} synthetic source",
        "homepage": "http://example.test/",
        "source_type": "independent_blog",
        "adapter": "rss",
        "adapter_config": {"feed_url": "http://example.test/feed.xml"},
        "enabled": True,
        "poll_interval_s": 3600,
        "priority": 50,
        "rights_mode": "link_only",
        "rights_basis": "owned_fixture",
        "allow_model_processing": True,
    }
    row.update(overrides)
    values = [Jsonb(v) if k == "adapter_config" else v for k, v in row.items()]
    with db.conn() as c:
        c.execute(
            f"INSERT INTO sources ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})",
            values,
        )
    return source_id


def _insert_article(source_id: str, url: str, *, feed_summary: str | None = None) -> str:
    article_id = ids.new_id("art")
    with db.conn() as c:
        c.execute(
            "INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,"
            " status, feed_summary) VALUES (%s, %s, %s, %s, %s, 'discovered', %s)",
            (article_id, source_id, url, "fp" * 8, "合成标题 synthetic headline", feed_summary),
        )
    return article_id
