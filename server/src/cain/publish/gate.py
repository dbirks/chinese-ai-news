"""Publication gate (ARCHITECTURE §7; PIPE-04/06, VER-05/06, RIGHTS-02/03).

The one place that decides *whether* an article may become public and *how much* of it may be
shown. Nothing here writes: :func:`evaluate` is a pure read of the current revision's rights
decision, the latest passing summary, the latest translation whose **own** review passed, and the
screening verdict. ``snapshot.publish`` turns a decision into an atomic snapshot.

Two rules are load-bearing and easy to get wrong, so they are stated where the code enforces them:

* **Rights are a ceiling, never a floor (RIGHTS-02/03).** The public mode is never higher than the
  revision's stored ``rights_mode`` *and* never higher than the source's current ``rights_mode``, so
  a rights downgrade at the source invalidates the published mode (AC-21) even though the revision
  row still records the old, wider decision. A model output can never raise the ceiling.
* **A review approves exactly one artifact version (VER-06).** Approval is matched by
  ``review_versions.target_id == <displayed artifact id>``; version N's passing review never carries
  to version N+1, and an older passing version may still be shown while a newer one is pending
  because the *displayed* artifact is the reviewed one.

**Completeness is a third gate on top of rights (ADR 0005).** ``[publication].require_full_translation``
makes a half-processed article *not publishable* instead of publishing it as a summary or link card,
and ``[publication].require_summary`` does the same for an article with no approved summary. Both
flags are read through :func:`publication_config` so the whole pipeline asks one place; when the keys
are absent the released behaviour (mode = what rights and reviews allow) is unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

from cain import db
from cain.config import pipeline_config

__all__ = [
    "CAUSE_RIGHTS",
    "CAUSE_SUMMARY",
    "CAUSE_TRANSLATION",
    "EXCERPT",
    "FULL",
    "INCOMPLETE",
    "INCOMPLETE_REASON",
    "LINK_ONLY",
    "MODE_ORDER",
    "REVIEW_PASS",
    "SUMMARY_ONLY",
    "GateDecision",
    "evaluate",
    "max_publication_chars",
    "publication_config",
    "requires_full_translation",
    "requires_summary",
    "review_pass_results",
]

LINK_ONLY = "link_only"
SUMMARY_ONLY = "summary_only"
EXCERPT = "excerpt"
FULL = "full"
#: ascending permissiveness — used to take the *minimum* of two rights decisions
MODE_ORDER: tuple[str, ...] = (LINK_ONLY, SUMMARY_ONLY, EXCERPT, FULL)

SUMMARY_STATUSES = ("passed", "passed_minor")
TRANSLATION_STATUSES = ("passed", "passed_minor", "human_corrected")
REVIEW_PASS = ("passed", "passed_minor")

REASON_SPAM = "screened_out"

#: gate code for "the article is not finished yet" (ADR 0005) — drives the quiet hold in snapshot.py
INCOMPLETE = "incomplete"
INCOMPLETE_REASON = "Still being translated and checked."
#: which completeness requirement is unmet (drives the once-per-article rights log in snapshot.py)
CAUSE_RIGHTS = "rights"
CAUSE_SUMMARY = "summary"
CAUSE_TRANSLATION = "translation"
CAUSE_TEXT = "text"  # only an excerpt of the article could be read (D-036)
#: status_reason prefix for an article whose review attempts are used up (D-036): it is not "still
#: being translated" any more, nothing is queued for it, and it stays off the site until reprocessed
REVIEW_FAILED = "review_failed"
#: status_reason prefix for an article we could only read an excerpt of (a teaser feed whose page is
#: unreadable, D-036): under the full-translation policy it can never be published
EXCERPT_ONLY = "excerpt_only"
EXCERPT_ONLY_REASON = "Only the opening of this article could be read, so it cannot be translated in full."
#: extraction scopes that are not the whole article
EXCERPT_SCOPES = ("feed_excerpt", "title_only")
#: version statuses that mean "reviewed and rejected" (pending_review / superseded are neither)
REJECTED_STATUSES = ("issues", "failed")


def publication_config() -> dict[str, Any]:
    """``[publication]`` from pipeline.toml — the single place the completeness policy is read."""
    cfg = pipeline_config().get("publication") or {}
    return cfg if isinstance(cfg, dict) else {}


def requires_full_translation() -> bool:
    """Publish only a complete, reviewed translation (ADR 0005). Absent key = legacy behaviour."""
    return bool(publication_config().get("require_full_translation", False))


def requires_summary() -> bool:
    """Never publish an item without an approved summary. Absent key = legacy behaviour."""
    return bool(publication_config().get("require_summary", False))


def max_publication_chars() -> int:
    """``[publication].max_chars``: text longer than this is not worth translating (0 = no limit).

    A throughput guard, not a rights rule: the enrichment route uses it to skip a huge post that
    would otherwise hold a model slot across many chunks (ADR 0005's accepted consequence is lower
    throughput, its rejected consequence is a blocked queue).
    """
    try:
        return max(0, int(publication_config().get("max_chars", 0) or 0))
    except (TypeError, ValueError):
        return 0


@dataclass
class GateDecision:
    """What the gate concluded about one article, ready for :mod:`cain.publish.projection`."""

    publishable: bool
    mode: str = LINK_ONLY
    reason: str = ""
    summary_id: str | None = None
    translation_id: str | None = None
    classification_id: str | None = None
    score_id: str | None = None
    hold: bool = False
    hold_reason: str | None = None
    #: machine-readable cause when ``publishable`` is False (drives withdraw vs. hold in snapshot.py)
    code: str | None = None
    article_id: str = ""
    revision_id: str = ""
    #: effective rights ceiling after min(revision, source)
    rights_mode: str = LINK_ONLY
    #: True when only the title was ever available (SUM-02 / title-only link cards)
    title_only: bool = False
    #: when ``code == 'incomplete'``: which requirement is still unmet (rights|summary|translation)
    incomplete_cause: str | None = None
    #: incomplete for good: the summary or translation failed review max_revision_attempts times
    review_exhausted: bool = False
    #: set when the article can never complete (review_failed | excerpt_only): the publisher skips it
    #: with this prefix instead of holding it as work in progress
    final_code: str | None = None

    @property
    def shows_summary(self) -> bool:
        return self.summary_id is not None and self.mode != LINK_ONLY

    @property
    def shows_text(self) -> bool:
        return self.mode in (EXCERPT, FULL)


def _min_mode(a: str, b: str) -> str:
    """The more restrictive of two modes (unknown values count as the most restrictive)."""
    ia = MODE_ORDER.index(a) if a in MODE_ORDER else -1
    ib = MODE_ORDER.index(b) if b in MODE_ORDER else -1
    return a if ia <= ib else b


def _allow_minor() -> bool:
    review = pipeline_config().get("review") or {}
    return bool(review.get("allow_minor", True))


def review_pass_results() -> tuple[str, ...]:
    """Review results that count as approval — ``passed_minor`` only when [review].allow_minor."""
    return REVIEW_PASS if _allow_minor() else ("passed",)


_ARTICLE_SQL = """
    SELECT a.id, a.source_id, a.canonical_url, a.original_title, a.author_name, a.published_at,
           a.discovered_at, a.language, a.status, a.suppressed, a.is_archival,
           a.current_revision_id, a.current_snapshot_id,
           (a.pinned_until IS NOT NULL AND a.pinned_until > now()) AS pinned,
           s.name AS source_name, s.enabled AS source_enabled,
           s.rights_mode AS source_rights_mode, s.max_excerpt_chars AS source_max_excerpt_chars
      FROM articles a
      JOIN sources s ON s.id = a.source_id
     WHERE a.id = %s
