"""``poll_source``: run one source adapter, record the poll, upsert new articles (ING-01..07).

The adapter does I/O and parsing; this stage owns every write: one ``source_polls`` row per
outcome (SRC-02 health), the source's validator/backoff bookkeeping, dedupe on canonical URL, and
the ``extract`` jobs for whatever is new. Every failure path still records a poll *and* commits it
before raising, so a worker crash cannot lose the health signal (AC-02).

Outcomes follow the migration's CHECK-free list on ``source_polls.outcome``:
``ok | not_modified | empty | http_error | rate_limited | denied | network_error | parse_error |
robots_disallowed``. A successful poll with zero items is ``empty`` — a success, not a failure
(ING-02).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from cain import db, ids, log
from cain.extract.fingerprint import sha256_text
from cain.extract.urls import host_of
from cain.fetch.safe import FetchError
from cain.jobs import queue
from cain.jobs.runner import PermanentError, RightsDenied, TransientError, register
from cain.jobs.scheduler import schedule_after_errors, schedule_rate_limited
from cain.sources import registry as source_registry
from cain.sources.adapters import ADAPTERS

logger = log.get("pipeline.poll_source")

__all__ = ["handle"]

#: FetchError messages that mean "robots.txt said no" (adapters raise rights errors for both)
_ROBOTS_HINTS = ("robots", "disallowed")

#: feed bodies are plain text by adapter contract, but a rogue 10 MB summary must not be stored
FEED_SUMMARY_MAX_CHARS = 2000
#: feed-provided full text rides along in the extract job instead of being fetched twice
MAX_PAYLOAD_CONTENT_BYTES = 200_000
DENIED_BACKOFF_S = 24 * 3600
DIAGNOSTIC_MAX = 500
MAX_ENQUEUE_PER_POLL = 500  # bounded work per job; the next slot picks up the rest


def _now() -> datetime:
    return datetime.now(UTC)


def _outcome_for_error(exc: FetchError) -> str:
    """Map a FetchError onto the ``source_polls.outcome`` vocabulary."""
    message = str(exc).lower()
    if exc.error_class == "rights":
        return "robots_disallowed" if any(h in message for h in _ROBOTS_HINTS) else "denied"
    if exc.error_class == "transient":
        if exc.status in (429, 503) or exc.retry_after_s is not None:
            return "rate_limited"
        return "http_error" if "http " in message else "network_error"
    if "parse" in message:
        return "parse_error"
    return "http_error"


def _record_poll(source_id: str, *, started: datetime, outcome: str, status: int | None,
                 discovered: int = 0, new_items: int = 0, retry_after_s: int | None = None,
                 adapter_version: str | None = None, diagnostics: str | None = None) -> str:
    """Insert the source_polls row in its own transaction (visible even when the job fails)."""
    poll_id = ids.new_id("poll")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO source_polls (id, source_id, started_at, finished_at, outcome, http_status,
                                      discovered, new_items, retry_after_s, adapter_version, diagnostics)
            VALUES (%s, %s, %s, now(), %s, %s, %s, %s, %s, %s, %s)
            """,
            (poll_id, source_id, started, outcome, status, discovered, new_items, retry_after_s,
             adapter_version, (diagnostics or "")[:DIAGNOSTIC_MAX] or None),
        )
    return poll_id


def _finish_success(source: dict, *, etag: str | None, last_modified: str | None,
                    new_count: int, now: datetime) -> None:
    with db.conn() as c:
        c.execute(
            """
            UPDATE sources
            SET last_attempt_at = %s, last_success_at = %s, consecutive_errors = 0,
                last_error = NULL, backoff_until = NULL,
                etag = COALESCE(%s, etag), last_modified = COALESCE(%s, last_modified),
                item_count = item_count + %s, updated_at = now()
            WHERE id = %s
            """,
            (now, now, etag, last_modified, new_count, source["id"]),
        )


def _finish_failure(source: dict, error: str, *, retry_after_s: int | None,
                    outcome: str, now: datetime) -> None:
    """Bump the error streak and set the source-level backoff (SRC-02, AC-02)."""
    errors = int(source.get("consecutive_errors") or 0) + 1
    if outcome == "rate_limited":
        backoff_until = schedule_rate_limited(source["id"], retry_after_s, errors, now)
    elif outcome in {"denied", "robots_disallowed"}:
        backoff_until = now + timedelta(seconds=DENIED_BACKOFF_S)
    else:
        backoff_until = schedule_after_errors(errors, now)
    with db.conn() as c:
        c.execute(
            """
            UPDATE sources
            SET last_attempt_at = %s, consecutive_errors = %s, last_error = %s,
                backoff_until = COALESCE(%s, backoff_until), updated_at = now()
            WHERE id = %s
            """,
            (now, errors, f"{outcome}: {error}"[:DIAGNOSTIC_MAX], backoff_until, source["id"]),
        )


