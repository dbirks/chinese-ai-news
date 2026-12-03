"""FastAPI application factory (docs/ARCHITECTURE.md §1, §8, §9).

Security headers on *every* response type (API JSON, SPA HTML, /assets, feeds, 404/405/500/304):
CSP, nosniff, referrer/frame/permissions policy, COOP/CORP, and HSTS when the configured public
base URL is https. Plus request ids, typed error envelopes (no exception text), request body size
limits, database fail-fast 503s, and the static SPA build (``CAIN_WEB_DIST``, default
``<repo>/web/dist``) served at ``/`` with an index.html fallback that can only reach public build
output — never dotfiles, source maps, parent directories or symlinks out of the build directory.
"""
from __future__ import annotations

import json
import mimetypes
import os
import pathlib
import re
import urllib.parse
import uuid

import psycopg
import psycopg_pool
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cain import log
from cain.api import public, syndication
from cain.config import api_docs_enabled, is_production, session_secret_weak, settings

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]  # <repo>/web/dist lives here

logger = log.get("api.app")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; object-src 'none'")
PERMISSIONS_POLICY = ("accelerometer=(), attribution-reporting=(), autoplay=(), camera=(), "
                      "display-capture=(), fullscreen=(self), geolocation=(), gyroscope=(), "
                      "magnetometer=(), microphone=(), midi=(), payment=(), usb=()")
COOP = "same-origin"
CORP_SAME_ORIGIN = "same-origin"
CORP_CROSS_ORIGIN = "cross-origin"  # feeds are for other people's readers; assets for the CDN

_NO_STORE_PREFIXES = ("/api/health", "/api/live", "/api/search",
                      "/api/docs", "/api/redoc", "/api/openapi.json")
# Admin data is per-operator and changes with every action: never cacheable, never shared.
ADMIN_PREFIX = "/api/admin"
ADMIN_CACHE = "private, no-store"
# HTML app shell and build files reached through the SPA fallback: revalidate, never stale-serve
# (a redeploy deletes the old hashed bundles, so a cached shell would 404 its own assets).
HTML_CACHE = "no-cache"
STATIC_CACHE = "public, max-age=86400"
# Vite asset names carry a content hash, so they never change under the same URL (NFR-03).
ASSET_CACHE = "public, max-age=31536000, immutable"

_STATUS_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 410: "gone", 413: "payload_too_large",
    422: "validation_error", 429: "rate_limited", 500: "internal_error", 503: "unavailable",
}
_NOT_FOUND = {"code": "not_found", "message": "Not found."}

# Request ids are echoed back into a response header and into logs: keep them short and boring.
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
# Path characters that must never reach the filesystem (control bytes, NUL, Windows tricks).
_UNSAFE_PATH_RE = re.compile(r"[\x00-\x1f\x7f\\<>:*?\"|]")
# Control bytes anywhere in the request target: they turn into driver errors (a NUL in a query
# parameter makes Postgres abort the statement, which surfaced as an unauthenticated 500).
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_VALIDATION_MSGS = 200
_MAX_VALIDATION_CHARS = 2000
# Only build output is served straight from the dist directory; everything else (dotfiles,
# ``.map`` source maps, ``.ts`` sources, ``.sql``) falls through to the index.html shell.
_SERVABLE_SUFFIXES = frozenset({
    ".html", ".css", ".js", ".json", ".webmanifest",
    ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".txt", ".xml", ".wasm",
})


# ─────────────── response envelope ───────────────

def _request_id_of(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _error_body(code: str, message: str, request_id: str | None) -> dict:
    return {"error": {"code": code, "message": message[:_MAX_VALIDATION_CHARS],
                      "request_id": request_id}}


def _error_json(status: int, code: str, message: str, request: Request,
                headers: dict | None = None) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content=_error_body(code, message, _request_id_of(request)),
                        headers=headers)


# ─────────────── security headers ───────────────

def hsts_header() -> str | None:
    """HSTS only when the site is actually published over https (config, never the Host header)."""
    s = settings()
    if not s.public_base_url.lower().startswith("https://") or s.hsts_max_age_s <= 0:
        return None
    value = f"max-age={s.hsts_max_age_s}"
    if s.hsts_include_subdomains:
        value += "; includeSubDomains"
    return value


def _is_admin(path: str) -> bool:
    return path == ADMIN_PREFIX or path.startswith(f"{ADMIN_PREFIX}/")


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _is_asset(path: str) -> bool:
    """Only ``/assets`` is Vite's content-hashed directory; ``/fonts`` and the dist root are not."""
    return path.startswith("/assets/")


def _corp_for(path: str) -> str:
    """Cross-origin resource policy: API/HTML are same-origin only; feeds/assets are readable."""
    if _is_api(path) or _is_admin(path) or _is_asset(path) or path.startswith("/fonts/"):
        return CORP_SAME_ORIGIN
    return CORP_CROSS_ORIGIN


