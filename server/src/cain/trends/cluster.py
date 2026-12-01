"""Deterministic trend clustering (TREND-03/04, spec §6.3/§6.4 step 1).

No embeddings: evidence articles are grouped by normalised *event subject* keys (model version
numbers are significant, so ``Qwen3`` ≠ ``Qwen3.5``), entity surfaces of kind model/organization/
project, and topic tags. Clusters and memberships are persisted, so later windows, the public API
(provenance) and editor overrides see the same stable ids; matching reads the stored rows, so
running the job twice on unchanged data is a no-op.

Editorial decisions are honoured, never overwritten (TREND-03): clusters whose status is
``merged``/``split``/``retired`` neither receive new members nor get modified, and a membership
whose relation is ``excluded`` stays out of the evidence. Syndicated/near-duplicate copies do join
their cluster (they are *mentions*, TREND-04) but never count as an independent group and never
found a cluster of their own. A rediscovered old essay becomes a ``renewed_discussion`` trend only
when at least two fresh independent articles discuss the same thing; otherwise it is excluded
instead of pretending to be new activity (§6.4 step 4).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from cain import ids

__all__ = [
    "DISCUSSION_FORMS",
    "ENTITY_KINDS",
    "EVENT_MODALITIES",
    "PRIMARY_RELATIONSHIPS",
    "RELEASE_ENTITY_KINDS",
    "assign",
    "assign_detailed",
    "entity_keys",
    "fetch_evidence",
    "normalize_subject",
    "single_release_only",
    "syndicated_article_ids",
]

#: entity kinds that participate in clustering (people are deliberately excluded)
ENTITY_KINDS = ("model", "organization", "project")
#: of those, the kinds that name a *product release* (an organization names a lab, not a launch)
RELEASE_ENTITY_KINDS = ("model", "project")
#: modalities that may establish that something actually happened (hypothetical may not)
EVENT_MODALITIES = ("reported", "announced")
#: relationships that make a lab's own post a primary announcement
PRIMARY_RELATIONSHIPS = ("institutional", "firsthand", "original_reporting")
#: classification forms that turn coverage into a discussion
DISCUSSION_FORMS = frozenset({"opinion", "interview"})

FRESH_S = timedelta(days=7)  # "fresh" article / discussion
OLD_EVENT_S = timedelta(days=30)  # "the event itself is old" (rediscovered essay)
RENEWED_MIN_INDEPENDENT = 2

_KEEP_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff._/-]+")
_EVENT_WORDS = {
    "model_release": "release",
    "funding": "funding",
    "paper": "paper",
    "policy": "policy",
    "interview": "interview",
    "debate": "debate",
    "other": "development",
}


# ───────────────────────────── key normalisation ─────────────────────────────


def normalize_subject(surface: str) -> str:
    """Lowercase and strip punctuation, keeping version numbers and CJK characters.

    ``'Qwen3.5 发布!'`` → ``'qwen3.5 发布'`` while ``'Qwen3'`` → ``'qwen3'``: a different key, so
    separate releases of the same family stay separate clusters (TREND-03).
    """
    text = unicodedata.normalize("NFKC", surface or "").lower()
    text = _KEEP_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def entity_keys(data: dict[str, Any] | None) -> list[str]:
    """``<kind>:<normalised surface>`` keys for model/organization/project entities."""
    keys: list[str] = []
    for ent in (data or {}).get("entities") or []:
        kind = str(ent.get("kind") or "")
        if kind not in ENTITY_KINDS:
            continue
        surface = normalize_subject(str(ent.get("surface") or ""))
        key = f"{kind}:{surface}"
        if surface and key not in keys:
            keys.append(key)
    return keys


def event_subject_keys(data: dict[str, Any] | None) -> list[tuple[str, str]]:
    """(normalised subject, event kind) pairs from the summary's event candidates."""
    out: list[tuple[str, str]] = []
    for ev in (data or {}).get("event_candidates") or []:
        subject = normalize_subject(str(ev.get("subject") or ""))
        kind = str(ev.get("kind") or "other")
        if subject and (subject, kind) not in out:
            out.append((subject, kind))
    return out


def topics_of(data: dict[str, Any] | None) -> list[str]:
    return [str(t).strip().lower() for t in (data or {}).get("topics") or [] if str(t).strip()]


