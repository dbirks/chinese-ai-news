"""Settings come from two places:

1. Environment (secrets, URLs, process knobs) via `settings()` — prefix CAIN_, e.g. CAIN_DATABASE_URL.
2. `config/pipeline.toml` (tunable behaviour: stage concurrency, models per role, cadences, budgets,
   ranking weights) via `pipeline_config()`. Re-read when the file's mtime changes, so operators and
   agents can tune a running worker without a deploy. Path override: CAIN_PIPELINE_CONFIG.
"""
from __future__ import annotations

import functools
import os
import pathlib
import re
import secrets
import tomllib
from typing import Any

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_SERVER_DIR = pathlib.Path(__file__).resolve().parents[2]

MASK = "[redacted]"
# Fields that must never come back from str()/repr() of the settings object (log lines, tracebacks).
_SECRET_FIELDS = frozenset({"llm_api_key", "admin_token", "session_secret", "database_url"})
_URL_CREDENTIALS = re.compile(r"(://[^/@:]{0,64}):[^@/]{1,256}@")

# Salt for rate-limit pseudonyms when CAIN_SESSION_SECRET is unset. Generated once per process so
# hashes stay stable inside it; a restart rotates them, which only resets the sliding windows.
_PROCESS_SESSION_SALT: str | None = None
# CAIN_SESSION_SECRET exactly as configured, remembered by the validator: `session_secret` itself
# holds the effective salt once defaults are applied, so the startup check needs the raw value.
_SESSION_SECRET_RAW: dict[str, str] = {"configured": ""}


def _process_session_salt() -> str:
    global _PROCESS_SESSION_SALT
    if _PROCESS_SESSION_SALT is None:
        _PROCESS_SESSION_SALT = secrets.token_hex(32)
    return _PROCESS_SESSION_SALT


def effective_session_secret() -> str:
    """Salt to use for hashed client ids: the configured secret, or a random per-process one."""
    return settings().session_secret or _process_session_salt()


def configured_session_secret() -> str:
    """The CAIN_SESSION_SECRET value exactly as configured ('' when unset).

    Touches ``settings()`` first: the raw value is recorded while the (cached) settings object is
    built, so a caller must not read the record before that happens.
    """
    settings()
    return _SESSION_SECRET_RAW["configured"]


def session_secret_weak() -> bool:
    """True when CAIN_SESSION_SECRET is unset or too short to be a good salt (startup warning)."""
    return len(configured_session_secret()) < 32


#: What `cain api` uses unless the environment says otherwise: a public request must fail fast with a
#: 503 (10 s statement timeout, 2 s pool wait, no unbounded queue) rather than hang the site.
API_DB_DEFAULTS = {
    "CAIN_DB_STATEMENT_TIMEOUT_MS": "10000",
    "CAIN_DB_POOL_TIMEOUT_S": "2",
    "CAIN_DB_POOL_MAX_WAITING": "24",
}


def apply_api_db_defaults() -> None:
    """Called by `cain api` before the pool opens; explicit CAIN_DB_* env values win."""
    for key, value in API_DB_DEFAULTS.items():
        os.environ.setdefault(key, value)
    settings.cache_clear()  # settings() is cached: re-read the environment


def mask_secret(value: str) -> str:
    """Hide the password in a DSN and empty secrets, for reprs and error messages."""
    if not value:
        return ""
    return _URL_CREDENTIALS.sub(rf"\1:{MASK}@", value)


def is_production() -> bool:
    """True when deployed as the public site (CAIN_ENVIRONMENT=production)."""
    return settings().environment.strip().lower() in ("production", "prod")


