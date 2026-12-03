"""Admin/ops business logic (ADM-02..06, SRC-02/03/05, RNK-03, PIPE-09, AC-24/25/26).

Every function is a pure(ish) call taking explicit args and returning a plain JSON-able dict, so
both the HTTP endpoints (:mod:`cain.api.admin`) and the ops CLI (:mod:`cain.cli_ext.ops`) drive the
same behaviour with the same audit trail. ``actor`` distinguishes ``"admin"`` from ``"cli"``.

Writes always carry a non-empty ``reason`` and record an ``editorial_actions`` row (AC-21 style),
except where a lower-level module (``withdraw``, ``revoke_source_rights``, ``featured.override``)
already writes its own audit row — those are called rather than duplicated.

Hardening (security review 2026-12-03): reasons are length-capped here (so the CLI cannot smuggle
an unbounded one past the HTTP limits), ``adapter_config`` must stay a small flat map whose URLs are
public https addresses, cursors are bounded, and a new source is always created ``link_only`` and
disabled (D-038) however the caller phrases the request.
"""
from __future__ import annotations

import ipaddress
import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from cain import db, log
from cain.ids import new_id

logger = log.get("admin.service")

__all__ = [
    "RIGHTS_MODES",
    "AdminError",
    "approve_review",
    "budget_usage",
    "cancel_job",
    "check_source",
    "correct_translation",
    "create_source",
    "delete_glossary_sense",
    "disable_source",
    "enable_source",
    "feature_word",
    "get_article_detail",
    "hold_review",
    "jobs_overview",
    "list_article_annotations",
    "list_articles",
    "list_corrections",
    "list_sources",
    "login",
    "logout",
    "mark_cluster",
    "merge_cluster",
    "overview",
    "pin_article",
    "pin_cluster",
    "poll_source_now",
    "publish_article",
    "reclassify_article",
    "recompute_trends",
    "reject_review",
    "reprocess",
    "reprocess_article",
    "retire_glossary",
    "retry_job",
    "revoke_rights",
    "right",
    "split_cluster",
    "submit_url",
    "suppress_annotation",
    "suppress_article",
    "today_budget",
    "unpin_article",
    "update_correction",
    "update_glossary",
    "update_source",
    "withdraw_article",
    "withdraw_source_rights",
]

from cain.admin import auth

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_ADAPTERS = ("rss", "html_list")
# Input ceilings enforced here too, so the CLI/HTTP paths cannot drift apart (SEC, 2026-12-03).
_REASON_MAX = 4000
_TEXT_MAX = 2000
_URL_MAX = 2048
_CONFIG_MAX_KEYS = 32
_CONFIG_MAX_BYTES = 16_384
_CONFIG_MAX_DEPTH = 2
_CONFIG_STR_MAX = 2000
_CONFIG_LIST_MAX = 50
_CONFIG_INT_MAX = 100_000
_CONFIG_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
#: one inet_aton-style label (decimal, octal or hex): the shape getaddrinfo resolves to an address.
_ATON_LABEL_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]*|[0-9]+)$")
#: Cursor offsets are plain integers; refuse absurd values before they reach the planner.
_CURSOR_MAX_OFFSET = 1_000_000
_CURSOR_MAX_CHARS = 512
#: D-038: the site publishes full translations only, so ``summary_only`` and ``excerpt`` are gone —
#: a source is either ``full`` (publish the whole reviewed translation) or ``link_only`` (off).
RIGHTS_MODES = ("link_only", "full")
_SECTIONS = ("models_research", "voices", "open_source", "industry_society")
#: NFR-04: the ingest-to-publish window the overview measures (the spec's freshness target is 2 h)
LAG_WINDOW_HOURS = 24

# stage → the payload builder reprocess() uses to re-enqueue a pipeline stage manually.
_STAGE_PAYLOAD: dict[str, tuple[str, str]] = {
    # stage: (article_id_keyed?, id_field)
    "extract": ("article_id", "article"),
    "screen": ("revision_id", "current_revision"),
    "summarize": ("revision_id", "current_revision"),
    "review_summary": ("summary_id", "latest_summary"),
    "translate": ("revision_id", "current_revision"),
    "review_translation": ("translation_id", "latest_translation"),
    "annotate": ("revision_id", "current_revision"),
    "publish": ("article_id", "article"),
}


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