def security_headers(request_id: str, path: str) -> dict[str, str]:
    """The headers every response carries, whatever produced it (router, static, middleware, 413)."""
    headers = {
        "X-Request-ID": request_id,
        "Content-Security-Policy": CSP,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "DENY",
        "Permissions-Policy": PERMISSIONS_POLICY,
        "Cross-Origin-Opener-Policy": COOP,
        "Cross-Origin-Resource-Policy": _corp_for(path),
    }
    hsts = hsts_header()
    if hsts:
        headers["Strict-Transport-Security"] = hsts
    return headers


def cache_policy(path: str, method: str, status: int, existing: str | None = None) -> str | None:
    """Cache-Control to force for this response, or None to keep whatever the handler set.

    Handlers may be specific (the photo endpoint says a day, the feeds say ten minutes); we only
    override for admin, errors, the no-store list and hashed assets, and supply a public default
    where a missing header would let a shared cache improvise.
    """
    if _is_admin(path):
        return ADMIN_CACHE
    if status >= 400:
        # Error pages must never land in a shared cache: a 404 for a path someone else will
        # publish would be pinned for the whole max-age.
        return "no-store"
    if path.startswith(_NO_STORE_PREFIXES):
        return "no-store"
    if _is_asset(path):
        return ASSET_CACHE
    if existing:
        return None
    if _is_api(path):
        # Only idempotent reads are share-cacheable; a write receipt never is.
        return "public, max-age=60" if method in ("GET", "HEAD") else "no-store"
    return None


def _sanitize_request_id(raw: str | None) -> str:
    if raw and _REQUEST_ID_RE.match(raw):
        return raw
    return uuid.uuid4().hex


# ─────────────── request guards (SEC) ───────────────

def _bad_target(scope: Scope) -> bool:
    """True when the path or query carries control bytes (raw or percent-encoded).

    Such a request is never something a browser produced: a raw NUL reaches filesystem calls as a
    ``ValueError`` and a decoded one reaches SQL as a driver error, i.e. a free 500 for anyone who
    types ``?q=%00``. Refuse it at the edge instead.
    """
    try:
        query = (scope.get("query_string") or b"").decode("latin-1")
    except UnicodeDecodeError:  # pragma: no cover - latin-1 never fails
        return True
    return bool(_CONTROL_RE.search(str(scope.get("path", "")))
                or _CONTROL_RE.search(urllib.parse.unquote(query)))