def _release_keys(row: dict[str, Any]) -> set[str]:
    """The model/project entity keys one evidence article names (organisations do not count)."""
    return {k for k in row.get("entity_keys") or [] if k.partition(":")[0] in RELEASE_ENTITY_KINDS}


def _topics(row: dict[str, Any]) -> set[str]:
    return {str(t).strip().lower() for t in row.get("topics") or [] if str(t).strip()}


def single_release_only(rows: list[dict[str, Any]]) -> bool:
    """True when a window's articles share nothing but one named product release (D-034).

    The trending rail is meant for *themes*; a single launch repeated by several sources belongs in
    its section column. Rule chosen: drop the cluster only when **every** article in the window
    names one and the same model/product entity (exactly one shared ``model:``/``project:`` key)
    **and** the articles share no topic tag at all. The shared topic is the theme signal — sources
    that all tag ``open_weights``, ``inference`` or ``research`` are converging on a subject, not
    merely reposting a release, so such a cluster stays. A cluster whose members name no product
    entity (coverage of an un-named development, discussion threads) is kept too: it cannot be
    shown to be one launch, and dropping it would hide real themes. Volume alone never rescues a
    cluster: syndicated copies are already excluded from ``members`` and the two-source floor in
    :func:`cain.trends.score.qualifies` removes the lone lab post with its copies.
    """
    rows = [row for row in rows if row]
    if len(rows) < 2:
        return False  # nothing to compare; the thresholds decide these
    shared_entities = _release_keys(rows[0])
    shared_topics = _topics(rows[0])
    for row in rows[1:]:
        shared_entities &= _release_keys(row)
        shared_topics &= _topics(row)
        if not shared_entities:
            return False
    return len(shared_entities) == 1 and not shared_topics


def has_event_candidate(data: dict[str, Any] | None) -> bool:
    """True when a non-rumour reported/announced candidate justifies an event cluster."""
    return any(ev.get("modality") in EVENT_MODALITIES for ev in (data or {}).get("event_candidates") or [])


def rumor_only(data: dict[str, Any] | None) -> bool:
    cands = (data or {}).get("event_candidates") or []
    return bool(cands) and all(ev.get("modality") == "rumored" for ev in cands)


def event_label(subject: str, kind: str) -> str:
    word = _EVENT_WORDS.get(kind, "development")
    return f"{subject} ({word})"


# ───────────────────────────── evidence ─────────────────────────────

_EVIDENCE_SQL = """
    SELECT a.id AS article_id, a.source_id, a.published_at, a.discovered_at, a.is_archival,
           s.name AS source_name, s.source_type, s.affiliation,
           ps.id AS snapshot_id, ps.mode AS snapshot_mode, ps.summary_id,
           sv.title_en, sv.data AS summary_data,
           COALESCE(cl.source_relationship, 'unknown') AS source_relationship,
           COALESCE(cl.forms, '{{}}') AS forms
    FROM articles a
    JOIN publication_snapshots ps
      ON ps.id = a.current_snapshot_id AND ps.withdrawn_at IS NULL
    JOIN sources s ON s.id = a.source_id
    JOIN summary_versions sv ON sv.id = ps.summary_id
     AND sv.status IN ('passed', 'passed_minor')
    LEFT JOIN classifications cl ON cl.id = ps.classification_id
    WHERE a.status NOT IN ('withdrawn', 'blocked')
      AND (coalesce(a.published_at, a.discovered_at) >= now() - make_interval(hours => %(window)s)
           OR a.discovered_at >= now() - make_interval(hours => %(window)s))
    ORDER BY coalesce(a.published_at, a.discovered_at) DESC, a.id
"""


def syndicated_article_ids(conn: psycopg.Connection, article_ids: list[str]) -> set[str]:
    """Articles that are copies: ``duplicate_of`` set, or a syndicated/near-duplicate link."""
    if not article_ids:
        return set()
    found: set[str] = set()
    for row in conn.execute(
        "SELECT id FROM articles WHERE id = ANY(%s) AND duplicate_of IS NOT NULL", (article_ids,)
    ):
        found.add(row["id"])
    # from_article is the newer item that points at an earlier original (see pipeline/extract.py),
    # so the *copy* side is from_article — the original must stay independent evidence.
    for row in conn.execute(
        """
        SELECT from_article FROM article_relations
        WHERE relation IN ('syndicated', 'near_duplicate') AND from_article = ANY(%s)
        """,
        (article_ids,),
    ):
        found.add(row["from_article"])
    return found