"""


def _load_context(c: psycopg.Connection, article_id: str) -> dict[str, Any] | None:
    article = c.execute(_ARTICLE_SQL, (article_id,)).fetchone()
    if article is None:
        return None
    if article["current_revision_id"]:
        revision = c.execute(
            "SELECT id, ordinal, rights_mode, extraction_scope, extraction_status, title "
            "FROM article_revisions WHERE id = %s",
            (article["current_revision_id"],),
        ).fetchone()
    else:
        revision = None
    if revision is None:
        # No (or dangling) pointer: the newest revision is the current content.
        revision = c.execute(
            "SELECT id, ordinal, rights_mode, extraction_scope, extraction_status, title "
            "FROM article_revisions WHERE article_id = %s ORDER BY ordinal DESC LIMIT 1",
            (article_id,),
        ).fetchone()
    article["revision"] = revision
    return article


def _latest_review_result(c: psycopg.Connection, target_type: str, target_id: str) -> str | None:
    """Current verdict on this exact artifact version (VER-06), or None when it was never reviewed."""
    row = c.execute(
        "SELECT result FROM review_versions WHERE target_type = %s AND target_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (target_type, target_id),
    ).fetchone()
    return row["result"] if row else None


def _pick_summary(c: psycopg.Connection, revision_id: str) -> dict[str, Any] | None:
    """Latest approved summary whose *current* review has not rebutted it.

    Status is the review stage's own record (a human approval in the admin queue may leave no
    ``review_versions`` row at all), so a missing row is not a veto — a later "issues" verdict is.
    """
    rows = c.execute(
        "SELECT id, version, input_scope FROM summary_versions "
        "WHERE revision_id = %s AND status = ANY(%s) ORDER BY version DESC",
        (revision_id, list(SUMMARY_STATUSES)),
    ).fetchall()
    allowed = review_pass_results()
    for summary in rows:
        result = _latest_review_result(c, "summary", summary["id"])
        if result is not None and result not in allowed:
            continue
        return summary
    return None


COPY_WINDOW = 16  # chars of verbatim source text a summary may not reproduce (RIGHTS-02)


def _summary_copies_source(c: psycopg.Connection, summary_id: str, revision_id: str) -> bool:
    """True when the summary reproduces ≥ COPY_WINDOW consecutive characters of the source text.

    Summary-only publication promises an independently written summary; a model that quotes the
    original at length would leak restricted text through the TL;DR.
    """
    row = c.execute("SELECT data FROM summary_versions WHERE id = %s", (summary_id,)).fetchone()
    data = (row or {}).get("data") or {}
    parts = [str(data.get("title_en") or ""), str(data.get("thesis") or "")]
    parts += [str(x.get("text") or "") for x in data.get("tldr") or [] if isinstance(x, dict)]
    parts += [str(x) for x in data.get("caveats") or []]
    summary_text = "\n".join(" ".join(p.split()) for p in parts)
    if len(summary_text) < COPY_WINDOW:
        return False
    windows = {summary_text[i:i + COPY_WINDOW] for i in range(len(summary_text) - COPY_WINDOW + 1)}
    for seg in c.execute("SELECT text FROM source_segments WHERE revision_id = %s", (revision_id,)).fetchall():
        text = " ".join(str(seg["text"]).split())
        for i in range(len(text) - COPY_WINDOW + 1):
            if text[i:i + COPY_WINDOW] in windows:
                return True
    return False


def _latest_summary_scope(c: psycopg.Connection, revision_id: str) -> dict[str, Any] | None:
    return c.execute(
        "SELECT input_scope, status FROM summary_versions WHERE revision_id = %s "
        "ORDER BY version DESC LIMIT 1",
        (revision_id,),
    ).fetchone()


def _pick_translation(c: psycopg.Connection, revision_id: str, mode: str) -> dict[str, Any] | None:
    """Highest translation version for this revision that is itself approved (VER-06).

    Walks versions newest-first and returns the first whose status is approving **and** which has a
    passing ``review_versions`` row whose ``target_id`` is exactly that version, so a pending v2
    never inherits v1's approval and v1 may keep being displayed while v2 is unreviewed.
    """
    pass_results = review_pass_results()
    rows = c.execute(
        "SELECT id, version, scope, complete, status FROM translation_versions "
        "WHERE revision_id = %s AND status = ANY(%s) ORDER BY version DESC",
        (revision_id, list(TRANSLATION_STATUSES)),
    ).fetchall()
    for trn in rows:
        # The *current* verdict on this exact version must be a pass: a later "issues" review
        # revokes the earlier one (VER-06 — an approval never carries forward or survives a rebuttal).
        result = _latest_review_result(c, "translation", trn["id"])
        if result is None or result not in pass_results:
            continue
        # `full` display needs a complete translation; an excerpt may use an excerpt-scoped one.
        if mode == FULL and not trn["complete"]:
            continue
        if mode == EXCERPT and not (trn["complete"] or trn["scope"] == EXCERPT):
            continue
        return trn
    return None


def _pick_classification(c: psycopg.Connection, revision_id: str) -> dict[str, Any] | None:
    return c.execute(
        "SELECT id, forms, section, topics, relevant, spam, override FROM classifications "
        "WHERE revision_id = %s ORDER BY created_at DESC, id DESC LIMIT 1",
        (revision_id,),
    ).fetchone()


def _pick_score(c: psycopg.Connection, revision_id: str) -> dict[str, Any] | None:
    return c.execute(
        "SELECT id, score, rationale FROM article_scores WHERE revision_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (revision_id,),
    ).fetchone()


def evaluate(conn: psycopg.Connection | None, article_id: str) -> GateDecision:
    """Decide publishability and display mode for ``article_id`` (ARCHITECTURE §7).

    ``conn`` is used as given so the publisher can evaluate inside its own
    ``SELECT … FOR UPDATE`` transaction; pass ``None`` for a read-only standalone evaluation.
    """
    if conn is None:
        with db.conn() as c:
            return evaluate(c, article_id)
    return _evaluate(conn, article_id)


def _evaluate(c: psycopg.Connection, article_id: str) -> GateDecision:
    ctx = _load_context(c, article_id)
    if ctx is None:
        return GateDecision(publishable=False, code="missing", reason="Article not found",
                            article_id=article_id)

    # 1. Hard stops: withdrawn/blocked articles and sources whose rights were pulled.
    if ctx["status"] in ("withdrawn", "blocked"):
        return GateDecision(publishable=False, code=ctx["status"], article_id=article_id,
                            reason="This story is no longer published.")
    if not ctx["source_enabled"] and ctx["source_rights_mode"] == LINK_ONLY:
        # Disabled *and* reduced to metadata only: the permission behind the item is gone (RIGHTS-03).
        return GateDecision(publishable=False, code="rights_revoked", article_id=article_id,
                            reason="This source no longer allows republication.")

    revision = ctx["revision"]
    if revision is None:
        return GateDecision(publishable=False, code="no_content", article_id=article_id,
                            reason="No extracted content is available yet.")

    # 2. Rights ceiling: never higher than the revision decision, never higher than the source's
    #    current decision (a revocation must downgrade the live mode — AC-21).
    rights = _min_mode(revision["rights_mode"], ctx["source_rights_mode"])

    summary = _pick_summary(c, revision["id"]) if rights != LINK_ONLY else None
    latest_scope = _latest_summary_scope(c, revision["id"])
    title_only = revision["extraction_scope"] == "title_only" or (
        latest_scope is not None and latest_scope["input_scope"] == "title_only"
    )

    translation: dict[str, Any] | None = None
    if rights == LINK_ONLY:
        mode, reason = LINK_ONLY, "Link only: the source's terms allow metadata and a link."
    elif summary is None:
        # No passing summary: publish the metadata-only card (PIPE-04 says a metadata-only
        # publication is a mode, not a fake summary).
        mode = LINK_ONLY
        reason = ("No summary: only the title was available." if title_only
                  else "Summary pending review.")
    elif rights == SUMMARY_ONLY and _summary_copies_source(c, summary["id"], revision["id"]):
        # The summary quotes the original at length: publish the link card instead (RIGHTS-02).
        summary = None
        mode = LINK_ONLY
        reason = "Summary withheld: it quoted too much of the original text."
    elif rights == SUMMARY_ONLY:
        mode = SUMMARY_ONLY
        reason = "Summary only: the source's terms don't allow republishing the full text."
    else:  # rights excerpt|full with a passing summary → try to show text
        translation = _pick_translation(c, revision["id"], rights)
        if translation is not None:
            mode = rights
            reason = (
                "Full bilingual text: the source permits republishing and the translation passed review."
                if rights == FULL
                else "Excerpt: the source permits a limited excerpt and the translation passed review."
            )
        else:
            mode = SUMMARY_ONLY
            reason = "Translation not yet reviewed."

    # 6. Completeness policy (ADR 0005): a half-processed article is not publishable at all,
    #    rather than going out as a summary or link card.
    cause = _incomplete_cause(rights=rights, mode=mode, summary=summary, translation=translation,
                              scope=revision["extraction_scope"])

    classification = _pick_classification(c, revision["id"])
    score = _pick_score(c, revision["id"])

    # 7. Screening hold. Suppressed articles stay publishable (feed queries filter them out).
    decision = GateDecision(
        publishable=True,
        mode=mode,
        reason=reason,
        summary_id=summary["id"] if summary is not None else None,
        translation_id=translation["id"] if translation is not None else None,
        classification_id=classification["id"] if classification else None,
        score_id=score["id"] if score else None,
        article_id=article_id,
        revision_id=revision["id"],
        rights_mode=rights,
        title_only=title_only,
        incomplete_cause=cause,
    )
    if cause is not None:
        # Deliberately not a `hold`: that is an editorial marker (review_required). This is work in
        # progress, held back quietly — snapshot.py withdraws a live snapshot instead.
        decision.publishable = False
        decision.code = INCOMPLETE
        decision.reason = INCOMPLETE_REASON
        attempts = _rejected_attempts(c, revision["id"], cause)
        if cause == CAUSE_TEXT:
            decision.final_code = EXCERPT_ONLY
            decision.reason = EXCERPT_ONLY_REASON
        elif attempts:
            decision.review_exhausted = True
            decision.final_code = REVIEW_FAILED
            decision.reason = f"The {cause} did not pass review after {attempts} attempts."

    if classification is not None and not ctx["pinned"]:
        relevant, spam = _effective_relevance(classification)
        if spam or not relevant:
            decision.publishable = False
            decision.hold = True
            decision.hold_reason = REASON_SPAM
            decision.code = REASON_SPAM
            decision.reason = "Screened out as spam or off-topic; kept for editors only."
    return decision


def _rejected_attempts(c: psycopg.Connection, revision_id: str, cause: str) -> int:
    """How many versions failed review, when that used up ``[review].max_revision_attempts``; else 0.

    Only the summary and translation causes can run out: rights are a ceiling, not an attempt.
    """
    table = {CAUSE_SUMMARY: "summary_versions", CAUSE_TRANSLATION: "translation_versions"}.get(cause)
    if table is None:
        return 0
    rows = c.execute(
        f"SELECT status FROM {table} WHERE revision_id = %s AND status <> 'superseded'",
        (revision_id,),
    ).fetchall()
    limit = int((pipeline_config().get("review") or {}).get("max_revision_attempts", 2))
    rejected = sum(1 for r in rows if r["status"] in REJECTED_STATUSES)
    if rows and rejected == len(rows) and rejected >= limit:
        return rejected
    return 0


def _incomplete_cause(*, rights: str, mode: str, summary: dict[str, Any] | None,
                      translation: dict[str, Any] | None, scope: str | None = None) -> str | None:
    """Which completeness requirement the article still fails, or None when it may go out.

    ``summary`` and ``translation`` are the artifacts the gate would display: they are only ever
    non-None when their own review passed (VER-05/06), and a ``full`` translation row is only
    picked when it is ``complete`` — so no extra version digging happens here. A same-model review
    counts: VER-03 requires disclosing the missing independence, not withholding the story.
    """
    if requires_full_translation() and rights != FULL:
        # Rights stay a ceiling: below `full` the article can never satisfy this policy, whatever
        # its summary or translation does — that is the deepest reason, so it is reported first.
        return CAUSE_RIGHTS
    if requires_full_translation() and scope in EXCERPT_SCOPES:
        # A complete translation of a teaser is not the article (D-036): kexue.fm's feed openings.
        return CAUSE_TEXT
    if requires_summary() and summary is None:
        return CAUSE_SUMMARY
    if requires_full_translation() and (mode != FULL or translation is None):
        return CAUSE_TRANSLATION
    return None


def _effective_relevance(classification: dict[str, Any]) -> tuple[bool, bool]:
    """(relevant, spam) after the editor override, which wins over the model verdict."""
    relevant = True if classification["relevant"] is None else bool(classification["relevant"])
    spam = bool(classification["spam"])
    override = classification.get("override") or {}
    if isinstance(override, dict):
        if "relevant" in override:
            relevant = bool(override["relevant"])
        if "spam" in override:
            spam = bool(override["spam"])
    return relevant, spam
