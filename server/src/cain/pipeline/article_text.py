"""Shared article-text helpers for the enrichment stages (ARCHITECTURE §4/§5).

Model stages need the same three things every time: the revision context (article + source +
revision + segments), a bounded plain-text block of segments for the prompt, and a record of
*which* segments actually went in (so evidence ids can be validated afterwards, SUM-02).
Segment text is untrusted and always enters the prompt through :func:`cain.prompts.wrap_untrusted`
(SEC-01). Inside the prompt, segments are addressed by the short id ``s<ordinal>``; the full id
``<revision_id>:s<ordinal>`` is what gets stored.
"""
from __future__ import annotations

import re
from typing import Any, NamedTuple

from cain import db
from cain.jobs.runner import PermanentError
from cain.prompts import wrap_untrusted

__all__ = ["SegmentsBlock", "full_id", "load_revision", "segments_block", "short_id"]

_SHORT_RE = re.compile(r"^s(\d+)$")


class SegmentsBlock(NamedTuple):
    """Bounded untrusted-text block plus the ids that made it in (SUM-02 evidence universe)."""

    text: str
    included_ids: list[str]
    truncated: bool


def short_id(full_id_: str) -> str:
    """'rev_1:s3' → 's3' (already-short ids pass through)."""
    return full_id_.rsplit(":", 1)[-1] if ":" in full_id_ else full_id_


def full_id(short: str, revision_id: str) -> str | None:
    """'s3' + 'rev_1' → 'rev_1:s3'; None when the string is not a short segment id."""
    if _SHORT_RE.match(short or ""):
        return f"{revision_id}:{short}"
    return None


def load_revision(revision_id: str) -> dict[str, Any]:
    """One dict with the revision, its article, its source and its segments (ordinal order)."""
    with db.conn() as c:
        revision = c.execute("SELECT * FROM article_revisions WHERE id = %s", (revision_id,)).fetchone()
        if revision is None:
            raise PermanentError(f"unknown revision {revision_id}")
        article = c.execute("SELECT * FROM articles WHERE id = %s", (revision["article_id"],)).fetchone()
        if article is None:  # FK makes this unreachable unless rows were deleted mid-flight
            raise PermanentError(f"revision {revision_id} has no article")
        source = c.execute("SELECT * FROM sources WHERE id = %s", (article["source_id"],)).fetchone()
        if source is None:
            raise PermanentError(f"article {article['id']} has no source")
        segments = c.execute(
            "SELECT id, ordinal, kind, text FROM source_segments WHERE revision_id = %s "
            "ORDER BY ordinal ASC",
            (revision_id,),
        ).fetchall()
    return {
        "article": dict(article),
        "source": dict(source),
        "revision": dict(revision),
        "segments": [dict(s) for s in segments],
    }


def segments_block(segments: list[dict[str, Any]], max_chars: int, *, article_id: str | None = None) -> SegmentsBlock:
    """Render segments as ``[s{ordinal}] ({kind}) {text}`` lines, wrapped as untrusted data.

    Stops adding segments once the (unwrapped) block would exceed ``max_chars`` — except that the
    first segment is always included so a tiny budget still gives the model something. Returns the
    wrapped text, the *full* ids that were included, and whether anything was cut.
    """
    lines: list[str] = []
    included: list[str] = []
    used = 0
    truncated = False
    for seg in segments:
        sid = seg.get("id") or ""
        ordinal = seg.get("ordinal")
        if ordinal is None:
            m = re.search(r":?s(\d+)$", sid)
            ordinal = int(m.group(1)) if m else len(included) + 1
        line = f"[s{ordinal}] ({seg.get('kind') or 'p'}) {seg.get('text') or ''}"
        if included and used + len(line) + 1 > max_chars:
            truncated = True
            break
        lines.append(line)
        included.append(sid)
        used += len(line) + 1
    anchor = article_id or (included[0].rsplit(":", 1)[0] if included else "unknown")
    return SegmentsBlock(text=wrap_untrusted(anchor, "\n".join(lines)), included_ids=included, truncated=truncated)