def fetch_evidence(conn: psycopg.Connection, window_hours: int) -> list[dict[str, Any]]:
    """Eligible published evidence for the window (TREND-01/07, SUM-05).

    Evidence = an article whose *current, non-withdrawn* publication snapshot points at a summary
    that passed review. Time is the source publication time; items with no stated date fall back to
    discovery time (and score freshness 0, see :func:`cain.trends.score.score_cluster`). Items
    published long ago but *discovered* inside the window are loaded too — the caller decides
    whether that is renewed discussion or noise.
    """
    rows = conn.execute(_EVIDENCE_SQL, {"window": int(window_hours)}).fetchall()
    if not rows:
        return []
    copies = syndicated_article_ids(conn, [r["article_id"] for r in rows])
    evidence: list[dict[str, Any]] = []
    for row in rows:
        data = row["summary_data"] or {}
        evidence.append(
            {
                "article_id": row["article_id"],
                "source_id": row["source_id"],
                "source_name": row["source_name"],
                "source_type": row["source_type"],
                "affiliation": row["affiliation"],
                "independent_group": row["affiliation"] or f"source:{row['source_id']}",
                "snapshot_id": row["snapshot_id"],
                "mode": row["snapshot_mode"],
                "summary_id": row["summary_id"],
                "title_en": row["title_en"],
                "data": data,
                "relationship": row["source_relationship"],
                "forms": list(row["forms"] or []),
                "is_syndicated": row["article_id"] in copies,
                "published_at": row["published_at"],
                "discovered_at": row["discovered_at"],
                "is_archival": bool(row["is_archival"]),
                "has_date": row["published_at"] is not None,
                "effective_at": row["published_at"] or row["discovered_at"],
                "entity_keys": entity_keys(data),
                "event_subjects": event_subject_keys(data),
                "topics": topics_of(data),
                "primary_topic": (topics_of(data) or [""])[0],
                "is_event": has_event_candidate(data),
                "is_rumor": rumor_only(data),
            }
        )
    return evidence


# ───────────────────────────── cluster state ─────────────────────────────


def _new_state(record: dict[str, Any]) -> dict[str, Any]:
    """Cluster state hydrated from an ``event_clusters`` row."""
    key_terms = list(record["key_terms"] or [])
    return {
        "id": record["id"],
        "kind": record["kind"],
        "label": record["label_en"],
        "key_terms": key_terms,
        "entity_terms": {t for t in key_terms if ":" in t},
        "event_subject": "",
        "event_kind": "",
        # a cluster founded on a topic tag is permanently matched by that tag; the first stored
        # key term records how the cluster was born, even if later coverage makes it a discussion
        "topic_key": (key_terms[0] if key_terms and "|" not in key_terms[0] and ":" not in key_terms[0] else ""),
        "status": record["status"],
        "confirmation": record["confirmation"],
        "members": [],  # independent evidence rows (this run)
        "mentions": [],  # every non-excluded evidence row (this run)
        "new": False,
        "renewed_discussion": False,
        "stale_discovery": False,
    }


def _subject_terms(key_terms: list[str]) -> list[tuple[str, str]]:
    """Stored ``<event kind>|<subject>`` keys of a cluster."""
    out = []
    for term in key_terms:
        if "|" in term:
            kind, _, subject = term.partition("|")
            out.append((subject, kind))
    return out


def _cluster_subject(state: dict[str, Any]) -> tuple[str, str]:
    if state["event_subject"]:
        return state["event_subject"], state["event_kind"]
    terms = _subject_terms(state["key_terms"])
    if terms:
        state["event_subject"], state["event_kind"] = terms[0]
    return state["event_subject"], state["event_kind"]