@register("poll_source")
def handle(job: queue.Job) -> dict:
    source_id = job.payload.get("source_id")
    if not source_id:
        raise PermanentError("poll_source payload needs source_id")
    source = source_registry.get_source(source_id)  # native column types for the adapter
    if source is None:
        raise PermanentError(f"unknown source {source_id}")
    if not source.get("enabled"):
        return {"skipped": "disabled"}
    backoff_until = source.get("backoff_until")
    if backoff_until is not None and backoff_until > _now():
        # A queue-level retry of a failed poll must not punch through Retry-After (ING-02):
        # the source is polled again on its next due slot instead.
        logger.info("poll skipped while the source is in backoff",
                    extra={"source_id": source_id, "backoff_until": backoff_until.isoformat()})
        return {"skipped": "backoff"}

    adapter = ADAPTERS.get(source.get("adapter") or "")
    if adapter is None:
        raise PermanentError(f"no adapter named {source.get('adapter')!r}")

    started = _now()
    try:
        result = adapter.discover(source)
    except FetchError as exc:
        outcome = _outcome_for_error(exc)
        _record_poll(source_id, started=started, outcome=outcome, status=exc.status,
                     retry_after_s=exc.retry_after_s, adapter_version=getattr(adapter, "version", None),
                     diagnostics=str(exc))
        _finish_failure(source, str(exc), retry_after_s=exc.retry_after_s, outcome=outcome, now=_now())
        if outcome in {"denied", "robots_disallowed"}:
            raise RightsDenied(str(exc)) from exc
        if exc.error_class == "permanent":
            raise PermanentError(str(exc)) from exc
        raise TransientError(str(exc)) from exc

    items = list(result.items)
    now = _now()
    if result.not_modified:
        _finish_success(source, etag=result.etag, last_modified=result.last_modified,
                        new_count=0, now=now)
        _record_poll(source_id, started=started, outcome="not_modified", status=result.status or 304,
                     adapter_version=getattr(adapter, "version", None))
        return {"discovered": 0, "new": 0, "duplicates": 0, "outcome": "not_modified"}

    new_count, duplicates, pending_extracts = _upsert_articles(items, source)
    outcome = "empty" if not items else "ok"
    _finish_success(source, etag=result.etag, last_modified=result.last_modified,
                    new_count=new_count, now=now)
    _record_poll(source_id, started=started, outcome=outcome, status=result.status,
                 discovered=len(items), new_items=new_count,
                 adapter_version=getattr(adapter, "version", None))
    # enqueue only now: the article rows are committed and visible, so another worker that claims
    # an extract job immediately cannot fail with "unknown article"
    _enqueue_extracts(pending_extracts)
    if duplicates:
        logger.info("duplicate items skipped", extra={"source_id": source_id, "duplicates": duplicates})
    return {"discovered": len(items), "new": new_count, "duplicates": duplicates,
            "outcome": outcome}


def _upsert_articles(items: list, source: dict) -> tuple[int, int, list[tuple[dict, str, int]]]:
    """Insert unseen items by canonical URL (ING-04).

    Returns ``(new, duplicates, pending_extract_jobs)`` where each pending job is
    ``(payload, resource, priority)``. Enqueueing happens in the caller, after this transaction
    commits — a job written inside it would be claimable before the article row exists.
    """
    now = _now()
    new = duplicates = 0
    pending: list[tuple[dict, str, int]] = []
    with db.conn() as c:
        for item in items[:MAX_ENQUEUE_PER_POLL]:
            url = item.url
            if c.execute("SELECT 1 FROM articles WHERE canonical_url = %s", (url,)).fetchone():
                duplicates += 1
                continue
            article_id = ids.new_id("art")
            summary = item.summary
            if summary and len(summary) > FEED_SUMMARY_MAX_CHARS:
                summary = summary[:FEED_SUMMARY_MAX_CHARS]
            c.execute(
                """
                INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                      author_name, published_at, published_at_raw, discovered_at,
                                      feed_summary, language, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'discovered')
                ON CONFLICT (canonical_url) DO NOTHING
                """,
                (article_id, source["id"], url, sha256_text(url), item.title, item.author,
                 item.published_at, item.published_raw, now, summary, item.language),
            )
            if c.execute("SELECT 1 FROM articles WHERE canonical_url = %s", (url,)).fetchone() is None:
                duplicates += 1  # lost an insert race; another worker owns this URL
                continue
            new += 1
            payload: dict[str, Any] = {"article_id": article_id}
            if item.content_html:
                payload["has_feed_content"] = True
                blob = item.content_html.encode("utf-8", "replace")
                if len(blob) <= MAX_PAYLOAD_CONTENT_BYTES:
                    payload["content_html"] = item.content_html
            pending.append((payload, f"host:{host_of(url)}", int(source.get("priority") or 50)))
    return new, duplicates, pending


def _enqueue_extracts(pending: list[tuple[dict, str, int]]) -> None:
    """Enqueue extract for freshly discovered articles (idempotent per article)."""
    for payload, resource, priority in pending:
        queue.enqueue("extract", payload, key=f"extract:{payload['article_id']}:",
                      resource=resource, priority=priority)
