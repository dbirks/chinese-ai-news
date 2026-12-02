"""FastAPI application factory (docs/ARCHITECTURE.md §1, §8, §9).

Security headers, request IDs, typed error envelopes, cache-control policy and the static
SPA build (CAIN_WEB_DIST, default <repo>/web/dist) served at / with an index.html fallback.
"""
from __future__ import annotations

import mimetypes
import os
import pathlib
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles

from cain import log
from cain.api import public, syndication
from cain.config import session_secret_weak, settings

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]  # <repo>/web/dist lives here

logger = log.get("api.app")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'")

_NO_STORE_PREFIXES = ("/api/health", "/api/search")
# Admin data is per-operator and changes with every action: never cacheable, never shared.
ADMIN_PREFIX = "/api/admin"

_STATUS_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 410: "gone", 422: "validation_error",
    429: "rate_limited", 500: "internal_error", 503: "unavailable",
}


def _error_body(code: str, message: str, request: Request) -> dict:
    request_id = getattr(request.state, "request_id", None)
    return {"error": {"code": code, "message": message, "request_id": request_id}}


def _web_dist() -> pathlib.Path | None:
    raw = os.environ.get("CAIN_WEB_DIST", "").strip()
    if raw == "":
        raw = str(REPO_ROOT / "web" / "dist")
    path = pathlib.Path(raw)
    return path if path.is_dir() else None


def _warn_if_session_secret_weak() -> None:
    """Startup check (SEC): a weak/absent salt means rate-limit pseudonyms rotate on restart.

    Warns, never crashes — the API still works, the random per-process salt is safe, only the
    sliding windows forget failed logins across a restart.
    """
    if settings().admin_token and session_secret_weak():
        logger.warning("CAIN_SESSION_SECRET is unset or short; using a random per-process salt")


def create_app() -> FastAPI:
    _warn_if_session_secret_weak()
    app = FastAPI(
        title="Chinese AI News API",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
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
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/assets/") and response.status_code == 200:
            # Vite asset names carry a content hash, so they never change under the same URL (NFR-03).
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if request.url.path == ADMIN_PREFIX or request.url.path.startswith(f"{ADMIN_PREFIX}/"):
            # Every method, and even error responses: admin must never land in a shared cache.
            response.headers["Cache-Control"] = "private, no-store"
        elif (request.url.path.startswith("/api/") or request.url.path == "/api") \
                and request.method == "GET":
            if request.url.path.startswith(_NO_STORE_PREFIXES):
                response.headers["Cache-Control"] = "no-store"
            elif "cache-control" not in response.headers:
                response.headers["Cache-Control"] = "public, max-age=60"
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
        return JSONResponse(status_code=exc.status_code,
                            content=_error_body(code, message, request), headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422,
                            content=_error_body("validation_error",
                                                "; ".join(_validation_messages(exc.errors())), request))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        return JSONResponse(status_code=500,
                            content=_error_body("internal_error", "Internal server error.", request))

    _mount_spa(app)
    # Outermost: compress text responses (the JS bundle and the CJK @font-face CSS shrink ~5-10x). NFR-03.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    return app


def _validation_messages(errors: list[dict]) -> list[str]:
    out = []
    for e in errors:
        loc = ".".join(str(x) for x in e.get("loc", []) if x != "body")
        out.append(f"{loc}: {e.get('msg', 'invalid')}")
    return out


def _mount_spa(app: FastAPI) -> None:
    dist = _web_dist()
    if dist is None:
        return
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str, request: Request):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                        "message": "API endpoint not found."})
        candidate = (dist / full_path).resolve() if full_path else None
        if (candidate is not None and candidate.is_file()
                and candidate.is_relative_to(dist)):
            guessed, _ = mimetypes.guess_type(str(candidate))
            return FileResponse(str(candidate), media_type=guessed or "application/octet-stream")
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(str(index), media_type="text/html")
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "Not found."})
