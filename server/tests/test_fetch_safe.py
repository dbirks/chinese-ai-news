"""SEC-02 tests for cain.fetch.safe — no internet: local http.server + respx only."""
from __future__ import annotations

import gzip
import http.server
import ipaddress
import random
import socket
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import respx

from cain import config
from cain.fetch import safe

PUBLIC_IP = "93.184.216.34"

# Test-only DNS: only these hostnames exist, so a test can never reach a real resolver.
DNS_TABLE = {
    "example.com": [PUBLIC_IP],
    "93.184.216.34": [PUBLIC_IP],
    "localhost": ["127.0.0.1"],
    "rebind.example": ["127.0.0.1"],
    "internal.example": ["10.1.2.3"],
    "metadata.example": ["169.254.169.254"],
    "linklocal.example": ["fe80::1"],
    "multi.example": ["93.184.216.34", "192.168.1.5"],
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
        addresses = [host]  # real resolvers answer for IP literals too
    if addresses is None:
        raise socket.gaierror(f"test DNS table has no entry for {host!r}")
    rows = []
    for addr in addresses:
        family = socket.AF_INET6 if ":" in addr else socket.AF_INET
        rows.append((family, socket.SOCK_STREAM, 6, "", (addr, port)))
    return rows


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def allow_private(monkeypatch):
    """Tests only: permit loopback + non-standard ports (never on in production)."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", True)


# --------------------------------------------------------------------------- local server


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep pytest output clean
        pass

    def _send(self, status, body=b"", *, headers=None, content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/ok":
            self._send(200, "你好，合成页面".encode(), headers={"X-Sample": "yes"})
        elif path == "/host":
            self._send(200, self.headers.get("Host", "").encode())
        elif path == "/etag":
            if self.headers.get("If-None-Match") == '"v1"':
                self._send(304)
            else:
                self._send(200, b"fresh", headers={"ETag": '"v1"', "Last-Modified": "Tue, 07 May 2024 01:30:00 GMT"})
        elif path == "/a":
            self._send(302, b"", headers={"Location": "/b"})
        elif path == "/b":
            self._send(302, b"", headers={"Location": "./c"})
        elif path == "/c":
            self._send(200, b"chain-done")
        elif path == "/loop":
            self._send(302, b"", headers={"Location": "/loop"})
        elif path == "/big":
            self._send(200, b"x" * 5000)
        elif path == "/streambig":
            self._chunked([b"y" * 1000] * 12)
        elif path == "/gz":
            payload = gzip.compress(b"decompressed 1234" * 8)
            self._send(200, payload, headers={"Content-Encoding": "gzip"})
        elif path == "/retry":
            self._send(429, b"slow down", headers={"Retry-After": "120"})
        elif path == "/denied":
            self._send(403, b"no")
        elif path == "/gone":
            self._send(404, b"nope")
        elif path == "/boom":
            self._send(500, b"oops")
        elif path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n")
        else:
            self._send(404, b"unrouted")

    def _chunked(self, parts):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for part in parts:
            self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
        self.wfile.write(b"0\r\n\r\n")


@pytest.fixture
def server(allow_private):
    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            # our client aborts some streamed bodies (size limit) -> the handler's write fails;
            # that is the behaviour under test, not a server bug.
            pass

    last_error: Exception | None = None
    for _ in range(20):
        port = random.randint(9100, 9199)
        try:
            httpd = Server(("127.0.0.1", port), Handler)
        except OSError as exc:  # port taken by another worker
            last_error = exc
            continue
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
        return
    raise RuntimeError(f"no free port in 9100-9199: {last_error}")


# --------------------------------------------------------------------------- SSRF rejections


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/admin",
        "http://10.1.2.3/",
        "http://192.168.1.1/private",
        "http://172.16.0.9/x",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.example/latest/meta-data",
        "http://rebind.example/",  # hostname that resolves to loopback (DNS-rebinding shape)
        "http://multi.example/x",  # one public address, one private -> reject the whole host
        "http://linklocal.example/x",
        "http://[::1]/",
        "http://[fd00:ec2::254]/latest",
        "http://0.0.0.0/",
        "file:///etc/passwd",
        "ftp://example.com/pub",
        "http://example.com:8080/feed",
        "gopher://example.com:70/x",
        "//example.com/no-scheme",
    ],
)
def test_rejected_before_any_connection(url):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(url)
    assert excinfo.value.error_class == "permanent"
    assert excinfo.value.retry_after_s is None


def test_blocked_address_error_names_the_host():
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("http://rebind.example/feed.xml")
    assert "rebind.example" in str(excinfo.value)


def test_unknown_host_is_transient_not_permanent():
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("http://nope.example/x")
    assert excinfo.value.error_class == "transient"


# --------------------------------------------------------------------------- happy path / pinning


@respx.mock
def test_public_host_is_pinned_to_validated_ip_with_host_and_sni():
    route = respx.get(f"https://{PUBLIC_IP}/feed.xml").mock(
        return_value=httpx.Response(200, content=b"<rss/>", headers={"ETag": '"abc"'})
    )
    result = safe.fetch("https://example.com/feed.xml", etag='"prev"', last_modified="Tue, 07 May 2024 01:30:00 GMT")
    assert result.status == 200 and result.body == b"<rss/>"
    assert result.final_url == "https://example.com/feed.xml"  # never the pinned IP URL
    assert result.headers["etag"] == '"abc"'  # header keys are lowercased
    assert result.not_modified is False
    request = route.calls[0].request
    assert request.headers["host"] == "example.com"
    assert request.extensions.get("sni_hostname") == "example.com"
    assert request.headers["user-agent"] == config.settings().user_agent
    assert request.headers["if-none-match"] == '"prev"'
    assert request.headers["if-modified-since"] == "Tue, 07 May 2024 01:30:00 GMT"
    assert result.elapsed_s >= 0.0


@respx.mock
def test_redirect_to_private_address_is_rejected():
    respx.get(f"https://{PUBLIC_IP}/start").mock(return_value=httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"}))
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/start")
    assert excinfo.value.error_class == "permanent"


@respx.mock
def test_too_many_redirects_is_permanent():
    for hop in range(10):
        target = f"/h{hop + 1}" if hop < 9 else "/done"
        respx.get(f"https://{PUBLIC_IP}/h{hop}").mock(return_value=httpx.Response(302, headers={"Location": target}))
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/h0", max_redirects=5)
    assert excinfo.value.error_class == "permanent"
    assert "redirect" in str(excinfo.value).lower()


def test_redirect_chain_reports_final_url(server):
    result = safe.fetch(f"{server}/a")
    assert result.status == 200 and result.body == b"chain-done"
    assert result.final_url.endswith("/c")


def test_redirect_loop_bounded(server):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/loop", max_redirects=3)
    assert excinfo.value.error_class == "permanent"


def test_conditional_get_returns_not_modified(server):
    result = safe.fetch(f"{server}/etag", etag='"v1"')
    assert result.not_modified is True
    assert result.status == 304
    assert result.body == b""
    first = safe.fetch(f"{server}/etag")
    assert first.not_modified is False and first.headers["etag"] == '"v1"'
    assert first.headers["last-modified"] == "Tue, 07 May 2024 01:30:00 GMT"


def test_host_header_keeps_the_port(server):
    result = safe.fetch(f"{server}/host")
    assert result.body.decode() == server.split("//", 1)[1]  # "127.0.0.1:<port>"


def test_plain_get_body_and_headers(server):
    result = safe.fetch(f"{server}/ok")
    assert result.body.decode() == "你好，合成页面"
    assert result.headers["x-sample"] == "yes"
    assert result.url.startswith("http://127.0.0.1:")


# --------------------------------------------------------------------------- size limits


def test_content_length_over_limit_is_permanent(server):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/big", max_bytes=1000)
    assert excinfo.value.error_class == "permanent"
    assert "too large" in str(excinfo.value)


def test_streamed_body_over_limit_is_permanent(server):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/streambig", max_bytes=5000)
    assert excinfo.value.error_class == "permanent"


@respx.mock
def test_decompressed_size_counts_against_limit():
    bomb = gzip.compress(b"A" * 400_000)
    assert len(bomb) < 5_000  # the point of a decompression bomb
    respx.get(f"https://{PUBLIC_IP}/bomb").mock(
        return_value=httpx.Response(200, content=bomb, headers={"Content-Encoding": "gzip"})
    )
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/bomb", max_bytes=10_000)
    assert excinfo.value.error_class == "permanent"
    assert "too large" in str(excinfo.value)


@respx.mock
def test_unknown_content_encoding_is_refused():
    respx.get(f"https://{PUBLIC_IP}/compress").mock(
        return_value=httpx.Response(200, content=b"raw", headers={"Content-Encoding": "compress"})
    )
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch("https://example.com/compress")
    assert excinfo.value.error_class == "permanent"
    assert "content-encoding" in str(excinfo.value)


def test_gzip_body_is_decoded_within_limit(server):
    result = safe.fetch(f"{server}/gz", max_bytes=500_000)
    assert result.body == b"decompressed 1234" * 8


# --------------------------------------------------------------------------- error classes


def test_retry_after_seconds_is_transient(server):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/retry")
    assert excinfo.value.error_class == "transient"
    assert excinfo.value.retry_after_s == 120
    assert excinfo.value.status == 429


def test_503_retry_after_http_date():
    when = format_datetime(datetime.now(UTC) + timedelta(seconds=300), usegmt=True)
    with respx.mock:
        respx.get(f"https://{PUBLIC_IP}/soon").mock(
            return_value=httpx.Response(503, headers={"Retry-After": when}, content=b"back off")
        )
        with pytest.raises(safe.FetchError) as excinfo:
            safe.fetch("https://example.com/soon")
    assert excinfo.value.error_class == "transient"
    assert 240 <= excinfo.value.retry_after_s <= 300


@pytest.mark.parametrize(
    ("status", "error_class"),
    [(401, "rights"), (403, "rights"), (451, "rights"), (404, "permanent"), (410, "permanent"), (500, "transient"),
     (502, "transient")],
)
def test_status_error_classes(status, error_class):
    with respx.mock:
        respx.get(f"https://{PUBLIC_IP}/x").mock(return_value=httpx.Response(status, content=b"no"))
        with pytest.raises(safe.FetchError) as excinfo:
            safe.fetch("https://example.com/x")
    assert excinfo.value.error_class == error_class
    assert excinfo.value.status == status


def test_denied_and_gone_via_real_server(server):
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/denied")
    assert excinfo.value.error_class == "rights"
    with pytest.raises(safe.FetchError) as excinfo:
        safe.fetch(f"{server}/gone")
    assert excinfo.value.error_class == "permanent"


@pytest.mark.parametrize("exc", [httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow"), httpx.ConnectError("refused")])
def test_timeouts_and_connection_errors_are_transient(exc):
    with respx.mock:
        respx.get(f"https://{PUBLIC_IP}/slow").mock(side_effect=exc)
        with pytest.raises(safe.FetchError) as excinfo:
            safe.fetch("https://example.com/slow")
    assert excinfo.value.error_class == "transient"


def test_error_class_attribute_is_always_set():
    error = safe.FetchError("rights", "robots_disallowed")
    assert error.error_class == "rights"
    assert error.retry_after_s is None
    assert "robots_disallowed" in str(error)