class RequestGuardMiddleware:
    """The edge checks that must happen before anything else touches a request (SEC).

    Outermost and plain ASGI, so a rejected request costs one comparison instead of a buffer, a
    JSON parse and a pydantic walk:

    * control bytes (raw or ``%00``/``%0a`` encoded) in the path or query are refused with 400 —
      they would otherwise reach the filesystem as a ``ValueError`` or SQL as a driver error and
      come back as an unauthenticated 500;
    * bodies over ``CAIN_API_MAX_BODY_BYTES`` are refused with 413. ``Content-Length`` is checked
      first, then the bytes actually read, so the limit does not depend on a header the client
      controls.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = _sanitize_request_id(headers.get("x-request-id"))
        # Let the header middleware reuse this id, so logs and the response agree.
        scope.setdefault("state", {})["request_id"] = request_id
        limit = max(1024, settings().api_max_body_bytes)

        if _bad_target(scope):
            await _send_json(send, status=400, code="bad_request",
                             message="Malformed request target.", request_id=request_id,
                             path=scope.get("path", ""))
            return

        if scope.get("method", "").upper() not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        declared = headers.get("content-length")
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                size = -1
            if size < 0:
                await _send_json(send, status=400, code="bad_request",
                                 message="Invalid Content-Length.", request_id=request_id,
                                 path=scope.get("path", ""))
                return
            if size > limit:
                await _too_large(send, request_id, scope.get("path", ""), limit)
                return

        chunks: list[bytes] = []
        total = 0
        while True:
            message: Message = await receive()
            if message["type"] == "http.disconnect":
                return  # client hung up; nothing to answer
            if message["type"] != "http.request":
                continue
            body = message.get("body") or b""
            chunks.append(body if isinstance(body, bytes) else bytes(body))
            total += len(body)
            if total > limit:
                await _too_large(send, request_id, scope.get("path", ""), limit)
                return
            if not message.get("more_body"):
                break

        replayed = [{"type": "http.request", "body": b"".join(chunks), "more_body": False}]

        async def replay() -> Message:
            if replayed:
                return replayed.pop(0)
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)


async def _send_json(send: Send, *, status: int, code: str, message: str,
                     request_id: str, path: str) -> None:
    """Write a typed error envelope straight onto the wire (used above the ASGI app)."""
    body = json.dumps(_error_body(code, message, request_id), ensure_ascii=False).encode("utf-8")
    raw = [(b"content-type", b"application/json; charset=utf-8"),
           (b"content-length", str(len(body)).encode()),
           (b"cache-control", b"no-store")]
    raw += [(name.lower().encode("ascii"), value.encode("ascii"))
            for name, value in security_headers(request_id, path).items()]
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _too_large(send: Send, request_id: str, path: str, limit: int) -> None:
    await _send_json(send, status=413, code="payload_too_large",
                     message=f"Request body must not exceed {limit} bytes.",
                     request_id=request_id, path=path)


# ─────────────── static files ───────────────

def _public_file(rel_path: str) -> bool:
    """True when ``rel_path`` names build output that may be served to an anonymous reader."""
    if not rel_path or len(rel_path) > 1024 or _UNSAFE_PATH_RE.search(rel_path):
        return False
    parts = [p for p in rel_path.split("/") if p != ""]
    if not parts or any(p in (".", "..") or p.startswith(".") for p in parts):
        return False  # no dotfiles (.env, .git, .vite), no "." / ".." hops
    suffix = pathlib.PurePosixPath(parts[-1]).suffix.lower()
    return suffix in _SERVABLE_SUFFIXES and suffix != ".map"  # no source maps to the public


class GuardedStaticFiles(StaticFiles):
    """``/assets`` with dotfiles and source maps refused (Starlette would serve both happily)."""

    def __init__(self, directory: str) -> None:
        super().__init__(directory=directory, follow_symlink=False)

    def get_path(self, scope: Scope) -> str:
        path = super().get_path(scope)
        if not _public_file(path):
            raise HTTPException(status_code=404, detail=dict(_NOT_FOUND))
        return path


def _web_dist() -> pathlib.Path | None:
    """The SPA build directory, resolved (so ``..``/symlinks in the configured path cannot be
    used to widen what the fallback serves), or None when there is no build."""
    raw = os.environ.get("CAIN_WEB_DIST", "").strip()
    if raw == "":
        raw = str(REPO_ROOT / "web" / "dist")
    try:
        path = pathlib.Path(raw).expanduser().resolve()
    except OSError:  # pragma: no cover - unreadable/not-absolute config value
        return None
    return path if path.is_dir() else None


def _dist_file(dist: pathlib.Path, full_path: str) -> pathlib.Path | None:
    """Resolve a request path inside the build directory, or None if it is not a servable file."""
    if not _public_file(full_path):
        return None
    try:
        candidate = (dist / full_path).resolve()
        if not candidate.is_relative_to(dist) or not candidate.is_file():
            return None
    except (OSError, ValueError):  # NUL bytes, ENAMETOOLONG, symlink loops
        return None
    return candidate


def _file_response(path: pathlib.Path, *, cache: str) -> FileResponse:
    guessed, _ = mimetypes.guess_type(str(path))
    return FileResponse(str(path), media_type=guessed or "application/octet-stream",
                        headers={"Cache-Control": cache})


# ─────────────── app factory ───────────────

class HeadMethodMiddleware:
    """Answer HEAD exactly like GET, minus the body (RFC 9110 §9.3.2).

    FastAPI registers GET routes with no HEAD, so probes from monitoring, CDN prefetch and
    ``curl -I`` used to get 405 (or, worse, the SPA shell via the catch-all). Rewriting the method
    for routing and dropping the body on the way out keeps one code path for both verbs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "HEAD":
            await self.app(scope, receive, send)
            return
        get_scope: Scope = {**scope, "method": "GET"}

        async def send_without_body(message: Message) -> None:
            if message["type"] == "http.response.body":
                message = {"type": "http.response.body", "body": b"",
                           "more_body": bool(message.get("more_body"))}
            await send(message)

        await self.app(get_scope, receive, send_without_body)


def _warn_if_session_secret_weak() -> None:
    """Startup check (SEC): a weak/absent salt means rate-limit pseudonyms rotate on restart.

    Warns, never crashes — the API still works, the random per-process salt is safe, only the
    sliding windows forget failed logins across a restart.
    """
    if settings().admin_token and session_secret_weak():
        logger.warning("CAIN_SESSION_SECRET is unset or short; using a random per-process salt")


def _warn_if_insecure_switches() -> None:
    """Startup check (SEC): shout about the switches that only tests may turn on."""
    s = settings()
    if s.fetch_allow_private:
        logger.warning("CAIN_FETCH_ALLOW_PRIVATE is on: SSRF guard allows loopback/private hosts")
    if s.api_docs.strip().lower() in ("on", "true", "1", "yes") and is_production():
        logger.warning("CAIN_API_DOCS=on in production: the API surface is published")