def api_docs_enabled() -> bool:
    """Serve /api/docs, /api/redoc and /api/openapi.json?

    ``CAIN_API_DOCS=auto`` (the default) publishes the API surface in development and hides it in
    production: the docs pages need inline scripts our CSP blocks anyway, and the spec hands an
    attacker the whole admin surface for free. The production switch is ``CAIN_ENVIRONMENT``, set
    in the deployment, not in the code.
    """
    mode = settings().api_docs.strip().lower()
    if mode in ("on", "true", "1", "yes"):
        return True
    if mode in ("off", "false", "0", "no"):
        return False
    return not is_production()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CAIN_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://cain:cain@127.0.0.1:55433/cain"
    db_pool_size: int = 24  # 18 worker threads + dispatcher (owner 2026-12-02)
    # LLM Collective (OpenAI-compatible). The base URL and key are operator secrets: no default host
    # ships with the code, so a public checkout can never point workers at someone's private gateway.
    llm_base_url: str = ""
    llm_api_key: str = ""
    # "fake" forces the deterministic fake provider (tests/CI/demo).
    llm_provider: str = "collective"
    admin_token: str = ""            # bootstrap admin login secret; empty disables admin login
    # Salt for rate-limit pseudonyms; empty = random per-process value (see _process_session_salt).
    session_secret: str = ""
    # Deployment environment: "production" turns on the public-internet defaults (no API docs).
    environment: str = "dev"
    # auto = off in production, on elsewhere; "on"/"off" force it (SEC: docs publish the surface).
    api_docs: str = "auto"
    # ── HTTP hardening (SEC) ────────────────────────────────────────────────────────────────
    # Bodies are refused before they are parsed; 64 KiB is generous for the admin/editorial forms.
    api_max_body_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    # Sent on https responses only (keyed off public_base_url, never the Host header).
    hsts_max_age_s: int = Field(default=31_536_000, ge=0)  # 0 disables
    hsts_include_subdomains: bool = True
    # ── Database resilience (SEC) ───────────────────────────────────────────────────────────
    # Defaults suit long-running work (worker, bootstrap, backups, ops CLI): no statement timeout and
    # a patient pool. `cain api` tightens them for the public HTTP process (see API_DB_DEFAULTS),
    # unless the environment sets them explicitly.
    db_statement_timeout_ms: int = Field(default=0, ge=0)   # server-side per-statement timeout; 0 = off
    db_connect_timeout_s: int = Field(default=5, ge=1, le=60)
    db_pool_timeout_s: float = Field(default=30.0, gt=0)     # wait for a free pooled connection
    db_pool_max_waiting: int = Field(default=0, ge=0)        # 0 = unlimited queue
    db_pool_max_idle_s: int = Field(default=120, ge=1)

    def __repr_args__(self):
        """Keep secrets out of reprs and log lines (``str(settings())`` must be safe to print)."""
        for name, value in super().__repr_args__():
            if name in _SECRET_FIELDS and isinstance(value, str) and value:
                yield name, MASK if name != "database_url" else mask_secret(value)
            else:
                yield name, value

    @model_validator(mode="after")
    def _fill_session_secret(self) -> Settings:
        _SESSION_SECRET_RAW["configured"] = self.session_secret
        if not self.session_secret:
            self.session_secret = _process_session_salt()
        return self
    pipeline_config: str = str(REPO_SERVER_DIR / "config" / "pipeline.toml")
    sources_file: str = str(REPO_SERVER_DIR / "config" / "sources.yaml")
    public_base_url: str = "http://localhost:5173"
    user_agent: str = "ChineseAINewsBot/0.1 (+https://github.com/dbirks/chinese-ai-news)"
    # Sent on every LLM Collective call. The Collective's Activity page labels clients by the
    # User-Agent's leading product token, so this shows up there as "chinese-ai-news".
    # Keep the token free of words the Collective maps to other tools (e.g. "python/", "codex", "pi (").
    llm_user_agent: str = "chinese-ai-news/0.1 (+https://github.com/dbirks/chinese-ai-news)"
    fetch_allow_private: bool = False  # ONLY tests may set this (local fixture servers)
    worker_id: str = ""
    # Wikipedia backgrounds for people/organizations (D-030). Tests turn it off so nothing touches the network.
    entity_profiles: bool = True
    # Private SearXNG used for entity backgrounds (D-031); empty = no web search (tests, offline demo).
    search_url: str = ""


@functools.cache
def settings() -> Settings:
    return Settings()


_cfg_cache: dict[str, Any] = {"mtime": None, "data": None}


def pipeline_config() -> dict[str, Any]:
    path = pathlib.Path(os.environ.get("CAIN_PIPELINE_CONFIG", settings().pipeline_config))
    mtime = path.stat().st_mtime
    if _cfg_cache["mtime"] != mtime:
        _cfg_cache["data"] = tomllib.loads(path.read_text())
        _cfg_cache["mtime"] = mtime
    return _cfg_cache["data"]