class AdminError(Exception):
    """Business-rule violation surfaced as an HTTP status by the endpoints (and an exit code by the CLI)."""

    def __init__(self, message: str, *, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _require_reason(reason: str | None) -> str:
    if not reason or not reason.strip():
        raise AdminError("reason is required", status=400)
    reason = reason.strip()
    if len(reason) > _REASON_MAX:
        raise AdminError(f"reason is too long ({len(reason)} chars, max {_REASON_MAX})", status=400)
    return reason


def _is_https(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)


def _public_https_url(url: str) -> bool:
    """True when an operator-supplied URL may ever be handed to :mod:`cain.fetch.safe`.

    ``https`` only, no credentials, port 443 (or none), and no address/names that point inside the
    network: uses the same allowlist-shaped IP rule as the fetcher (``fetch.safe._blocked_ip``, so a
    metadata endpoint or an IPv6-mapped loopback cannot pass here and fail there) plus a name check
    for ``localhost``/``*.local``/``*.internal``/single-label hosts. inet_aton spellings of loopback
    (``2130706433``, ``0x7f.1``, ``0177.0.0.1``) are refused too, because ``getaddrinfo`` accepts
    them and they have no business in a feed URL. This is a write-time gate: the fetcher repeats the
    IP check on the *resolved* address and pins DNS (SEC-02), so a public name that later rotates to
    127.0.0.1 is still refused when the poll runs.
    """
    from cain.fetch.safe import _blocked_ip

    if not _is_https(url):
        return False
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return False
    if not host or parts.username or parts.password:
        return False
    if any(ch in url for ch in ("\r", "\n", "\x00", " ", "\t")):
        return False  # request-splitting / parser-differential material, never a real feed URL
    if port not in (None, 443):
        return False
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return False
    if "." not in host:  # single-label name: resolved through the cluster's search domains
        return False
    if all(_ATON_LABEL_RE.match(label) for label in host.split(".")):
        # inet_aton forms — every label is decimal, octal or hex ("2130706433", "0177.0.0.1",
        # "0x7f.1") — which getaddrinfo turns straight back into 127.0.0.1. A real hostname always
        # has at least one alphabetic label.
        return False
    try:  # literal addresses are checked without a DNS lookup
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return not _blocked_ip(host)


def _canonical_ok(url: str) -> bool:
    from cain.extract.urls import canonicalize

    try:
        out = canonicalize(url)
    except Exception:  # noqa: BLE001 - malformed input
        return False
    return bool(out) and out.startswith("https://")


def _audit(c: Any, *, actor: str, action: str, target_type: str, target_id: str, reason: str,
           before: dict | None = None, after: dict | None = None) -> str:
    action_id = new_id("act")
    c.execute(
        """
        INSERT INTO editorial_actions (id, actor, action, target_type, target_id, reason, before, after)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (action_id, actor, action, target_type, target_id, reason,
         db.Jsonb(before) if before is not None else None,
         db.Jsonb(after) if after is not None else None),
    )
    return action_id


# ─────────────── auth (thin wrappers so the CLI/HTTP share one entry) ───────────────

def login(request: Any, token: str | None) -> dict[str, Any]:
    raw, expires = auth.login(request, token)
    return {"token": raw, "expires_at": _iso(expires), "secure": auth.cookie_secure(request)}


def logout(request: Any) -> dict[str, Any]:
    token = request.cookies.get(auth.COOKIE_NAME)
    revoked = auth.revoke_session(token) if token else False
    return {"revoked": revoked}


# ─────────────── overview ───────────────

def _lag_stats(c: Any) -> dict[str, Any]:
    """NFR-04: measured ingest-to-publish lag and the separate source-discovery delay.

    ``lag`` is (first publication of the article − discovery) over the articles that first went
    public inside the window: the pipeline's own delay. ``source_delay`` is (discovery − the
    source's stated publication time) for the same articles, which is the source's delay and is
    *not* the pipeline's fault — the spec asks for those two to be distinguished. No data → ``n: 0``
    and null percentiles, never a made-up number.
    """
    rows = c.execute(
        f"""
        WITH first_pub AS (
            SELECT a.id, a.discovered_at, a.published_at, min(ps.published_at) AS first_published_at
            FROM articles a
            JOIN publication_snapshots ps ON ps.article_id = a.id
            GROUP BY a.id
            HAVING min(ps.published_at) >= now() - make_interval(hours => {int(LAG_WINDOW_HOURS)})
        ), ingest_lag AS (
            SELECT count(*) AS n,
                   percentile_cont(0.5) WITHIN GROUP (
                       ORDER BY EXTRACT(EPOCH FROM (first_published_at - discovered_at)) / 60.0) AS p50,
                   percentile_cont(0.9) WITHIN GROUP (
                       ORDER BY EXTRACT(EPOCH FROM (first_published_at - discovered_at)) / 60.0) AS p90
            FROM first_pub
        ), source_delay AS (
            SELECT count(*) AS n,
                   percentile_cont(0.5) WITHIN GROUP (
                       ORDER BY EXTRACT(EPOCH FROM (discovered_at - published_at)) / 60.0) AS p50
            FROM first_pub WHERE published_at IS NOT NULL
        )
        SELECT ingest_lag.n AS lag_n, ingest_lag.p50 AS lag_p50, ingest_lag.p90 AS lag_p90,
               source_delay.n AS delay_n, source_delay.p50 AS delay_p50
        FROM ingest_lag, source_delay
        """
    ).fetchone()

    def _minutes(value: Any) -> float | None:
        return None if value is None else round(float(value), 1)

    return {
        "window_hours": LAG_WINDOW_HOURS,
        "p50_minutes": _minutes(rows["lag_p50"]),
        "p90_minutes": _minutes(rows["lag_p90"]),
        "n": int(rows["lag_n"] or 0),
        "source_delay": {
            "p50_minutes": _minutes(rows["delay_p50"]),
            "n": int(rows["delay_n"] or 0),
        },
    }


def _pipeline_health(c: Any) -> dict[str, Any]:
    """PIPE-08: what the last ``reconcile`` sweep found about reviews and spending.

    The sweep writes ``kv_state['reconcile']``; this reads it back for the admin Overview. An
    honest "never measured" beats a made-up zero: ``measured`` is False until a sweep has run,
    and a sweep from before these checks existed reports the individual pieces as null.
    """
    row = c.execute("SELECT value, updated_at FROM kv_state WHERE key = 'reconcile'").fetchone()
    if row is None:
        return {"measured": False, "checked_at": None, "stale_reviews": None, "spend": None}
    value = dict(row["value"] or {})
    return {
        "measured": True,
        "checked_at": _iso(row["updated_at"]),
        "stale_reviews": value.get("stale_reviews"),
        "spend": value.get("spend"),
    }


def _content_mix(c: Any) -> dict[str, Any]:
    """ED-06: describe what the site is showing right now — counts by section, by top form, and how
    much of the mix comes from the single biggest source.

    Deliberately descriptive: no targets, no quotas, nothing here moves an article. The set is the
    same one a reader can reach (a current, non-withdrawn snapshot on a non-suppressed article),
    because the mix that matters is the mix that is visible. ``top_form`` is the first form the
    classifier (or an editor override) put on the story.
    """
    rows = c.execute(
        """
        WITH visible AS (
            SELECT a.id,
                   a.source_id,
                   src.name AS source_name,
                   COALESCE(NULLIF(s.public_doc->>'section', ''), '(none)') AS section,
                   COALESCE(NULLIF(s.public_doc->'forms'->>0, ''), '(none)') AS top_form
              FROM publication_snapshots s
              JOIN articles a ON a.current_snapshot_id = s.id
              JOIN sources src ON src.id = a.source_id
             WHERE s.withdrawn_at IS NULL AND NOT a.suppressed
        ), counts AS (
            SELECT 'section' AS dim, section AS key, NULL::text AS name, count(*)::int AS n
              FROM visible GROUP BY section
            UNION ALL
            SELECT 'form', top_form, NULL::text, count(*)::int FROM visible GROUP BY top_form
            UNION ALL
            SELECT 'source', source_id, source_name, count(*)::int
              FROM visible GROUP BY source_id, source_name
        )
        SELECT dim, key, name, n FROM counts
        """
    ).fetchall()

    def _bucket(dim: str) -> list[dict[str, Any]]:
        return [{"key": r["key"], "name": r["name"], "count": int(r["n"])}
                for r in rows if r["dim"] == dim]

    sources = _bucket("source")
    total = sum(item["count"] for item in sources)

    def _with_share(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ordered = sorted(items, key=lambda it: (-it["count"], it["key"]))
        return [{**it, "share": round(it["count"] / total, 3) if total else 0.0}
                for it in ordered]

    sections = _with_share(_bucket("section"))
    forms = _with_share(_bucket("form"))
    sources = _with_share(sources)
    return {
        "total": total,
        "sections": sections,
        "forms": forms,
        "sources": sources,
        "top_source": sources[0] if sources else None,
    }


def overview() -> dict[str, Any]:
    """Queue + budget + source health + article counts + trends/corrections/dead jobs (ADM-02),
    plus the reconcile sweep's pipeline health (PIPE-08) and the published content mix (ED-06)."""
    from cain.jobs import queue

    queue_stats = queue.stats()

    with db.conn() as c:
        today = c.execute(
            """
            SELECT COALESCE(SUM(tokens), 0) AS used,
                   COALESCE(SUM(reserved_tokens), 0) AS reserved
            FROM budget_ledger
            WHERE day = (now() AT TIME ZONE 'utc')::date
            """
        ).fetchone()

        from cain.config import pipeline_config

        daily_limit = int((pipeline_config().get("budget") or {}).get("daily_tokens", 0))
        reserve = int((pipeline_config().get("budget") or {}).get("reserve_per_call_tokens", 0))
        used = int(today["used"] or 0) + int(today["reserved"] or 0)
        paused = daily_limit > 0 and used + reserve > daily_limit

        health = c.execute(
            """
            SELECT count(*) FILTER (WHERE enabled) AS enabled,
                   count(*) FILTER (WHERE NOT enabled) AS disabled,
                   count(*) FILTER (WHERE enabled AND consecutive_errors > 0) AS erroring,
                   count(*) FILTER (WHERE enabled AND backoff_until > now()) AS backing_off,
                   count(*) AS total
            FROM sources
            """
        ).fetchone()

        by_status = {r["status"]: int(r["n"]) for r in c.execute(
            "SELECT status, count(*) AS n FROM articles GROUP BY status")}

        last_trend = c.execute(
            "SELECT id, calculated_at, window_hours, status FROM trend_snapshots "
            "ORDER BY calculated_at DESC LIMIT 1"
        ).fetchone()

        open_corrections = int(c.execute(
            "SELECT count(*) AS n FROM corrections WHERE status = 'open'"
        ).fetchone()["n"])

        lag = _lag_stats(c)
        pipeline_health = _pipeline_health(c)
        content_mix = _content_mix(c)

        dead = c.execute(
            "SELECT id, kind, attempts, last_error, error_class, updated_at FROM jobs "
            "WHERE state = 'dead' ORDER BY updated_at DESC LIMIT 10"
        ).fetchall()

    return {
        "generated_at": _iso(_now()),
        "queue": queue_stats,
        "budget": {
            "day": (_now().date().isoformat()),
            "tokens_used": used,
            "daily_limit": daily_limit,
            "paused": paused,
            "reason": ("daily token budget reached" if paused else "ok"),
        },
        "sources": {
            "total": int(health["total"]), "enabled": int(health["enabled"]),
            "disabled": int(health["disabled"]), "erroring": int(health["erroring"]),
            "backing_off": int(health["backing_off"]),
        },
        "articles_by_status": by_status,
        "lag": lag,
        "pipeline_health": pipeline_health,
        "content_mix": content_mix,
        "last_trend_snapshot": None if last_trend is None else {
            "id": last_trend["id"], "calculated_at": _iso(last_trend["calculated_at"]),
            "window_hours": last_trend["window_hours"], "status": last_trend["status"],
        },
        "open_corrections": open_corrections,
        "recent_dead_jobs": [
            {"id": int(r["id"]), "kind": r["kind"], "attempts": r["attempts"],
             "last_error": r["last_error"], "error_class": r["error_class"],
             "updated_at": _iso(r["updated_at"])} for r in dead
        ],
    }


# ─────────────── sources ───────────────

def _serialize_source(row: dict[str, Any], polls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = {k: v for k, v in row.items()}
    for key in ("created_at", "updated_at", "last_attempt_at", "last_success_at", "next_due_at",
                "backoff_until", "robots_checked_at", "last_reviewed_at"):
        if key in out:
            out[key] = _iso(out[key])
    if polls is not None:
        out["recent_polls"] = [
            {"id": p["id"], "started_at": _iso(p["started_at"]), "finished_at": _iso(p["finished_at"]),
             "outcome": p["outcome"], "http_status": p["http_status"],
             "discovered": p["discovered"], "new_items": p["new_items"]} for p in polls
        ]
    return out


def list_sources(*, include_polls: bool = True) -> dict[str, Any]:
    from cain.sources import registry

    rows = registry.list_sources()
    with db.conn() as c:
        result = []
        for row in rows:
            polls: list[dict[str, Any]] = []
            if include_polls:
                polls = c.execute(
                    "SELECT id, started_at, finished_at, outcome, http_status, discovered, new_items "
                    "FROM source_polls WHERE source_id = %s ORDER BY started_at DESC LIMIT 5",
                    (row["id"],),
                ).fetchall()
            result.append(_serialize_source(row, [dict(p) for p in polls]))
    return {"sources": result, "count": len(result)}


def _validate_source_fields(data: dict[str, Any], *, new: bool) -> None:
    sid = data.get("id")
    if new:
        if not sid or not _SLUG_RE.match(str(sid)):
            raise AdminError("source id must be a lowercase slug (a-z0-9._-)")
        if not data.get("name"):
            raise AdminError("source name is required")
        if not data.get("homepage"):
            raise AdminError("source homepage is required")
    if "homepage" in data and data["homepage"] is not None:
        if len(str(data["homepage"])) > _URL_MAX:
            raise AdminError(f"source homepage must be at most {_URL_MAX} characters")
        if not _public_https_url(str(data["homepage"])):
            raise AdminError("source homepage must be a public https:// URL "
                             "(no credentials, no explicit port, no internal address)")
    if "name" in data and data["name"] is not None and len(str(data["name"])) > _TEXT_MAX:
        raise AdminError(f"source name must be at most {_TEXT_MAX} characters")
    if "adapter" in data and data["adapter"] not in _ADAPTERS:
        raise AdminError(f"adapter must be one of {list(_ADAPTERS)}")
    if "adapter_config" in data:
        _validate_adapter_config(data["adapter_config"])
    if "rights_mode" in data and data["rights_mode"] not in RIGHTS_MODES:
        raise AdminError(f"rights_mode must be one of {list(RIGHTS_MODES)}")
    if "enabled" in data and not isinstance(data["enabled"], bool):
        raise AdminError("enabled must be a boolean")


def _validate_adapter_config(cfg: Any) -> None:
    """Keep ``adapter_config`` a small, flat, machine-shaped map (SRC-06, SEC 2026-12-03).

    The blob is stored as jsonb, copied into audit rows and read by the adapters (URLs, CSS
    selectors, an int/bool knob). Anything deeper/larger than that is either a mistake or a way to
    park an oversized payload in the database, so it is refused rather than truncated.
    """
    if cfg is None:
        return
    if not isinstance(cfg, dict):
        raise AdminError("adapter_config must be a JSON object")
    if len(cfg) > _CONFIG_MAX_KEYS:
        raise AdminError(f"adapter_config accepts at most {_CONFIG_MAX_KEYS} keys")
    for key, value in cfg.items():
        if not isinstance(key, str) or not _CONFIG_KEY_RE.match(key):
            raise AdminError(f"adapter_config key {key!r} must be a lowercase identifier")
        _validate_config_value(f"adapter_config.{key}", value)
    if len(json.dumps(cfg, ensure_ascii=False, default=str).encode()) > _CONFIG_MAX_BYTES:
        raise AdminError(f"adapter_config must serialize to at most {_CONFIG_MAX_BYTES} bytes")


def _validate_config_value(path: str, value: Any, depth: int = 1) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int):
        if not 0 <= int(value) <= _CONFIG_INT_MAX:
            raise AdminError(f"{path} must be an integer between 0 and {_CONFIG_INT_MAX}")
        return
    if isinstance(value, str):
        if len(value) > _CONFIG_STR_MAX:
            raise AdminError(f"{path} must be at most {_CONFIG_STR_MAX} characters")
        if path.endswith("_url"):
            if not value.strip():
                raise AdminError(f"{path} must be a non-empty https:// URL (omit the key to use "
                                 "the homepage)")
            if not _public_https_url(value):
                raise AdminError(f"{path} must be a public https:// URL "
                                 "(no credentials, no explicit port, no internal address)")
            if not _canonical_ok(value):
                raise AdminError(f"{path} is not canonicalizable")
        return
    if isinstance(value, list):
        if len(value) > _CONFIG_LIST_MAX:
            raise AdminError(f"{path} accepts at most {_CONFIG_LIST_MAX} items")
        for item in value:
            if not isinstance(item, str):
                raise AdminError(f"{path} items must be strings")
            _validate_config_value(f"{path}[]", item, depth + 1)
        return
    if isinstance(value, dict):
        if depth >= _CONFIG_MAX_DEPTH or len(value) > _CONFIG_MAX_KEYS:
            raise AdminError(f"{path} must be a flat map of at most {_CONFIG_MAX_KEYS} entries")
        for sub_key, sub_value in value.items():
            if not isinstance(sub_key, str) or not _CONFIG_KEY_RE.match(sub_key):
                raise AdminError(f"{path}.{sub_key} must use lowercase identifier keys")
            _validate_config_value(f"{path}.{sub_key}", sub_value, depth + 1)
        return
    raise AdminError(f"{path} must be a string, integer, boolean, list of strings or flat map")


#: D-038 + AC-21: onboarding must not pre-approve anything; the rights action is the one that raises
#: the ceiling, and enabling is a separate audited step after the terms were checked.
_CREATE_FORCED = {"rights_mode": "link_only", "enabled": False}


def _force_link_only_on_create(data: dict[str, Any]) -> None:
    """Clamp the D-038 invariants at create time; the effective row is what the caller sees back."""
    clamped = sorted(key for key, value in _CREATE_FORCED.items() if data.get(key) != value)
    if clamped:
        logger.info("new source clamped to link_only/disabled (D-038)",
                    extra={"source_id": data.get("id"), "clamped": clamped})
    data.update(_CREATE_FORCED)


# column types psycopg needs coerced (arrays/jsonb) for INSERT/UPDATE of sources
_ARRAY_COLS = {"languages", "topics"}
_JSONB_COLS = {"adapter_config"}


def create_source(data: dict[str, Any], *, actor: str, reason: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    _validate_source_fields(data, new=True)
    _force_link_only_on_create(data)
    sid = str(data["id"])
    with db.conn() as c:
        if c.execute("SELECT 1 FROM sources WHERE id = %s", (sid,)).fetchone():
            raise AdminError(f"source {sid} already exists", status=409)
        cols = _source_columns(c)
        payload = _coerce_source(data, cols)
        payload.setdefault("rights_basis", "unknown")
        keys = list(payload)
        c.execute(
            f"INSERT INTO sources ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))})",
            [payload[k] for k in keys],
        )
        _audit(c, actor=actor, action="create_source", target_type="source", target_id=sid,
               reason=reason, after={"id": sid, "adapter": payload.get("adapter"),
                                      "homepage": payload.get("homepage")})
    row = _fetch_source(sid)
    logger.info("source created", extra={"source_id": sid, "actor": actor})
    return {"created": True, "source": _serialize_source(row)}


def update_source(source_id: str, data: dict[str, Any], *, actor: str, reason: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    if not data:
        raise AdminError("no fields to update", status=400)
    data.pop("id", None)
    _validate_source_fields(data, new=False)
    with db.conn() as c:
        before = c.execute("SELECT * FROM sources WHERE id = %s FOR UPDATE", (source_id,)).fetchone()
        if before is None:
            raise AdminError(f"source {source_id} not found", status=404)
        cols = _source_columns(c)
        payload = _coerce_source(data, cols)
        if not payload:
            raise AdminError("no updatable fields", status=400)
        set_sql = ", ".join(f"{k} = %s" for k in payload)
        c.execute(f"UPDATE sources SET {set_sql}, updated_at = now() WHERE id = %s",
                  [*payload.values(), source_id])
        _audit(c, actor=actor, action="update_source", target_type="source", target_id=source_id,
               reason=reason, before={k: _iso(v) if isinstance(v, datetime) else v
                                      for k, v in dict(before).items() if k in payload},
               after=payload)
    row = _fetch_source(source_id)
    return {"updated": True, "source": _serialize_source(row)}


def _set_enabled(source_id: str, enabled: bool, *, actor: str, reason: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    from cain.sources import registry

    ok = registry.set_enabled(source_id, enabled, actor, reason)
    if not ok:
        raise AdminError(f"source {source_id} not found", status=404)
    return {"source_id": source_id, "enabled": bool(enabled), "actor": actor}


def enable_source(source_id: str, *, actor: str, reason: str) -> dict[str, Any]:
    return _set_enabled(source_id, True, actor=actor, reason=reason)


def disable_source(source_id: str, *, actor: str, reason: str) -> dict[str, Any]:
    return _set_enabled(source_id, False, actor=actor, reason=reason)


def poll_source_now(source_id: str, *, actor: str) -> dict[str, Any]:
    """Enqueue a high-priority ``poll_source`` with a unique manual key (SRC-03)."""
    from cain.jobs import queue

    with db.conn() as c:
        if c.execute("SELECT 1 FROM sources WHERE id = %s", (source_id,)).fetchone() is None:
            raise AdminError(f"source {source_id} not found", status=404)
    ts = int(_now().timestamp())
    key = f"poll_source:{source_id}:manual:{ts}"
    job_id = queue.enqueue("poll_source", {"source_id": source_id}, key=key, priority=90)
    logger.info("manual poll enqueued", extra={"source_id": source_id, "job_id": job_id,
                                               "actor": actor})
    return {"source_id": source_id, "job_id": job_id, "key": key, "enqueued": job_id is not None}


#: Columns an operator may write through create/update. Everything else in ``sources`` is either
#: machine state (health, etag, parser/connector versions, timestamps) or written by a dedicated
#: audited action — so it is filtered out here even if a caller (a future CLI flag, a changed body
#: model) puts it in the payload. Column names are additionally checked against the live schema in
#: :func:`_coerce_source`, so the SQL identifiers in the INSERT/SET builders stay allowlist-derived.
_SOURCE_WRITABLE = frozenset({
    "id", "name", "name_zh", "homepage", "languages", "region", "source_type", "affiliation",
    "affiliation_evidence", "topics", "section_hint", "adapter", "adapter_config", "enabled",
    "poll_interval_s", "priority", "rights_mode", "rights_basis", "allow_model_processing",
    "max_excerpt_chars", "attribution", "license_url", "terms_notes", "editor_notes",
})


def _source_columns(c: Any) -> dict[str, str]:
    rows = c.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_name = 'sources' AND table_schema = 'public'"
    ).fetchall()
    return {r["column_name"]: r["data_type"] for r in rows}


def _coerce_source(data: dict[str, Any], cols: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key not in cols or key not in _SOURCE_WRITABLE or key == "id" and value is None:
            continue
        if key in _ARRAY_COLS:
            out[key] = list(value or [])
        elif key in _JSONB_COLS:
            out[key] = db.Jsonb(value or {})
        elif cols[key] == "boolean":
            out[key] = bool(value)
        else:
            out[key] = value
    return out


def _fetch_source(source_id: str) -> dict[str, Any]:
    from cain.sources import registry

    row = registry.get_source(source_id)
    if row is None:
        raise AdminError(f"source {source_id} not found", status=404)
    return row


def check_source(source_id: str, *, allow_private: bool = False) -> dict[str, Any]:
    """Run one source adapter once, WITHOUT writing articles — a connector dry-run for agents (SRC-05).

    Returns the item count, the newest item date and a few sample titles so an operator can tell
    whether a candidate feed works before enabling it. Records nothing.
    """
    from cain.sources import registry
    from cain.sources.adapters import ADAPTERS

    source = registry.get_source(source_id)
    if source is None:
        raise AdminError(f"source {source_id} not found", status=404)
    adapter = ADAPTERS.get(source.get("adapter") or "")
    if adapter is None:
        raise AdminError(f"no adapter named {source.get('adapter')!r}")
    previous_allow_private: bool | None = None
    if allow_private:
        from cain.config import settings

        # Process-wide cached setting: put it back in `finally` so a dry-run can never leave the
        # worker fetching private addresses (SEC-02).
        previous_allow_private = settings().fetch_allow_private
        settings().fetch_allow_private = True
    started = _now()
    try:
        result = adapter.discover(source)
    except Exception as exc:  # noqa: BLE001 - surface any connector failure to the operator
        return {"source_id": source_id, "ok": False, "error": f"{type(exc).__name__}: {exc}",
                "item_count": 0, "newest": None, "titles": []}
    finally:
        if previous_allow_private is not None:
            from cain.config import settings

            settings().fetch_allow_private = previous_allow_private
    items = list(result.items)
    dated = [it.published_at for it in items if it.published_at is not None]
    newest = _iso(max(dated)) if dated else None
    return {
        "source_id": source_id,
        "adapter": source.get("adapter"),
        "adapter_version": getattr(adapter, "version", None),
        "ok": True,
        "not_modified": bool(result.not_modified),
        "status": result.status,
        "item_count": len(items),
        "newest": newest,
        "titles": [it.title for it in items[:5]],
        "elapsed_s": round((_now() - started).total_seconds(), 3),
    }


# ─────────────── manual URL submission (SRC-05) ───────────────

def submit_url(url: str, *, source_id: str | None, reason: str, actor: str) -> dict[str, Any]:
    """Validate a submitted URL (canonicalize + reject private/unsupported), create an article and
    enqueue ``extract``. No page is fetched here — only the address is checked."""
    reason = _require_reason(reason)
    from cain.extract.fingerprint import sha256_text
    from cain.extract.urls import canonicalize, host_of
    from cain.fetch.safe import FetchError
    from cain.jobs import queue

    if not url or not url.strip():
        raise AdminError("url is required", status=400)
    try:
        canon = canonicalize(url.strip())
    except Exception as exc:
        raise AdminError(f"unparseable url: {exc}") from exc
    if not _is_https(canon):
        raise AdminError("only https:// URLs may be submitted")

    sid = source_id or "manual"
    with db.conn() as c:
        if source_id:
            if c.execute("SELECT 1 FROM sources WHERE id = %s", (source_id,)).fetchone() is None:
                raise AdminError(f"source {source_id} not found", status=404)
        else:
            _ensure_manual_source(c)
        if c.execute("SELECT 1 FROM articles WHERE canonical_url = %s", (canon,)).fetchone():
            raise AdminError("this URL has already been submitted", status=409)

        article_id = new_id("art")
        now = _now()
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  discovered_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'discovered')
            """,
            (article_id, sid, canon, sha256_text(canon), canon, now),
        )
        # Validate the host without downloading the body: a permanent FetchError means the address
        # is private/malformed/unsupported and the article must not be kept.
        try:
            from cain.fetch import safe

            safe.fetch(canon, max_bytes=1, timeout_s=1)
            fetch_ok = True
            fetch_error = None
        except FetchError as exc:
            fetch_ok = exc.error_class != "permanent"
            fetch_error = str(exc)
            if not fetch_ok:
                c.execute("DELETE FROM articles WHERE id = %s", (article_id,))
                raise AdminError(f"unsupported url: {fetch_error}") from exc

        _audit(c, actor=actor, action="submit_url", target_type="article", target_id=article_id,
               reason=reason, after={"url": canon, "source_id": sid})

    job_id = queue.enqueue("extract", {"article_id": article_id},
                           key=f"extract:{article_id}:manual:{int(now.timestamp())}",
                           resource=f"host:{host_of(canon)}", priority=80)
    return {"article_id": article_id, "url": canon, "source_id": sid,
            "extract_job_id": job_id, "fetch_probe_ok": fetch_ok}


def _ensure_manual_source(c: Any) -> None:
    if c.execute("SELECT 1 FROM sources WHERE id = 'manual'").fetchone():
        return
    c.execute(
        """
        INSERT INTO sources (id, name, homepage, source_type, adapter, adapter_config,
                             enabled, rights_mode, rights_basis, allow_model_processing)
        VALUES ('manual', 'Manual submission', 'https://example.invalid/manual', 'other',
                'html_list', '{}'::jsonb, false, 'link_only', 'unknown', true)
        """
    )


# ─────────────── articles ───────────────

def _encode_cursor(offset: int) -> str:
    import base64

    return base64.urlsafe_b64encode(f"o{offset}".encode()).decode()


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    import base64

    if len(cursor) > _CURSOR_MAX_CHARS:  # a cursor is short; anything bigger is an attack or a bug
        raise AdminError("invalid cursor", status=400)
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        if not raw.startswith("o") or not raw[1:].isdigit():
            raise ValueError
        offset = int(raw[1:])
    except Exception as exc:
        # The value is never echoed: it is attacker-controlled text heading into a response body
        # and the logs.
        raise AdminError("invalid cursor", status=400) from exc
    if offset > _CURSOR_MAX_OFFSET:
        raise AdminError(f"cursor beyond {_CURSOR_MAX_OFFSET} results; narrow the filter",
                         status=400)
    return offset


def list_articles(*, status: str | None = None, source: str | None = None,
                  cursor: str | None = None, limit: int = 25) -> dict[str, Any]:
    limit = max(1, min(limit, 100))
    offset = _decode_cursor(cursor)
    where, params = [], []
    if status:
        where.append("a.status = %s")
        params.append(status)
    if source:
        where.append("a.source_id = %s")
        params.append(source)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    params = params + [limit + 1, offset]
    with db.conn() as c:
        rows = c.execute(
            f"""
            SELECT a.id, a.source_id, a.original_title, a.canonical_url, a.status,
                   a.status_reason, a.published_at, a.discovered_at, a.suppressed, a.pinned_until,
                   a.current_snapshot_id, s.name AS source_name
            FROM articles a JOIN sources s ON s.id = a.source_id
            {clause}
            ORDER BY a.discovered_at DESC
            LIMIT %s OFFSET %s
            """,
            params,
        ).fetchall()
    items = [dict(r) for r in rows]
    next_cursor = None
    if len(items) > limit:
        items = items[:limit]
        next_cursor = _encode_cursor(offset + limit)
    for it in items:
        it["published_at"] = _iso(it["published_at"])
        it["discovered_at"] = _iso(it["discovered_at"])
        it["pinned_until"] = _iso(it["pinned_until"])
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}


def get_article_detail(article_id: str) -> dict[str, Any]:
    """Full admin view: article, revisions+segments, classifications, scores, summaries+reviews,
    translations+reviews, runs, snapshots, corrections, actions. Admins see text the public can't."""
    with db.conn() as c:
        article = c.execute(
            """
            SELECT a.*, s.name AS source_name FROM articles a JOIN sources s ON s.id = a.source_id
            WHERE a.id = %s
            """,
            (article_id,),
        ).fetchone()
        if article is None:
            raise AdminError(f"article {article_id} not found", status=404)

        revisions = c.execute(
            "SELECT * FROM article_revisions WHERE article_id = %s ORDER BY ordinal", (article_id,)
        ).fetchall()
        rev_ids = [r["id"] for r in revisions]

        segments: dict[str, list[dict[str, Any]]] = {}
        if rev_ids:
            seg_rows = c.execute(
                "SELECT id, revision_id, ordinal, kind, text FROM source_segments "
                "WHERE revision_id = ANY(%s) ORDER BY revision_id, ordinal", (rev_ids,)
            ).fetchall()
            for s in seg_rows:
                segments.setdefault(s["revision_id"], []).append(
                    {"id": s["id"], "ordinal": s["ordinal"], "kind": s["kind"], "text": s["text"]})

        classifications = c.execute(
            "SELECT * FROM classifications WHERE revision_id = ANY(%s) ORDER BY created_at", (rev_ids,)
        ).fetchall() if rev_ids else []
        scores = c.execute(
            "SELECT * FROM article_scores WHERE revision_id = ANY(%s) ORDER BY created_at", (rev_ids,)
        ).fetchall() if rev_ids else []

        summaries = c.execute(
            "SELECT * FROM summary_versions WHERE revision_id = ANY(%s) ORDER BY version", (rev_ids,)
        ).fetchall() if rev_ids else []
        translations = c.execute(
            "SELECT * FROM translation_versions WHERE revision_id = ANY(%s) ORDER BY version", (rev_ids,)
        ).fetchall() if rev_ids else []

        review_targets = (
            [("summary", s["id"]) for s in summaries] + [("translation", t["id"]) for t in translations]
        )
        reviews: dict[str, list[dict[str, Any]]] = {}
        for tt, tid in review_targets:
            rs = c.execute(
                "SELECT id, target_type, target_id, reviewer_kind, reviewer, independent, scope, "
                "result, findings, created_at, run_id FROM review_versions "
                "WHERE target_type = %s AND target_id = %s ORDER BY created_at",
                (tt, tid),
            ).fetchall()
            reviews[tid] = [_review_json(r) for r in rs]

        runs = c.execute(
            "SELECT id, stage, provider, requested_model, resolved_model, started_at, completed_at, "
            "outcome, error_class, prompt_tokens, completion_tokens, cost_estimate_usd, prompt_id "
            "FROM processing_runs WHERE article_id = %s ORDER BY started_at", (article_id,)
        ).fetchall()

        snapshots = c.execute(
            "SELECT id, mode, mode_reason, published_at, withdrawn_at, revision_id, summary_id, "
            "translation_id FROM publication_snapshots WHERE article_id = %s ORDER BY published_at DESC",
            (article_id,),
        ).fetchall()

        corrections = c.execute(
            "SELECT id, category, message, status, resolution, public_note, created_at, resolved_at "
            "FROM corrections WHERE target_type = 'article' AND target_id = %s ORDER BY created_at DESC",
            (article_id,),
        ).fetchall()

        actions = c.execute(
            "SELECT id, actor, action, reason, created_at FROM editorial_actions "
            "WHERE target_type = 'article' AND target_id = %s ORDER BY created_at DESC", (article_id,)
        ).fetchall()

    return {
        "article": _article_json(article),
        "revisions": [{**_revision_json(r), "segments": segments.get(r["id"], [])} for r in revisions],
        "classifications": [_row_json(r) for r in classifications],
        "scores": [_row_json(r) for r in scores],
        "summaries": [{**_summary_json(s), "reviews": reviews.get(s["id"], [])} for s in summaries],
        "translations": [{**_translation_json(t), "reviews": reviews.get(t["id"], [])} for t in translations],
        "runs": [_run_json(r) for r in runs],
        "snapshots": [_snapshot_json(s) for s in snapshots],
        "corrections": [_row_json(cor) for cor in corrections],
        "actions": [_action_json(a) for a in actions],
    }


def _article_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in ("published_at", "modified_at", "discovered_at", "pinned_until", "created_at",
                "updated_at"):
        if key in out:
            out[key] = _iso(out[key])
    return out


def _revision_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["created_at"] = _iso(out.get("created_at"))
    return out


def _summary_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["created_at"] = _iso(out.get("created_at"))
    return out


def _translation_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["created_at"] = _iso(out.get("created_at"))
    return out


def _review_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["created_at"] = _iso(out.get("created_at"))
    return out


def _run_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["started_at"] = _iso(out.get("started_at"))
    out["completed_at"] = _iso(out.get("completed_at"))
    if out.get("cost_estimate_usd") is not None:
        out["cost_estimate_usd"] = float(out["cost_estimate_usd"])
    return out


def _snapshot_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["published_at"] = _iso(out.get("published_at"))
    out["withdrawn_at"] = _iso(out.get("withdrawn_at"))
    return out


def _action_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["created_at"] = _iso(out.get("created_at"))
    return out


def _row_json(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key, val in list(out.items()):
        if isinstance(val, datetime):
            out[key] = _iso(val)
        elif key.endswith("_usd") and val is not None:
            out[key] = float(val)
    return out


def _current_revision_id(c: Any, article_id: str) -> str | None:
    row = c.execute("SELECT current_revision_id FROM articles WHERE id = %s", (article_id,)).fetchone()
    if row and row["current_revision_id"]:
        return row["current_revision_id"]
    latest = c.execute(
        "SELECT id FROM article_revisions WHERE article_id = %s ORDER BY ordinal DESC LIMIT 1",
        (article_id,),
    ).fetchone()
    return latest["id"] if latest else None


# ─────────────── review actions ───────────────

def _has_unaddressed_critical(c: Any, target_type: str, target_id: str) -> bool:
    """True if the latest review on this artifact reported a critical/major finding that no later
    human review has cleared (the human approve itself is not yet inserted when this is called)."""
    row = c.execute(
        "SELECT result, findings FROM review_versions WHERE target_type = %s AND target_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (target_type, target_id),
    ).fetchone()
    if row is None:
        return False
    findings = row["findings"] or []
    return any(f.get("severity") in ("critical", "major") for f in findings)


def approve_review(article_id: str, *, target_type: str, target_id: str, reason: str,
                   actor: str) -> dict[str, Any]:
    """Human approval of a summary/translation (ADM-03, AC-24). Rights still gate what is shown.

    Records a human ``review_versions`` row (independent, full scope, passed). The target's status
    is only set to ``passed`` when no critical/major finding is left unaddressed; in every case the
    article goes back through ``publish()``, which recomputes the gate against rights.
    """
    reason = _require_reason(reason)
    if target_type not in ("summary", "translation"):
        raise AdminError("target_type must be summary or translation")

    from cain.publish.snapshot import publish

    with db.conn() as c:
        if c.execute("SELECT 1 FROM articles WHERE id = %s", (article_id,)).fetchone() is None:
            raise AdminError(f"article {article_id} not found", status=404)
        table = "summary_versions" if target_type == "summary" else "translation_versions"
        target = c.execute(f"SELECT id, revision_id FROM {table} WHERE id = %s", (target_id,)).fetchone()
        if target is None:
            raise AdminError(f"{target_type} {target_id} not found", status=404)
        had_critical = _has_unaddressed_critical(c, target_type, target_id)

        review_id = new_id("rvw")
        c.execute(
            """
            INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer,
                                         independent, scope, covered_segment_ids, result, findings)
            VALUES (%s, %s, %s, NULL, 'human', %s, true, 'full', %s, 'passed', '[]'::jsonb)
            """,
            (review_id, target_type, target_id, actor, _all_segment_ids(c, target["revision_id"])),
        )
        new_status = "issues" if had_critical else "passed"
        c.execute(f"UPDATE {table} SET status = %s WHERE id = %s", (new_status, target_id))
        _audit(c, actor=actor, action="approve", target_type="article", target_id=article_id,
               reason=reason, after={"target_type": target_type, "target_id": target_id,
                                     "review_id": review_id, "target_status": new_status})

    result = publish(article_id, actor=actor)
    logger.info("review approved", extra={"article_id": article_id, "target_id": target_id,
                                           "actor": actor, "had_critical": had_critical})
    return {"article_id": article_id, "target_type": target_type, "target_id": target_id,
            "target_status": new_status, "held_critical": had_critical, "publish": result}


def _all_segment_ids(c: Any, revision_id: str) -> list[str]:
    return [r["id"] for r in c.execute(
        "SELECT id FROM source_segments WHERE revision_id = %s", (revision_id,)).fetchall()]


def hold_review(article_id: str, *, target_type: str | None, target_id: str | None,
                reason: str, actor: str) -> dict[str, Any]:
    """Move an article to review_required and hold it (ADM-03): the gate then keeps it unpublished."""
    reason = _require_reason(reason)
    with db.conn() as c:
        art = c.execute("SELECT id, status FROM articles WHERE id = %s FOR UPDATE",
                        (article_id,)).fetchone()
        if art is None:
            raise AdminError(f"article {article_id} not found", status=404)
        c.execute("UPDATE articles SET status = 'review_required', status_reason = %s, "
                  "updated_at = now() WHERE id = %s", (reason, article_id))
        _audit(c, actor=actor, action="hold", target_type="article", target_id=article_id,
               reason=reason, before={"status": art["status"]}, after={"status": "review_required"})
    return {"article_id": article_id, "status": "review_required", "actor": actor}


def reject_review(article_id: str, *, target_type: str | None, target_id: str | None,
                  reason: str, actor: str) -> dict[str, Any]:
    """Reject: record a human review with an ``issues`` verdict when a target is given, and drop the
    article back to ``review_required`` so it stops being publishable."""
    reason = _require_reason(reason)
    with db.conn() as c:
        art = c.execute("SELECT id, status FROM articles WHERE id = %s FOR UPDATE",
                        (article_id,)).fetchone()
        if art is None:
            raise AdminError(f"article {article_id} not found", status=404)
        if target_type and target_id:
            table = "summary_versions" if target_type == "summary" else "translation_versions"
            rev_id = c.execute(f"SELECT revision_id FROM {table} WHERE id = %s",
                               (target_id,)).fetchone()
            if rev_id is None:
                raise AdminError(f"{target_type} {target_id} not found", status=404)
            c.execute(
                """
                INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind,
                    reviewer, independent, scope, covered_segment_ids, result, findings)
                VALUES (%s, %s, %s, NULL, 'human', %s, true, 'full', %s, 'issues',
                        %s::jsonb)
                """,
                (new_id("rvw"), target_type, target_id, actor,
                 _all_segment_ids(c, rev_id["revision_id"]),
                 db.Jsonb([{"severity": "critical", "segment_ids": [],
                            "explanation": reason, "suggestion": None}])),
            )
            c.execute(f"UPDATE {table} SET status = 'issues' WHERE id = %s", (target_id,))
        c.execute("UPDATE articles SET status = 'review_required', status_reason = %s, "
                  "updated_at = now() WHERE id = %s", (reason, article_id))
        _audit(c, actor=actor, action="reject", target_type="article", target_id=article_id,
               reason=reason, before={"status": art["status"]}, after={"status": "review_required"})
    return {"article_id": article_id, "status": "review_required", "actor": actor}


def reprocess_article(article_id: str, *, stage: str, reason: str, actor: str) -> dict[str, Any]:
    """Re-enqueue a pipeline stage for one article with a ``:manual:<ts>`` key suffix (ADM-05)."""
    reason = _require_reason(reason)
    from cain.jobs import queue

    if stage not in _STAGE_PAYLOAD:
        raise AdminError(f"unknown stage {stage!r}; expected one of {sorted(_STAGE_PAYLOAD)}")
    id_field, resolver = _STAGE_PAYLOAD[stage]

    with db.conn() as c:
        if c.execute("SELECT 1 FROM articles WHERE id = %s", (article_id,)).fetchone() is None:
            raise AdminError(f"article {article_id} not found", status=404)
        if resolver == "article":
            value = article_id
        elif resolver == "current_revision":
            value = _current_revision_id(c, article_id)
        elif resolver == "latest_summary":
            rev = _current_revision_id(c, article_id)
            row = c.execute("SELECT id FROM summary_versions WHERE revision_id = %s "
                            "ORDER BY version DESC LIMIT 1", (rev,)).fetchone() if rev else None
            value = row["id"] if row else None
        else:  # latest_translation
            rev = _current_revision_id(c, article_id)
            row = c.execute("SELECT id FROM translation_versions WHERE revision_id = %s "
                            "ORDER BY version DESC LIMIT 1", (rev,)).fetchone() if rev else None
            value = row["id"] if row else None
        if not value:
            raise AdminError(f"no {id_field} available to reprocess at stage {stage}", status=409)
        payload = {id_field: value}
        if id_field == "revision_id":
            payload["article_id"] = article_id

    ts = int(_now().timestamp())
    key = f"{stage}:{value}:manual:{ts}"
    job_id = queue.enqueue(stage, payload, key=key, priority=80)
    with db.conn() as c:
        _audit(c, actor=actor, action="reprocess", target_type="article", target_id=article_id,
               reason=reason, after={"stage": stage, "job_id": job_id, "key": key})
    logger.info("stage re-enqueued", extra={"article_id": article_id, "stage": stage,
                                             "job_id": job_id, "actor": actor})
    return {"article_id": article_id, "stage": stage, "job_id": job_id, "key": key,
            "enqueued": job_id is not None}


# backwards-compatible alias used by endpoints
reprocess = reprocess_article


def withdraw_article(article_id: str, *, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    from cain.publish import withdraw

    try:
        result = withdraw.withdraw(article_id, actor=actor, reason=reason)
    except ValueError as exc:  # article not found
        raise AdminError(str(exc), status=404) from exc
    return {"article_id": article_id, "withdrawn": True, "result": result}


def publish_article(article_id: str, *, actor: str) -> dict[str, Any]:
    """Operator-forced publish attempt: runs the gate exactly as the pipeline does."""
    from cain.publish.snapshot import publish

    return publish(article_id, actor=actor)


def pin_article(article_id: str, *, until: datetime | None, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    with db.conn() as c:
        before = c.execute("SELECT pinned_until FROM articles WHERE id = %s FOR UPDATE",
                           (article_id,)).fetchone()
        if before is None:
            raise AdminError(f"article {article_id} not found", status=404)
        c.execute("UPDATE articles SET pinned_until = %s, updated_at = now() WHERE id = %s",
                  (until, article_id))
        _audit(c, actor=actor, action="pin", target_type="article", target_id=article_id,
               reason=reason, before={"pinned_until": _iso(before["pinned_until"])},
               after={"pinned_until": _iso(until)})
    return {"article_id": article_id, "pinned_until": _iso(until), "actor": actor}


def unpin_article(article_id: str, *, reason: str, actor: str) -> dict[str, Any]:
    return pin_article(article_id, until=None, reason=reason, actor=actor)


def suppress_article(article_id: str, *, suppressed: bool, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    with db.conn() as c:
        before = c.execute("SELECT suppressed FROM articles WHERE id = %s FOR UPDATE",
                           (article_id,)).fetchone()
        if before is None:
            raise AdminError(f"article {article_id} not found", status=404)
        c.execute("UPDATE articles SET suppressed = %s, updated_at = now() WHERE id = %s",
                  (bool(suppressed), article_id))
        _audit(c, actor=actor, action="suppress", target_type="article", target_id=article_id,
               reason=reason, before={"suppressed": before["suppressed"]},
               after={"suppressed": bool(suppressed)})
    return {"article_id": article_id, "suppressed": bool(suppressed), "actor": actor}


def reclassify_article(article_id: str, *, section: str | None, forms: list[str] | None,
                       reason: str, actor: str) -> dict[str, Any]:
    """Editor classification override (RNK-03, ADM-04): sets ``classifications.override`` and re-publishes."""
    reason = _require_reason(reason)
    if section is not None and section not in _SECTIONS:
        raise AdminError(f"section must be one of {list(_SECTIONS)}")
    override: dict[str, Any] = {"reason": reason, "actor": actor, "at": _iso(_now())}
    if section is not None:
        override["section"] = section
    if forms is not None:
        override["forms"] = list(forms)
    if len(override) == 3:  # only reason/actor/at
        raise AdminError("nothing to reclassify: provide section and/or forms")

    from cain.publish.snapshot import publish

    with db.conn() as c:
        rev_id = _current_revision_id(c, article_id)
        cls = c.execute("SELECT id, override FROM classifications WHERE revision_id = %s "
                        "ORDER BY created_at DESC LIMIT 1", (rev_id,)).fetchone() if rev_id else None
        if cls is None:
            raise AdminError("article has no classification to override", status=409)
        merged = dict(cls["override"] or {})
        merged.update(override)
        c.execute("UPDATE classifications SET override = %s WHERE id = %s",
                  (db.Jsonb(merged), cls["id"]))
        _audit(c, actor=actor, action="reclassify", target_type="article", target_id=article_id,
               reason=reason, after={"override": merged})

    result = publish(article_id, actor=actor)
    return {"article_id": article_id, "override": merged, "publish": result}


# ─────────────── annotation review (ANN-07) ───────────────

_ANNOTATION_SQL = """
    SELECT ao.id, ao.revision_id, r.ordinal AS revision_ordinal, ao.artifact_type, ao.artifact_id,
           ao.segment_id, ao.start_cp, ao.end_cp, ao.surface, ao.kind, ao.contextual_note,
           ao.uncertain, ao.learning_only, ao.valid, ao.glossary_entry_id, ao.sense_id,
           ao.entity_id, ao.created_at
      FROM annotation_occurrences ao
      JOIN article_revisions r ON r.id = ao.revision_id
     WHERE r.article_id = %s
     ORDER BY r.ordinal, ao.artifact_type, ao.segment_id, ao.start_cp, ao.id
"""


def list_article_annotations(article_id: str) -> dict[str, Any]:
    """Every annotation occurrence this article's revisions carry — valid or already suppressed.

    The admin review surface for ANN-07: a questionable note is pulled out of the public document
    by :func:`suppress_annotation`, which is why the suppressed ones stay listed (flagged, not
    hidden) so an editor can see what they already decided.
    """
    with db.conn() as c:
        if c.execute("SELECT 1 FROM articles WHERE id = %s", (article_id,)).fetchone() is None:
            raise AdminError(f"article {article_id} not found", status=404)
        rows = c.execute(_ANNOTATION_SQL, (article_id,)).fetchall()
    items = [
        {
            "id": r["id"], "revision_id": r["revision_id"], "revision_ordinal": r["revision_ordinal"],
            "artifact_type": r["artifact_type"], "artifact_id": r["artifact_id"],
            "segment_id": r["segment_id"], "start_cp": int(r["start_cp"]), "end_cp": int(r["end_cp"]),
            "surface": r["surface"], "kind": r["kind"], "note": r["contextual_note"],
            "uncertain": bool(r["uncertain"]), "learning_only": bool(r["learning_only"]),
            "valid": bool(r["valid"]), "glossary_entry_id": r["glossary_entry_id"],
            "sense_id": r["sense_id"], "entity_id": r["entity_id"], "created_at": _iso(r["created_at"]),
        }
        for r in rows
    ]
    return {"article_id": article_id, "items": items, "count": len(items),
            "valid_count": sum(1 for it in items if it["valid"])}


def suppress_annotation(annotation_id: str, *, reason: str, actor: str) -> dict[str, Any]:
    """Mark one annotation invalid and republish its article (ANN-07).

    The row is never deleted: :func:`cain.publish.projection._annotations` ships only ``valid``
    occurrences, so the note leaves the public document with the next snapshot while the audit
    trail (and the annotation itself, marked invalid) survives. Reprocessing the article would
    re-run the annotator and could bring the note back; this is the targeted lever.
    """
    reason = _require_reason(reason)
    from cain.publish.snapshot import publish

    with db.conn() as c:
        row = c.execute(
            "SELECT ao.valid, ao.surface, ao.kind, ao.revision_id, r.article_id "
            "FROM annotation_occurrences ao JOIN article_revisions r ON r.id = ao.revision_id "
            "WHERE ao.id = %s FOR UPDATE OF ao",
            (annotation_id,),
        ).fetchone()
        if row is None:
            raise AdminError(f"annotation {annotation_id} not found", status=404)
        article_id = row["article_id"]
        already = not bool(row["valid"])
        c.execute("UPDATE annotation_occurrences SET valid = FALSE WHERE id = %s", (annotation_id,))
        _audit(c, actor=actor, action="suppress_annotation", target_type="annotation",
               target_id=annotation_id, reason=reason,
               before={"valid": bool(row["valid"]), "surface": row["surface"],
                       "article_id": article_id},
               after={"valid": False})

    result = publish(article_id, actor=actor)
    logger.info("annotation suppressed", extra={"annotation_id": annotation_id,
                                                "article_id": article_id, "actor": actor,
                                                "already_invalid": already})
    return {"annotation_id": annotation_id, "article_id": article_id, "valid": False,
            "already_invalid": already, "publish": result}


# ─────────────── translation correction (AC-25) ───────────────

def correct_translation(translation_id: str, *, segments: list[dict[str, Any]], reason: str,
                        actor: str) -> dict[str, Any]:
    """Correct a translation by hand: a new ``human_corrected`` version + human review, then publish."""
    reason = _require_reason(reason)
    if not segments:
        raise AdminError("segments are required", status=400)
    for seg in segments:
        if "id" not in seg or "text" not in seg:
            raise AdminError("each segment needs an id and text")
        if not isinstance(seg["text"], str):
            raise AdminError("segment text must be a string")

    from cain.publish.snapshot import publish

    with db.conn() as c:
        old = c.execute(
            "SELECT tv.*, a.id AS article_id FROM translation_versions tv "
            "JOIN article_revisions r ON r.id = tv.revision_id "
            "JOIN articles a ON a.id = r.article_id WHERE tv.id = %s FOR UPDATE OF tv",
            (translation_id,),
        ).fetchone()
        if old is None:
            raise AdminError(f"translation {translation_id} not found", status=404)

        # Overlay the corrected text onto the stored segment list, keeping segment structure.
        by_id = {str(s.get("id")): str(s.get("text")) for s in segments}
        merged = []
        for seg in (old["segments"] or []):
            seg = dict(seg)
            sid = str(seg.get("id"))
            if sid in by_id:
                seg["text"] = by_id[sid]
            merged.append(seg)

        prev = c.execute(
            "SELECT id, version FROM translation_versions WHERE revision_id = %s "
            "ORDER BY version DESC LIMIT 1", (old["revision_id"],),
        ).fetchone()
        version = (prev["version"] + 1) if prev else old["version"] + 1
        correct_id = new_id("trn")
        c.execute(
            """
            INSERT INTO translation_versions (id, revision_id, run_id, version, scope, source_lang,
                target_lang, segments, complete, warnings, status, supersedes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '[]'::jsonb, 'human_corrected', %s)
            """,
            (correct_id, old["revision_id"], old["run_id"], version, old["scope"], old["source_lang"],
             old["target_lang"], db.Jsonb(merged), bool(old["complete"]), translation_id),
        )
        c.execute("UPDATE translation_versions SET status = 'superseded' WHERE id = %s",
                  (translation_id,))
        c.execute(
            """
            INSERT INTO review_versions (id, target_type, target_id, run_id, reviewer_kind, reviewer,
                independent, scope, covered_segment_ids, result, findings)
            VALUES (%s, 'translation', %s, NULL, 'human', %s, true, 'full', %s, 'passed', '[]'::jsonb)
            """,
            (new_id("rvw"), correct_id, actor, _all_segment_ids(c, old["revision_id"])),
        )
        _audit(c, actor=actor, action="translate_correct", target_type="translation",
               target_id=correct_id, reason=reason,
               before={"superseded": translation_id}, after={"version": version})
        article_id = old["article_id"]

    result = publish(article_id, actor=actor)
    logger.info("translation corrected", extra={"translation_id": correct_id, "actor": actor,
                                                "article_id": article_id})
    return {"translation_id": correct_id, "supersedes": translation_id, "version": version,
            "article_id": article_id, "publish": result}


# ─────────────── rights ───────────────

def right(*, source_id: str, rights_mode: str, rights_basis: str, reason: str,
          actor: str) -> dict[str, Any]:
    """Upgrade or downgrade a source's rights mode (RIGHTS-03/04).

    A downgrade uses :func:`cain.publish.withdraw.revoke_source_rights`, which re-publishes every
    affected article against the new ceiling (AC-21). An upgrade requires a real basis (never
    ``unknown``) and simply raises the ceiling — the gate still caps each article at its revision.
    """
    reason = _require_reason(reason)
    from cain.publish.withdraw import revoke_source_rights

    if rights_mode not in RIGHTS_MODES:
        raise AdminError(f"rights_mode must be one of {list(RIGHTS_MODES)}")
    with db.conn() as c:
        source = c.execute("SELECT rights_mode FROM sources WHERE id = %s",
                           (source_id,)).fetchone()
        if source is None:
            raise AdminError(f"source {source_id} not found", status=404)
        current = source["rights_mode"]

    if RIGHTS_MODES.index(rights_mode) < RIGHTS_MODES.index(current):
        result = revoke_source_rights(source_id, rights_mode, actor=actor, reason=reason)
        return {"source_id": source_id, "from": current, "to": rights_mode,
                "downgrade": True, "result": result}

    if rights_basis == "unknown":
        raise AdminError("rights upgrade requires a rights_basis other than 'unknown'")
    with db.conn() as c:
        before = c.execute("SELECT rights_mode, rights_basis FROM sources WHERE id = %s FOR UPDATE",
                           (source_id,)).fetchone()
        if before is None:
            raise AdminError(f"source {source_id} not found", status=404)
        c.execute("UPDATE sources SET rights_mode = %s, rights_basis = %s, updated_at = now() "
                  "WHERE id = %s", (rights_mode, rights_basis, source_id))
        _audit(c, actor=actor, action="rights_change", target_type="source", target_id=source_id,
               reason=reason, before={"rights_mode": before["rights_mode"],
                                      "rights_basis": before["rights_basis"]},
               after={"rights_mode": rights_mode, "rights_basis": rights_basis})
    return {"source_id": source_id, "from": current, "to": rights_mode, "downgrade": False}


# alias matching the endpoint name used for both directions
def revoke_rights(source_id: str, *, rights_mode: str, reason: str, actor: str) -> dict[str, Any]:
    return right(source_id=source_id, rights_mode=rights_mode, rights_basis="unknown",
                 reason=reason, actor=actor)


def withdraw_source_rights(source_id: str, *, new_mode: str, reason: str, actor: str) -> dict[str, Any]:
    """Explicit AC-21 path: lower a source's rights and re-publish everything under it."""
    from cain.publish.withdraw import revoke_source_rights

    if new_mode not in RIGHTS_MODES:
        raise AdminError(f"new_mode must be one of {list(RIGHTS_MODES)}")
    reason = _require_reason(reason)
    return revoke_source_rights(source_id, new_mode, actor=actor, reason=reason)


# ─────────────── trends ───────────────

def _require_cluster(c: Any, cluster_id: str) -> dict[str, Any]:
    row = c.execute("SELECT * FROM event_clusters WHERE id = %s FOR UPDATE", (cluster_id,)).fetchone()
    if row is None:
        raise AdminError(f"cluster {cluster_id} not found", status=404)
    return dict(row)


def merge_cluster(cluster_id: str, *, into: str, reason: str, actor: str) -> dict[str, Any]:
    """Merge one cluster into another (ADM-06): re-point memberships, mark the source merged."""
    reason = _require_reason(reason)
    if cluster_id == into:
        raise AdminError("cannot merge a cluster into itself")
    with db.conn() as c:
        src = _require_cluster(c, cluster_id)
        dst = _require_cluster(c, into)
        moved = c.execute(
            "UPDATE cluster_memberships cm SET cluster_id = %s WHERE cluster_id = %s "
            "AND NOT EXISTS (SELECT 1 FROM cluster_memberships x WHERE x.cluster_id = %s "
            "AND x.article_id = cm.article_id) RETURNING cm.article_id",
            (into, cluster_id, into),
        ).fetchall()
        c.execute("DELETE FROM cluster_memberships WHERE cluster_id = %s", (cluster_id,))
        history = list(src.get("history") or [])
        history.append({"merged_into": into, "at": _iso(_now()), "actor": actor, "reason": reason})
        c.execute("UPDATE event_clusters SET status = 'merged', merged_into = %s, history = %s "
                  "WHERE id = %s", (into, db.Jsonb(history), cluster_id))
        _audit(c, actor=actor, action="merge_cluster", target_type="trend", target_id=cluster_id,
               reason=reason, before={"status": src["status"]},
               after={"merged_into": into, "moved": len(moved), "into_status": dst["status"]})
    return {"cluster_id": cluster_id, "merged_into": into, "moved": len(moved)}


def split_cluster(cluster_id: str, *, article_ids: list[str], reason: str, actor: str) -> dict[str, Any]:
    """Split: move the named articles out of the cluster into a fresh one (ADM-06)."""
    reason = _require_reason(reason)
    if not article_ids:
        raise AdminError("article_ids are required", status=400)
    from cain.ids import new_id as nid

    with db.conn() as c:
        src = _require_cluster(c, cluster_id)
        new_cluster = nid("clu")
        c.execute(
            """
            INSERT INTO event_clusters (id, kind, label_en, key_terms, status, confirmation)
            VALUES (%s, %s, %s, %s, 'active', 'unknown')
            """,
            (new_cluster, src["kind"], src["label_en"] + " (split)", src.get("key_terms") or []),
        )
        moved = 0
        for aid in article_ids:
            member = c.execute("SELECT * FROM cluster_memberships WHERE cluster_id = %s AND article_id = %s",
                               (cluster_id, aid)).fetchone()
            if member is None:
                continue
            c.execute(
                """
                INSERT INTO cluster_memberships (cluster_id, article_id, summary_id, independent_group,
                                                 relation, evidence)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (new_cluster, aid, member["summary_id"], member["independent_group"],
                 member["relation"], db.Jsonb(member.get("evidence") or {})),
            )
            c.execute("DELETE FROM cluster_memberships WHERE cluster_id = %s AND article_id = %s",
                      (cluster_id, aid))
            moved += 1
        history = list(src.get("history") or [])
        history.append({"split_into": new_cluster, "articles": article_ids, "at": _iso(_now()),
                        "actor": actor, "reason": reason})
        c.execute("UPDATE event_clusters SET history = %s WHERE id = %s",
                  (db.Jsonb(history), cluster_id))
        _audit(c, actor=actor, action="split_cluster", target_type="trend", target_id=cluster_id,
               reason=reason, after={"new_cluster": new_cluster, "moved": moved})
    return {"cluster_id": cluster_id, "new_cluster": new_cluster, "moved": moved}


def mark_cluster(cluster_id: str, *, confirmation: str, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    allowed = ("primary_announcement", "independently_reported", "unconfirmed", "rumor", "unknown")
    if confirmation not in allowed:
        raise AdminError(f"confirmation must be one of {list(allowed)}")
    with db.conn() as c:
        src = _require_cluster(c, cluster_id)
        c.execute("UPDATE event_clusters SET confirmation = %s WHERE id = %s",
                  (confirmation, cluster_id))
        _audit(c, actor=actor, action="mark_cluster", target_type="trend", target_id=cluster_id,
               reason=reason, before={"confirmation": src["confirmation"]}, after={"confirmation": confirmation})
    return {"cluster_id": cluster_id, "confirmation": confirmation}


def pin_cluster(cluster_id: str, *, pinned: bool, reason: str, actor: str) -> dict[str, Any]:
    """Pin/unpin the cluster's current trend items (they stay at the top of the block)."""
    reason = _require_reason(reason)
    with db.conn() as c:
        _require_cluster(c, cluster_id)
        n = c.execute("UPDATE trend_items SET pinned = %s WHERE cluster_id = %s RETURNING id",
                      (bool(pinned), cluster_id)).fetchall()
        _audit(c, actor=actor, action="pin", target_type="trend", target_id=cluster_id,
               reason=reason, after={"pinned": bool(pinned), "items": len(n)})
    return {"cluster_id": cluster_id, "pinned": bool(pinned), "items": len(n)}


def recompute_trends() -> dict[str, Any]:
    """Run a trend snapshot now (synchronous; the recomputed block is visible immediately)."""
    from cain.trends.snapshot import compute

    result = compute()
    return {"snapshot_id": result.get("snapshot_id"), "status": result.get("status"),
            "items": len(result.get("items") or []), "calculated_at": result.get("calculated_at")}


# ─────────────── glossary ───────────────

def update_glossary(*, entry_id: str | None, simplified: str | None, pinyin: str | None,
                    senses: list[dict[str, Any]] | None, actor: str, reason: str,
                    category: str = "vocab", traditional: str | None = None,
                    status: str = "approved") -> dict[str, Any]:
    """Create (no entry_id) or update (with entry_id) a glossary entry and its senses (ADM glossary CRUD)."""
    reason = _require_reason(reason)
    from cain.glossary import pinyin as pinyin_mod

    with db.conn() as c:
        if entry_id is None:
            if not simplified or not pinyin:
                raise AdminError("simplified and pinyin are required to create an entry")
            pinyin_plain = pinyin_mod.plain(pinyin)
            new_entry = new_id("gls")
            c.execute(
                """
                INSERT INTO glossary_entries (id, simplified, traditional, pinyin, pinyin_plain,
                    category, status, source)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'editor')
                ON CONFLICT (simplified, pinyin) DO NOTHING
                """,
                (new_entry, simplified, traditional, pinyin, pinyin_plain, category, status),
            )
            if c.execute("SELECT 1 FROM glossary_entries WHERE id = %s", (new_entry,)).fetchone() is None:
                raise AdminError("an entry with that (simplified, pinyin) already exists", status=409)
            created = True
            target = new_entry
        else:
            existing = c.execute("SELECT id FROM glossary_entries WHERE id = %s FOR UPDATE",
                                 (entry_id,)).fetchone()
            if existing is None:
                raise AdminError(f"glossary entry {entry_id} not found", status=404)
            sets, params = [], []
            for col, val in (("simplified", simplified), ("traditional", traditional),
                             ("pinyin", pinyin), ("category", category), ("status", status)):
                if val is not None:
                    sets.append(f"{col} = %s")
                    params.append(val)
            if pinyin:
                sets.append("pinyin_plain = %s")
                params.append(pinyin_mod.plain(pinyin))
            if sets:
                c.execute(f"UPDATE glossary_entries SET {', '.join(sets)}, version = version + 1, "
                          f"updated_at = now() WHERE id = %s", [*params, entry_id])
            created = False
            target = entry_id

        if senses is not None:
            c.execute("DELETE FROM glossary_senses WHERE entry_id = %s", (target,))
            for ordinal, sense in enumerate(senses, start=1):
                if not sense.get("english"):
                    raise AdminError("each sense needs english text")
                c.execute(
                    """
                    INSERT INTO glossary_senses (id, entry_id, ordinal, english, note, example_zh,
                        example_en, example_kind, example_source_url)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (new_id("sns"), target, ordinal, sense["english"], sense.get("note"),
                     sense.get("example_zh"), sense.get("example_en"), sense.get("example_kind"),
                     sense.get("example_source_url")),
                )
            c.execute("UPDATE glossary_entries SET updated_at = now() WHERE id = %s", (target,))

        _audit(c, actor=actor, action="glossary_edit", target_type="term", target_id=target,
               reason=reason, after={"created": created, "senses": None if senses is None else len(senses)})

    from cain.glossary import lookup

    return {"entry_id": target, "created": created, "entry": lookup.get_entry(target)}


def delete_glossary_sense(entry_id: str, *, sense_id: str, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    with db.conn() as c:
        row = c.execute("DELETE FROM glossary_senses WHERE id = %s AND entry_id = %s RETURNING id",
                        (sense_id, entry_id)).fetchone()
        if row is None:
            raise AdminError(f"sense {sense_id} not found on entry {entry_id}", status=404)
        c.execute("UPDATE glossary_entries SET updated_at = now() WHERE id = %s", (entry_id,))
        _audit(c, actor=actor, action="glossary_edit", target_type="term", target_id=entry_id,
               reason=reason, after={"removed_sense": sense_id})
    return {"entry_id": entry_id, "removed_sense": sense_id}


def retire_glossary(entry_id: str, *, redirect_to: str | None, reason: str, actor: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    with db.conn() as c:
        row = c.execute("SELECT id, status FROM glossary_entries WHERE id = %s FOR UPDATE",
                        (entry_id,)).fetchone()
        if row is None:
            raise AdminError(f"glossary entry {entry_id} not found", status=404)
        if redirect_to:
            if redirect_to == entry_id:
                raise AdminError("cannot redirect an entry to itself")
            if c.execute("SELECT 1 FROM glossary_entries WHERE id = %s", (redirect_to,)).fetchone() is None:
                raise AdminError(f"redirect target {redirect_to} not found", status=404)
        c.execute("UPDATE glossary_entries SET status = 'retired', redirect_to = %s, "
                  "updated_at = now() WHERE id = %s", (redirect_to, entry_id))
        _audit(c, actor=actor, action="glossary_edit", target_type="term", target_id=entry_id,
               reason=reason, before={"status": row["status"]},
               after={"status": "retired", "redirect_to": redirect_to})
    return {"entry_id": entry_id, "status": "retired", "redirect_to": redirect_to}


def feature_word(day: str, entry_id: str, *, reason: str, actor: str) -> dict[str, Any]:
    """Pin a day's featured word (ADM featured-word) via the glossary module's audited override."""
    from cain.glossary.featured import override

    try:
        result = override(day, entry_id, actor=actor, reason=_require_reason(reason))
    except (ValueError, LookupError) as exc:
        raise AdminError(str(exc), status=422) from exc
    return result


# ─────────────── corrections ───────────────

def list_corrections(*, status: str | None = None, cursor: str | None = None,
                     limit: int = 25) -> dict[str, Any]:
    limit = max(1, min(limit, 100))
    offset = _decode_cursor(cursor)
    where, params = [], []
    if status:
        where.append("status = %s")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with db.conn() as c:
        rows = c.execute(
            f"SELECT id, target_type, target_id, category, message, status, resolution, public_note, "
            f"created_at, resolved_at FROM corrections {clause} "
            "ORDER BY created_at DESC LIMIT %s OFFSET %s",
            params + [limit + 1, offset],
        ).fetchall()
    items = [_row_json(dict(r)) for r in rows]
    next_cursor = None
    if len(items) > limit:
        items = items[:limit]
        next_cursor = _encode_cursor(offset + limit)
    return {"items": items, "next_cursor": next_cursor, "count": len(items)}


def update_correction(correction_id: str, *, status: str, resolution: str,
                      public_note: str | None, actor: str) -> dict[str, Any]:
    reason = _require_reason(resolution)
    if status not in ("accepted", "rejected", "fixed"):
        raise AdminError("status must be accepted, rejected or fixed")
    with db.conn() as c:
        before = c.execute("SELECT status, target_type, target_id FROM corrections WHERE id = %s FOR UPDATE",
                           (correction_id,)).fetchone()
        if before is None:
            raise AdminError(f"correction {correction_id} not found", status=404)
        c.execute(
            "UPDATE corrections SET status = %s, resolution = %s, public_note = %s, "
            "resolved_at = now() WHERE id = %s",
            (status, reason, public_note, correction_id),
        )
        _audit(c, actor=actor, action="resolve_correction", target_type="correction",
               target_id=correction_id, reason=reason, before={"status": before["status"]},
               after={"status": status})
    republished = None
    if before["target_type"] == "article" and public_note and status == "fixed":
        # ADM-04: a material correction note shows on the article, so rebuild its public snapshot.
        from cain.publish.snapshot import publish

        republished = publish(before["target_id"], actor=actor)
    return {"correction_id": correction_id, "status": status, "republished": republished}


# ─────────────── jobs & budget ───────────────

def jobs_overview(*, state: str | None = None, kind: str | None = None, limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(limit, 200))
    where, params = [], []
    if state:
        where.append("state = %s")
        params.append(state)
    if kind:
        where.append("kind = %s")
        params.append(kind)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with db.conn() as c:
        rows = c.execute(
            f"SELECT id, kind, state, priority, attempts, max_attempts, resource, idempotency_key, "
            f"last_error, error_class, created_at, updated_at FROM jobs {clause} "
            "ORDER BY id DESC LIMIT %s", params + [limit],
        ).fetchall()
        from cain.jobs import queue

        stats = queue.stats()
    return {"jobs": [_row_json(dict(r)) for r in rows], "stats": stats, "count": len(rows)}


def retry_job(job_id: int, *, actor: str, reason: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    from cain.jobs import queue

    ok = queue.retry(int(job_id))
    if ok:
        with db.conn() as c:
            _audit(c, actor=actor, action="retry_job", target_type="job", target_id=str(job_id),
                   reason=reason)
    return {"job_id": int(job_id), "retried": ok}


def cancel_job(job_id: int, *, actor: str, reason: str) -> dict[str, Any]:
    reason = _require_reason(reason)
    from cain.jobs import queue

    ok = queue.cancel(int(job_id))
    if ok:
        with db.conn() as c:
            _audit(c, actor=actor, action="cancel_job", target_type="job", target_id=str(job_id),
                   reason=reason)
    return {"job_id": int(job_id), "cancelled": ok}


def budget_usage(*, days: int = 14) -> dict[str, Any]:
    """Daily per-stage/per-model token usage from the ledger (PIPE-09), default last 14 days."""
    days = max(1, min(days, 90))
    from cain.config import pipeline_config

    cfg = pipeline_config().get("budget") or {}
    daily_limit = int(cfg.get("daily_tokens", 0))
    with db.conn() as c:
        rows = c.execute(
            "SELECT day, stage, model, SUM(tokens) AS tokens, SUM(reserved_tokens) AS reserved, "
            "SUM(cost_usd) AS cost FROM budget_ledger "
            "WHERE day >= (now() AT TIME ZONE 'utc')::date - (%s - 1) "
            "GROUP BY day, stage, model ORDER BY day DESC, tokens DESC",
            (days,),
        ).fetchall()
    by_day: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = r["day"].isoformat()
        entry = by_day.setdefault(key, {"day": key, "tokens_used": 0, "daily_limit": daily_limit,
                                        "stages": {}, "models": {}})
        tokens = int(r["tokens"] or 0) + int(r["reserved"] or 0)
        entry["tokens_used"] += tokens
        entry["stages"][r["stage"]] = entry["stages"].get(r["stage"], 0) + tokens
        entry["models"][r["model"]] = entry["models"].get(r["model"], 0) + tokens
        if r["cost"] is not None:
            entry.setdefault("cost_usd", 0)
            entry["cost_usd"] = round(entry.get("cost_usd", 0) + float(r["cost"]), 6)
    return {"days": days, "daily_limit": daily_limit, "by_day": list(by_day.values())}


def today_budget() -> dict[str, Any]:
    with db.conn() as c:
        row = c.execute(
            "SELECT COALESCE(SUM(tokens),0) AS tokens, COALESCE(SUM(reserved_tokens),0) AS reserved "
            "FROM budget_ledger WHERE day = (now() AT TIME ZONE 'utc')::date"
        ).fetchone()
    from cain.config import pipeline_config

    cfg = pipeline_config().get("budget") or {}
    daily = int(cfg.get("daily_tokens", 0))
    reserve = int(cfg.get("reserve_per_call_tokens", 0))
    used = int(row["tokens"] or 0) + int(row["reserved"] or 0)
    return {"used": used, "daily_limit": daily,
            "paused": daily > 0 and used + reserve > daily}