class Clusterer:
    """One window's clustering pass over persisted cluster state."""

    def __init__(self, conn: psycopg.Connection, now: datetime) -> None:
        self.conn = conn
        self.now = now
        self.clusters: dict[str, dict[str, Any]] = {}
        self.by_topic: dict[str, dict[str, Any]] = {}
        self.by_subject: dict[tuple[str, str], dict[str, Any]] = {}
        self.article_cluster: dict[str, str] = {}

    # -- persistence -----------------------------------------------------------

    def _load(self, cluster_id: str) -> dict[str, Any] | None:
        cached = self.clusters.get(cluster_id)
        if cached is not None:
            return cached
        record = self.conn.execute(
            "SELECT id, kind, label_en, key_terms, status, confirmation FROM event_clusters WHERE id = %s",
            (cluster_id,),
        ).fetchone()
        if record is None:
            return None
        state = _new_state(record)
        subject, kind = _cluster_subject(state)
        self.clusters[cluster_id] = state
        if state["status"] == "active":
            if subject:
                self.by_subject.setdefault((subject, kind), state)
            if state["topic_key"]:
                self.by_topic.setdefault(state["topic_key"], state)
        return state

    def _create(self, row: dict[str, Any]) -> dict[str, Any]:
        subject, kind = (row["event_subjects"] or [("", "")])[0]
        cluster_id = ids.new_id("clu")
        if row["is_event"] and subject:
            kind_row, label = "event", event_label(subject, kind)
            key_terms = [f"{kind}|{subject}", *row["entity_keys"], *row["topics"]]
        else:
            kind_row, label = "topic", row["primary_topic"].replace("_", " ").capitalize()
            key_terms = [row["primary_topic"], *row["entity_keys"]]
        self.conn.execute(
            """
            INSERT INTO event_clusters (id, kind, label_en, key_terms, status, confirmation, created_at)
            VALUES (%s, %s, %s, %s, 'active', 'unknown', %s)
            """,
            (cluster_id, kind_row, label, key_terms, self.now),
        )
        state = _new_state({"id": cluster_id, "kind": kind_row, "label_en": label,
                            "key_terms": key_terms, "status": "active", "confirmation": "unknown"})
        state["new"] = True
        state["event_subject"], state["event_kind"] = (subject, kind) if kind_row == "event" else ("", "")
        self.clusters[cluster_id] = state
        if kind_row == "event":
            self.by_subject.setdefault((subject, kind), state)
        else:
            self.by_topic.setdefault(state["topic_key"], state)
        return state

    def _add_term(self, state: dict[str, Any], term: str) -> None:
        """Record a matching key on the cluster so a later window recognises it again."""
        if not term or term in state["key_terms"]:
            return
        state["key_terms"].append(term)
        if ":" in term:
            state["entity_terms"].add(term)
        self.conn.execute(
            "UPDATE event_clusters SET key_terms = key_terms || %s::text[] WHERE id = %s",
            ([term], state["id"]),
        )

    def attach(self, state: dict[str, Any], row: dict[str, Any]) -> None:
        """Record (and persist) one membership; syndicated copies are mentions, never groups."""
        relation = "syndicated_copy" if row["is_syndicated"] else "member"
        evidence = {
            "snapshot_id": row["snapshot_id"],
            "effective_at": row["effective_at"].isoformat() if row["effective_at"] else None,
            "has_date": row["has_date"],
            "is_archival": row["is_archival"],
            "entity_keys": row["entity_keys"],
            "event_subjects": [[s, k] for s, k in row["event_subjects"]],
            "modality": "rumored" if row["is_rumor"] else ("event" if row["is_event"] else "none"),
        }
        self.conn.execute(
            """
            INSERT INTO cluster_memberships
                (cluster_id, article_id, summary_id, independent_group, relation, evidence)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (cluster_id, article_id) DO NOTHING
            """,
            (state["id"], row["article_id"], row["summary_id"], row["independent_group"], relation,
             Jsonb(evidence)),
        )
        self.article_cluster[row["article_id"]] = state["id"]
        state["mentions"].append(row)
        if relation == "member":
            state["members"].append(row)
        subject, kind = (row["event_subjects"] or [("", "")])[0]
        if subject:
            self.by_subject.setdefault((subject, kind), state)
        if state["topic_key"] and row["primary_topic"] == state["topic_key"]:
            self.by_topic.setdefault(state["topic_key"], state)
        for term in [*row["entity_keys"], *row["topics"], *event_terms(row["event_subjects"])]:
            self._add_term(state, term)
        if row["is_event"] and not state["event_subject"] and subject:
            state["event_subject"], state["event_kind"] = subject, kind
        if not state["label"]:
            state["label"] = event_label(subject, kind) if subject else row["primary_topic"]

    # -- matching --------------------------------------------------------------

    def _find_target(self, row: dict[str, Any]) -> dict[str, Any] | None:
        subject, kind = (row["event_subjects"] or [("", "")])[0]
        if subject:  # 1. same normalised event subject with the same event kind
            for (c_subject, c_kind), state in self.by_subject.items():
                if state["status"] != "active":
                    continue
                if c_subject == subject and (not c_kind or not kind or c_kind == kind):
                    return state
        if row["is_syndicated"]:
            return None  # a copy follows its original; it never founds a cluster
        if row["primary_topic"]:  # 2. topic clusters are keyed by their primary topic
            state = self.by_topic.get(row["primary_topic"])
            if state is not None and state["status"] == "active":
                return state
        if row["entity_keys"]:  # 3. ≥2 shared entity keys (never across different event subjects)
            shared = set(row["entity_keys"])
            best: tuple[int, dict[str, Any]] | None = None
            for state in self.clusters.values():
                if state["status"] != "active":
                    continue
                c_subject, _ = _cluster_subject(state)
                # two different named events never merge, even when they share entities
                # (that is what keeps Qwen3 and Qwen3.5 apart); an undated discussion with no
                # event candidate of its own may still join an event cluster on shared entities
                if c_subject and subject and c_subject != subject:
                    continue
                overlap = shared.intersection(state["entity_terms"])
                if len(overlap) >= 2 and (best is None or len(overlap) > best[0]):
                    best = (len(overlap), state)
            if best is not None:
                return best[1]
        return None

    def run(self, evidence: list[dict[str, Any]]) -> list[str]:
        # existing memberships first: honour editor decisions and keep ids stable
        existing = self.conn.execute(
            """
            SELECT cm.article_id, cm.cluster_id, cm.relation, ec.status, ec.merged_into
            FROM cluster_memberships cm
            JOIN event_clusters ec ON ec.id = cm.cluster_id
            WHERE cm.article_id = ANY(%s)
            ORDER BY cm.article_id, (ec.status = 'active') DESC, ec.created_at, cm.cluster_id
            """,
            ([row["article_id"] for row in evidence],),
        ).fetchall() if evidence else []
        by_article = {row["article_id"]: row for row in existing}

        for row in evidence:  # pass 1: hydrate state for already-clustered articles
            member = by_article.get(row["article_id"])
            if member is None:
                continue
            state = self._load(member["cluster_id"])
            if member["relation"] == "excluded":
                # an editor took it out of evidence: honour that, but keep the cluster known so
                # its remaining coverage is not re-invented as a brand-new cluster
                self.article_cluster[row["article_id"]] = member["cluster_id"]
                continue
            if state is None:
                by_article.pop(row["article_id"], None)
                continue
            if state["status"] != "active":
                # merged/split/retired clusters are never modified (TREND-03). A merged article
                # belongs to the surviving cluster; anything else is re-clustered from scratch.
                survivor = (
                    self._load(member["merged_into"])
                    if member["status"] == "merged" and member["merged_into"] else None
                )
                if survivor is None or survivor["status"] != "active":
                    by_article.pop(row["article_id"], None)
                    continue
                state = survivor
            self.attach(state, row)

        touched: list[str] = []
        for row in evidence:  # pass 2: cluster whatever is still unassigned
            if row["article_id"] in self.article_cluster:
                continue
            state = self._find_target(row)
            if state is None:
                if not (row["is_event"] or row["primary_topic"]):
                    continue  # hypothetical-only with no topic tag: nothing explainable to cluster
                state = self._create(row)
            self.attach(state, row)

        for state in self.clusters.values():
            if not state["mentions"]:
                continue  # no evidence this window (only carried an excluded membership)
            self._finalize(state)
            touched.append(state["id"])
        return touched

    # -- derived facts ---------------------------------------------------------

    def _member_history(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """Every non-excluded member of the cluster as stored (older windows included)."""
        return self.conn.execute(
            """
            SELECT a.published_at, a.discovered_at, s.affiliation, s.id AS source_id,
                   s.source_type, sv.data AS summary_data,
                   COALESCE(cl.source_relationship, 'unknown') AS relationship
            FROM cluster_memberships cm
            JOIN articles a ON a.id = cm.article_id
            JOIN sources s ON s.id = a.source_id
            LEFT JOIN summary_versions sv ON sv.id = cm.summary_id
            LEFT JOIN publication_snapshots ps ON ps.id = a.current_snapshot_id
            LEFT JOIN classifications cl ON cl.id = ps.classification_id
            WHERE cm.cluster_id = %s AND cm.relation <> 'excluded'
            """,
            (state["id"],),
        ).fetchall()

    def _finalize(self, state: dict[str, Any]) -> None:
        history = self._member_history(state)
        rows = [
            {
                "relationship": h["relationship"],
                "source_type": h["source_type"],
                "data": h["summary_data"] or {},
                "independent_group": h["affiliation"] or f"source:{h['source_id']}",
                "forms": [],
            }
            for h in history
        ]
        groups = {r["independent_group"] for r in rows}
        primary = any(
            r["source_type"] == "lab" and r["relationship"] in PRIMARY_RELATIONSHIPS for r in rows
        )
        rumored = bool(rows) and all(rumor_only(r["data"]) for r in rows if r["data"]) and any(
            r["data"] for r in rows
        )
        if rumored:
            confirmation = "rumor"  # never launder a rumour into confirmed coverage (TREND-05)
        elif primary:
            confirmation = "primary_announcement"
        elif len(groups) >= 2:
            confirmation = "independently_reported"
        else:
            confirmation = "unknown"

        forms = [form for row in state["mentions"] for form in row["forms"]]
        discussion = sum(1 for f in forms if f in DISCUSSION_FORMS)
        if forms and discussion * 2 > len(forms):
            kind = "discussion"
        else:
            kind = "event" if _cluster_subject(state)[0] else "topic"

        state["confirmation"] = confirmation
        state["kind"] = kind
        state["independent_groups"] = {row["independent_group"] for row in state["members"]}
        state["has_primary"] = primary
        state["rumor_only"] = rumored
        state["total_mentions"] = len(state["mentions"])
        state["renewed_discussion"], state["stale_discovery"] = self._rediscovery(state, history)
        self.conn.execute(
            "UPDATE event_clusters SET kind = %s, confirmation = %s WHERE id = %s",
            (kind, confirmation, state["id"]),
        )

    def _rediscovery(
        self, state: dict[str, Any], history: list[dict[str, Any]]
    ) -> tuple[bool, bool]:
        """(renewed_discussion, stale_discovery) for an old event found again (§6.4 step 4).

        The cluster's own record is old (its earliest article was published more than 30 days
        ago) and it surfaced because something was *discovered* very recently. It only earns the
        ``renewed_discussion`` label when at least two independent groups published fresh
        coverage inside the last 7 days; a lone rediscovered essay is flagged stale_discovery and
        kept out of the trending block instead of masquerading as news.
        """
        dated = [h for h in history if h["published_at"] is not None]
        if not dated or len(dated) != len(history):
            return False, False
        oldest = min(h["published_at"] for h in dated)
        if oldest >= self.now - OLD_EVENT_S:
            return False, False  # the event itself is recent: ordinary coverage
        if not any(h["discovered_at"] >= self.now - FRESH_S for h in history):
            return False, False
        fresh_groups = {
            h["affiliation"] or f"source:{h['source_id']}"
            for h in dated
            if h["published_at"] >= self.now - FRESH_S
        }
        if len(fresh_groups) >= RENEWED_MIN_INDEPENDENT:
            return True, False
        return False, True  # no fresh independent discussion: not a trend


def event_terms(event_subjects: list[tuple[str, str]]) -> list[str]:
    return [f"{kind}|{subject}" for subject, kind in event_subjects]


def assign_detailed(
    conn: psycopg.Connection, window_hours: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """Cluster the window's evidence; returns cluster states for scoring."""
    moment = now or datetime.now(UTC)
    evidence = fetch_evidence(conn, window_hours)
    clusterer = Clusterer(conn, moment)
    cluster_ids = clusterer.run(evidence)
    states = [c for c in clusterer.clusters.values() if c["id"] in cluster_ids]
    return {"cluster_ids": cluster_ids, "clusters": states, "evidence": evidence, "now": moment}


def assign(conn: psycopg.Connection, window_hours: int) -> list[str]:
    """Cluster the window's evidence into ``event_clusters``; returns the touched cluster ids."""
    return assign_detailed(conn, window_hours)["cluster_ids"]