def create_app() -> FastAPI:
    _warn_if_session_secret_weak()
    _warn_if_insecure_switches()
    docs = api_docs_enabled()
    app = FastAPI(
        title="Chinese AI News API",
        version="0.1.0",
        docs_url="/api/docs" if docs else None,
        redoc_url="/api/redoc" if docs else None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    app.include_router(public.router)
    app.include_router(syndication.router)  # /feed.xml, /rss.xml, /feeds/<section>.xml (docs/FEEDS.md)

    # Admin router is written by a parallel task; attach it when present.
    try:
        from cain.api.admin import router as admin_router  # type: ignore[import-not-found]
        app.include_router(admin_router)
    except ImportError:
        pass

    @app.middleware("http")
    async def security_and_headers(request: Request, call_next):
        # A request id we can echo and grep for — ours, or a boring client-supplied one. Never a
        # 3 KB echo of whatever arrived (header bloat, log and cache-key poisoning).
        request_id = _request_id_of(request) or _sanitize_request_id(
            request.headers.get("x-request-id"))
        request.state.request_id = request_id
        response = await call_next(request)
        path = request.url.path
        for name, value in security_headers(request_id, path).items():
            response.headers[name] = value
        forced = cache_policy(path, request.method, response.status_code,
                              response.headers.get("cache-control"))
        if forced is None and "cache-control" not in response.headers:
            forced = HTML_CACHE  # revalidate anything we did not explicitly make cacheable
        if forced is not None:
            response.headers["Cache-Control"] = forced
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            code = str(detail.get("code"))
            message = str(detail.get("message", ""))
        else:
            code = _STATUS_CODES.get(exc.status_code, "http_error")
            message = str(detail)
        headers = getattr(exc, "headers", None)
        return _error_json(exc.status_code, code, message, request, headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return _error_json(422, "validation_error",
                           "; ".join(_validation_messages(exc.errors())), request)

    @app.exception_handler(psycopg_pool.PoolTimeout)
    async def pool_timeout_handler(request: Request, exc: psycopg_pool.PoolTimeout):
        # Pool exhausted: answer 503 quickly instead of queueing the worker threads for 30 s.
        logger.warning("db pool exhausted", extra={"request_id": _request_id_of(request)})
        return _error_json(503, "unavailable", "Service temporarily unavailable.", request,
                           {"Cache-Control": "no-store", "Retry-After": "5"})

    @app.exception_handler(psycopg.errors.QueryCanceled)
    async def statement_timeout_handler(request: Request, exc: psycopg.errors.QueryCanceled):
        logger.warning("query canceled (statement_timeout)",
                       extra={"request_id": _request_id_of(request)})
        return _error_json(503, "unavailable", "Query timed out; service busy.", request,
                           {"Cache-Control": "no-store", "Retry-After": "5"})

    @app.exception_handler(psycopg.OperationalError)
    async def db_unavailable_handler(request: Request, exc: psycopg.OperationalError):
        # Connection lost/refused: honest 503, and no server text (it can name hosts/users).
        logger.error("database unavailable", extra={"request_id": _request_id_of(request)})
        return _error_json(503, "unavailable", "Service temporarily unavailable.", request,
                           {"Cache-Control": "no-store", "Retry-After": "5"})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        # Never the exception text: it can carry SQL, file paths, host names or tokens.
        logger.error("unhandled error", extra={"request_id": _request_id_of(request),
                                              "exc_type": type(exc).__name__})
        return _error_json(500, "internal_error", "Internal server error.", request,
                           {"Cache-Control": "no-store"})

    _mount_spa(app)
    # Outermost: compress text responses (the JS bundle and the CJK @font-face CSS shrink ~5-10x). NFR-03.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    app.add_middleware(HeadMethodMiddleware)
    # Outside even gzip: an oversized body is refused before anything buffers or parses it.
    app.add_middleware(RequestGuardMiddleware)
    return app


def _validation_messages(errors: list[dict]) -> list[str]:
    out = []
    for e in errors[:_MAX_VALIDATION_MSGS]:
        loc = ".".join(str(x) for x in e.get("loc", []) if x != "body")
        out.append(f"{loc}: {e.get('msg', 'invalid')}")
    if len(errors) > _MAX_VALIDATION_MSGS:
        out.append(f"(+{len(errors) - _MAX_VALIDATION_MSGS} more)")
    return out


def _mount_spa(app: FastAPI) -> None:
    dist = _web_dist()
    if dist is None:
        return
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", GuardedStaticFiles(str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str, request: Request):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                        "message": "API endpoint not found."})
        candidate = _dist_file(dist, full_path)
        if candidate is not None:
            cache = HTML_CACHE if candidate.suffix.lower() == ".html" else STATIC_CACHE
            return _file_response(candidate, cache=cache)
        index = dist / "index.html"
        if index.is_file():
            return _file_response(index, cache=HTML_CACHE)
        raise HTTPException(status_code=404, detail=dict(_NOT_FOUND))
