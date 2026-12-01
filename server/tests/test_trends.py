"""Trends: clustering, independence, scoring, snapshots, and the three cadence jobs.

Covers TREND-01..07 (§6.3/§6.4), AC-11, AC-12, PIPE-08 and the VOC-04 job wiring.
DB + fake provider only (no network); every fixture article is obviously synthetic
(Example Lab / Example Wire / 示例科技, dates relative to now, text marked sample).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from cain import db
from cain.db import Jsonb
from cain.glossary import seed
from cain.ids import new_id
from cain.jobs import queue, runner
from cain.jobs.queue import Job
from cain.providers.base import TransientProviderError
from cain.trends import cluster as clustering
from cain.trends import score as scoring
from cain.trends import snapshot as snapshots
from cain.trends.cluster import assign, assign_detailed, normalize_subject

# ───────────────────────────── fixtures ─────────────────────────────


@pytest.fixture(autouse=True)
def _stage_handlers():
    """Import the cadence stage modules so their @register decorators run."""
    from cain.pipeline import registry

    registry.load_all()


@pytest.fixture(autouse=True)
def _fresh_fake():
    fake = _router().fake_provider()
    fake.reset()
    yield fake
    fake.reset()


def _router():
    from cain.providers import router

    return router


def _ago(**kw: float) -> datetime:
    return datetime.now(UTC) - timedelta(**kw)


def add_source(
    sid: str,
    *,
    name: str = "Example Source",
    source_type: str = "independent_blog",
    affiliation: str | None = None,
    rights_mode: str = "summary_only",
    poll_interval_s: int = 3600,
    last_success: datetime | None = ...,  # type: ignore[assignment]
    enabled: bool = True,
) -> str:
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO sources (id, name, homepage, source_type, affiliation, adapter, enabled,
                                 rights_mode, poll_interval_s, last_success_at)
            VALUES (%s, %s, %s, %s, %s, 'rss', %s, %s, %s, %s)
            """,
            (sid, name, f"https://{sid}.example.test", source_type, affiliation, enabled,
             rights_mode, poll_interval_s, _ago(hours=1) if last_success is ... else last_success),
        )
    return sid


def summary_data(
    *,
    title: str = "A synthetic release note",
    subjects: tuple[tuple[str, str], ...] = (("Example Model 1.0 release", "model_release"),),
    modalities: tuple[str, ...] = ("reported",),
    models: tuple[str, ...] = ("Example Model 1.0",),
    orgs: tuple[str, ...] = (),
    topics: tuple[str, ...] = ("models_research",),
    tldr: str = "Sample claim: the synthetic model was released (fixture text).",
) -> dict[str, Any]:
    return {
        "title_en": title,
        "input_scope": "full_text",
        "tldr": [{"text": tldr, "claim_type": "reported_fact", "speaker": None,
                  "segment_ids": ["s1"]}],
        "thesis": None,
        "caveats": [],
        "entities": [{"surface": m, "kind": "model", "role": "subject"} for m in models]
        + [{"surface": o, "kind": "organization", "role": "mentioned"} for o in orgs],
        "topics": list(topics),
        "event_candidates": [
            {"kind": kind, "subject": subject, "event_date": None, "modality": modality,
             "segment_ids": ["s1"]}
            for (subject, kind), modality in zip(subjects, modalities, strict=False)
        ],
    }


def publish_article(
    source: str,
    *,
    data: dict[str, Any] | None = None,
    title: str = "示例发布说明 (synthetic)",
    published: datetime | None = ...,  # type: ignore[assignment]
    discovered: datetime | None = None,
    is_archival: bool = False,
    duplicate_of: str | None = None,
    syndicated_to: str | None = None,
    relationship: str | None = None,
    forms: tuple[str, ...] = ("news",),
    summary_status: str = "passed",
    status: str = "published",
    mode: str = "summary_only",
) -> str:
    """Insert source→article→revision→classification→summary→snapshot in one go."""
    published = _ago(hours=2) if published is ... else published
    data = summary_data() if data is None else data
    art_id, rev_id, sum_id, cls_id, snap_id = (
        new_id(p) for p in ("art", "rev", "sum", "cls", "pub")
    )
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,
                                  published_at, discovered_at, is_archival, status, duplicate_of)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (art_id, source, f"https://{source}.example.test/{art_id}", new_id("fp"), title,
             published, discovered or datetime.now(UTC), is_archival, status, duplicate_of),
        )
        c.execute(
            """
            INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,
                                           extraction_scope, parser_version, rights_mode)
            VALUES (%s, %s, 1, %s, %s, 'full_text', 'fixture', 'summary_only')
            """,
            (rev_id, art_id, new_id("h"), title),
        )
        if relationship is not None:
            c.execute(
                "INSERT INTO classifications (id, revision_id, forms, source_relationship) "
                "VALUES (%s, %s, %s, %s)",
                (cls_id, rev_id, list(forms), relationship),
            )
        else:
            c.execute("INSERT INTO classifications (id, revision_id, forms) VALUES (%s, %s, %s)",
                      (cls_id, rev_id, list(forms)))
        c.execute(
            """
            INSERT INTO summary_versions (id, revision_id, run_id, version, input_scope, title_en,
                                          data, status)
            VALUES (%s, %s, %s, 1, 'full_text', %s, %s, %s)
            """,
            (sum_id, rev_id, _fake_run(c), data["title_en"], Jsonb(data), summary_status),
        )
        c.execute(
            """
            INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,
                                               summary_id, classification_id, public_doc, search_text)
            VALUES (%s, %s, %s, %s, 'fixture', %s, %s, %s, %s)
            """,
            (snap_id, art_id, rev_id, mode, sum_id, cls_id,
             Jsonb({"id": art_id, "title_en": data["title_en"],
                    "source": {"id": source, "name": source, "homepage": "https://example.test",
                               "name_zh": None, "source_type": "independent_blog"},
                    "published_at": published.isoformat().replace("+00:00", "Z"),
                    # StoryCard.discovered_at is required: /api/home cannot project a card without it
                    # (D-034 theme tests read the home trending block).
                    "discovered_at": (discovered or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
                    "mode": mode}),
             title),
        )
        c.execute("UPDATE articles SET current_snapshot_id = %s WHERE id = %s", (snap_id, art_id))
        if syndicated_to is not None:
            c.execute(
                "INSERT INTO article_relations (id, from_article, to_article, relation) "
                "VALUES (%s, %s, %s, 'syndicated')",
                (new_id("rel"), art_id, syndicated_to),
            )
    return art_id


def _fake_run(c: Any) -> str:
    run_id = new_id("run")
    c.execute(
        """
        INSERT INTO processing_runs (id, stage, provider, requested_model, started_at, completed_at,
                                     outcome)
        VALUES (%s, 'summarize', 'fake', 'fake/model', now(), now(), 'ok')
        """,
        (run_id,),
    )
    return run_id


def _cluster_of(article_id: str) -> str | None:
    """The active cluster an article currently belongs to (editor-locked ones are excluded)."""
    with db.conn() as c:
        row = c.execute(
            """
            SELECT cm.cluster_id FROM cluster_memberships cm
            JOIN event_clusters ec ON ec.id = cm.cluster_id AND ec.status = 'active'
            WHERE cm.article_id = %s ORDER BY cm.cluster_id
            """,
            (article_id,),
        ).fetchone()
    return row["cluster_id"] if row else None


def _membership(cluster_id: str, article_id: str) -> dict[str, Any] | None:
    with db.conn() as c:
        return c.execute(
            "SELECT * FROM cluster_memberships WHERE cluster_id = %s AND article_id = %s",
            (cluster_id, article_id),
        ).fetchone()


def _cluster_row(cluster_id: str) -> dict[str, Any]:
    with db.conn() as c:
        row = c.execute("SELECT * FROM event_clusters WHERE id = %s", (cluster_id,)).fetchone()
    assert row is not None, f"cluster {cluster_id} disappeared"
    return row


def _snapshot_row(snapshot_id: str) -> dict[str, Any]:
    with db.conn() as c:
        return c.execute("SELECT * FROM trend_snapshots WHERE id = %s", (snapshot_id,)).fetchone()


def _items(snapshot_id: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return c.execute(
            "SELECT * FROM trend_items WHERE snapshot_id = %s ORDER BY rank", (snapshot_id,)
        ).fetchall()


def _state(key: str) -> dict[str, Any] | None:
    with db.conn() as c:
        row = c.execute("SELECT value FROM kv_state WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else None


def _job(kind: str, payload: dict[str, Any]) -> Job:
    with db.conn() as c:
        row = c.execute(
            "SELECT id, kind, payload, resource, priority, attempts, max_attempts, idempotency_key, "
            "lease_owner FROM jobs WHERE kind = %s ORDER BY id DESC LIMIT 1",
            (kind,),
        ).fetchone()
    if row is None:
        return Job(id=0, kind=kind, payload=payload, resource=None, priority=50, attempts=1,
                   max_attempts=5, idempotency_key=f"{kind}:inline", lease_owner="test")
    return Job(
        id=row["id"], kind=row["kind"], payload=row["payload"], resource=row["resource"],
        priority=row["priority"], attempts=row["attempts"], max_attempts=row["max_attempts"],
        idempotency_key=row["idempotency_key"], lease_owner=row["lease_owner"],
    )


def add_coverage(data: dict[str, Any], *, count: int = 2, prefix: str = "src-cov",
                 name: str = "Example Coverage") -> list[str]:
    """Give a small fixture the evidence D-034 demands of a trend.

    Since D-034 a rail item needs ``[trends].min_independent_sources`` (2) sources **and**
    ``[trends].min_articles`` (3) articles in the window, with no single-source exception. Tests that
    are about something other than the floor (fallback headings, speculation, rumours) publish this
    extra independent coverage so the cluster still qualifies.
    """
    ids: list[str] = []
    for i in range(count):
        sid = f"{prefix}{i}"
        add_source(sid, name=f"{name} {i}")
        ids.append(publish_article(sid, data=data, relationship="original_reporting"))
    return ids


def _ac11_sources() -> None:
    add_source("src-lab", name="Example Lab", source_type="lab")
    add_source("src-a1", name="Example Analyst One")
    add_source("src-a2", name="Example Analyst Two")
    add_source("src-rumor", name="Example Rumour Mill", source_type="aggregator")
    add_source("src-essay", name="Example Essayist")
    for i in range(10):
        add_source(f"src-wire{i}", name=f"Example Wire {i}", source_type="aggregator")


def _release_data(model: str = "Qwen3.5", title: str | None = None) -> dict[str, Any]:
    return summary_data(
        title=title or f"{model} release note (synthetic)",
        subjects=((f"{model} release", "model_release"),),
        modalities=("announced",),
        models=(model,),
        orgs=("Example Foundation",),
        topics=("open_weights",),
    )


def _ac11_fixture() -> dict[str, str]:
    """One primary lab release, 10 syndicated copies, 2 independent analyses, plus noise."""
    ids: dict[str, str] = {}
    ids["lab"] = publish_article(
        "src-lab", data=_release_data(), published=_ago(hours=3),
        relationship="institutional", forms=("announcement",),
    )
    for i in range(10):
        ids[f"copy{i}"] = publish_article(
            f"src-wire{i}", data=_release_data(), published=_ago(hours=6),
            duplicate_of=ids["lab"] if i % 2 == 0 else None,
            syndicated_to=None if i % 2 == 0 else ids["lab"],
        )
    ids["a1"] = publish_article(
        "src-a1", data=_release_data(), published=_ago(hours=2),
        relationship="original_reporting",
    )
    ids["a2"] = publish_article(
        "src-a2", data=_release_data(), published=_ago(hours=2),
        relationship="original_reporting",
    )
    ids["qwen3"] = publish_article(
        "src-a1",
        data=summary_data(title="Qwen3 release note (synthetic)",
                          subjects=(("Qwen3 release", "model_release"),),
                          models=("Qwen3",), orgs=("Example Foundation",), topics=("open_weights",)),
        published=_ago(hours=6),
    )
    ids["rumor"] = publish_article(
        "src-rumor",
        data=summary_data(title="Qwen4 rumour (synthetic)",
                          subjects=(("Qwen4 release", "model_release"),),
                          modalities=("rumored",), models=("Qwen4",), topics=("models_research",)),
        published=_ago(hours=7),
    )
    ids["essay"] = publish_article(
        "src-essay",
        data=summary_data(title="An old essay (synthetic)", subjects=(), modalities=(),
                          models=("Qwen3.5",), topics=("ai_society",)),
        published=_ago(days=400), discovered=_ago(hours=1), is_archival=True,
        relationship="commentary", forms=("opinion",),
    )
    return ids


# ───────────────────────────── unit: keys & scoring ─────────────────────────────


def test_cluster_key_helpers_ignore_hypotheticals_and_people():
    data = summary_data(subjects=(("Example Model ships", "model_release"),),
                        modalities=("hypothetical",))
    data["entities"].append({"surface": "梁文锋", "kind": "person", "role": "subject"})
    assert clustering.has_event_candidate(data) is False  # a hypothetical is not an event
    assert clustering.entity_keys(data) == ["model:example model 1.0"]  # people never cluster
    assert clustering.topics_of(data) == ["models_research"]
    assert clustering.event_label("example model ships", "model_release") == "example model ships (release)"


def test_normalisation_keeps_model_versions_distinct():
    assert normalize_subject("  Qwen3.5 发布!! ") == "qwen3.5 发布"
    assert normalize_subject("Qwen3.5发布") != normalize_subject("Qwen3发布")
    assert normalize_subject("OpenAI's  GPT-4.1,  release") == "openai s gpt-4.1 release"


def test_momentum_saturates_and_smoothing_is_bounded():
    now = datetime.now(UTC)
    neutral = scoring.score_cluster(members=[], window_hours=72, now=now)
    assert neutral["components"]["M"] == round(1 / 3, 4)  # ratio 1 → log2(2)/3
    base = {"effective_at": _ago(hours=2), "has_date": True}
    burst = scoring.score_cluster(
        members=[dict(base, independent_group=f"g{i}") for i in range(30)],
        window_hours=72, now=now,
    )
    assert burst["components"]["M"] == 1.0  # log2(31+1)/3 > 1 → capped
    assert burst["components"]["I"] == 1.0  # independent count caps at 10 groups
    assert burst["components"]["B"] == 1.0  # breadth caps at 5 groups
    assert burst["independent_sources"] == 30 and burst["total_mentions"] == 30


def test_freshness_is_zero_without_a_stated_date():
    now = datetime.now(UTC)
    undated = {"effective_at": now, "has_date": False, "independent_group": "g"}
    result = scoring.score_cluster(members=[undated], window_hours=72, now=now)
    assert result["components"]["F"] == 0.0
    assert result["undated_members"] == 1


def test_qualification_and_labels():
    now = datetime.now(UTC)
    assert scoring.qualifies(2, 3) is True
    assert scoring.qualifies(1, 5) is False  # D-034: the rail never shows a single source, even a lab's own
    assert scoring.qualifies(1, 5, minimum=1) is True  # the floor is a knob, not a law of nature
    assert scoring.qualifies(2, 2) is False  # D-034: two sources, too few articles → no theme yet
    assert scoring.qualifies(2, 3, articles_minimum=4) is False
    assert scoring.qualifies(2) is True  # groups-only question (no article count given)
    assert scoring.min_articles() == 3
    assert scoring.labels(has_primary=True, independent=1, renewed_discussion=False,
                          first_seen=None, now=now) == "single_source"  # the label still describes
    # single-source coverage in the admin views; qualifies() simply never puts it on the rail
    assert scoring.labels(has_primary=False, independent=3, renewed_discussion=True,
                          first_seen=_ago(days=200), now=now) == "renewed_discussion"
    assert scoring.labels(has_primary=False, independent=2, renewed_discussion=False,
                          first_seen=_ago(hours=5), now=now) == "emerging"
    assert scoring.labels(has_primary=False, independent=2, renewed_discussion=False,
                          first_seen=_ago(days=3), now=now) == "established"


def test_weights_come_from_config_and_stay_normalised():
    weights = scoring.weights()
    assert set(weights) == {"I", "B", "M", "F", "E"}
    assert abs(sum(weights.values()) - 1.0) < 1e-9
    assert scoring.min_independent_sources() == 2


# ───────────────────────────── AC-11 ─────────────────────────────


def test_ac11_syndicated_release_does_not_dominate(clean_db):
    _ac11_sources()
    ids = _ac11_fixture()

    result = snapshots.compute(72)
    assert result["status"] == "published"
    assert len(result["items"]) == 1, result["items"]
    item = result["items"][0]

    # 13 mentions (1 lab + 10 syndicated copies + 2 independent analyses), 3 independent groups
    assert item["total_mentions"] == 13
    assert item["independent_sources"] == 3
    assert item["label"] != "single_source"  # independently corroborated, not one lab post
    assert item["confirmation"] == "primary_announcement"
    assert item["kind"] == "event"
    assert item["synthesis"]  # fake provider answered
    assert set(item["components"]) == {"I", "B", "M", "F", "E"}
    assert item["article_ids"].count(ids["lab"]) == 1

    release_cluster = item["cluster_id"]
    assert _cluster_of(ids["copy0"]) == release_cluster
    assert _cluster_of(ids["copy7"]) == release_cluster
    assert _cluster_of(ids["a1"]) == release_cluster
    with db.conn() as c:
        relations = c.execute(
            "SELECT relation, count(*) AS n FROM cluster_memberships WHERE cluster_id = %s "
            "GROUP BY relation", (release_cluster,)).fetchall()
    counts = {r["relation"]: r["n"] for r in relations}
    assert counts == {"member": 3, "syndicated_copy": 10}

    # Qwen3 and Qwen3.5 are different releases, not one cluster
    assert _cluster_of(ids["qwen3"]) != release_cluster
    assert _cluster_of(ids["qwen3"]) is not None

    # the rumour is its own cluster and is never presented as a trend
    rumor_cluster = _cluster_of(ids["rumor"])
    assert rumor_cluster is not None and rumor_cluster != release_cluster
    assert _cluster_row(rumor_cluster)["confirmation"] == "rumor"

    # the rediscovered old essay joins no cluster and never trends
    assert _cluster_of(ids["essay"]) != release_cluster
    assert all(ids["essay"] not in row["article_ids"] for row in _items(result["snapshot_id"]))

    persisted = _snapshot_row(result["snapshot_id"])
    assert persisted["status"] == "published" and persisted["window_hours"] == 72
    rows = _items(result["snapshot_id"])
    assert len(rows) == 1 and rows[0]["rank"] == 1 and rows[0]["synthesis"]
    assert _state("last_trend_run")["snapshot_id"] == result["snapshot_id"]


def test_published_snapshot_serves_the_public_api_contract(clean_db):
    """The rows we write must render as the §8 TrendBlock without further massaging."""
    _ac11_sources()
    _ac11_fixture()
    snapshots.compute(72)

    from cain.api import feeds

    block = feeds.trending_block(window_hours=72)
    assert block.status == "ok" and block.stale is False and block.window_hours == 72
    item = block.items[0]
    assert item.rank == 1 and item.kind == "event" and item.confirmation == "primary_announcement"
    assert item.independent_sources == 3 and item.total_mentions == 13
    assert item.synthesis and item.title_en
    assert len(item.articles) == 13  # copies are visible mentions, not hidden
    assert {a.id for a in item.articles} and all(a.title_en and a.source for a in item.articles)
    assert block.calculated_at.endswith("Z")


def test_assign_returns_cluster_ids(clean_db):
    _ac11_sources()
    ids = _ac11_fixture()
    with db.conn() as c:
        cluster_ids = assign(c, 72)
    assert cluster_ids
    assert _cluster_of(ids["lab"]) in cluster_ids


def test_commentary_with_shared_entities_joins_the_event_cluster(clean_db):
    """A release-week opinion piece is coverage *of that release*, not a new trend (§6.3)."""
    add_source("src-lab", name="Example Lab", source_type="lab")
    add_source("src-op", name="Example Opinion")
    lab = publish_article("src-lab", data=_release_data(), relationship="institutional",
                          forms=("announcement",))
    data = _release_data()
    data["event_candidates"] = []  # pure commentary, no claim that anything new happened
    data["entities"] = [
        {"surface": "Qwen3.5", "kind": "model", "role": "subject"},
        {"surface": "Example Foundation", "kind": "organization", "role": "mentioned"},
    ]
    op = publish_article("src-op", data=data, relationship="commentary", forms=("opinion",),
                         published=_ago(hours=5))
    add_coverage(_release_data(), count=1, prefix="src-covx")  # D-034 article floor

    item = snapshots.compute(72)["items"][0]
    assert _cluster_of(op) == _cluster_of(lab) == item["cluster_id"]
    assert item["independent_sources"] == 3 and item["total_mentions"] == 3


def test_same_affiliation_sources_count_once(clean_db):
    _ac11_sources()
    _ac11_fixture()
    with db.conn() as c:
        c.execute("UPDATE sources SET affiliation = 'Example Media Group' "
                  "WHERE id IN ('src-a1', 'src-a2')")
    item = snapshots.compute(72)["items"][0]
    assert item["independent_sources"] == 2  # lab + the shared-affiliation group
    assert item["total_mentions"] == 13


def test_withdrawn_article_leaves_the_evidence_on_recompute(clean_db):
    _ac11_sources()
    ids = _ac11_fixture()
    assert snapshots.compute(72)["items"][0]["independent_sources"] == 3
    with db.conn() as c:
        c.execute("UPDATE articles SET status = 'withdrawn', current_snapshot_id = NULL WHERE id = %s",
                  (ids["a2"],))
    item = snapshots.compute(72)["items"][0]
    assert item["independent_sources"] == 2
    assert item["total_mentions"] == 12
    assert ids["a2"] not in item["article_ids"]


def test_unreviewed_summary_is_not_evidence(clean_db):
    _ac11_sources()
    _ac11_fixture()
    with db.conn() as c:
        ids = c.execute(
            "SELECT sv.id, a.current_snapshot_id AS snap FROM summary_versions sv "
            "JOIN article_revisions ar ON ar.id = sv.revision_id JOIN articles a ON a.id = ar.article_id "
            "JOIN publication_snapshots ps ON ps.id = a.current_snapshot_id AND ps.summary_id = sv.id "
            "WHERE a.source_id = 'src-a2'"
        ).fetchall()
        for row in ids:
            c.execute("UPDATE summary_versions SET status = 'pending_review' WHERE id = %s", (row["id"],))
    item = snapshots.compute(72)["items"][0]
    assert item["independent_sources"] == 2
    assert item["total_mentions"] == 12


# ───────────────────────────── rediscovered essays (§6.4 step 4) ─────────────────────────────


def test_old_essay_alone_never_trends(clean_db):
    add_source("src-essay", name="Example Essayist")
    art = publish_article(
        "src-essay",
        data=summary_data(title="An old essay (synthetic)", subjects=(), modalities=(),
                          models=("Qwen3.5",), topics=("ai_society",)),
        published=_ago(days=400), is_archival=True, relationship="commentary", forms=("opinion",),
    )
    result = snapshots.compute(168)
    assert result["status"] == "empty" and result["items"] == []
    cluster_id = _cluster_of(art)
    assert cluster_id is not None
    assert _cluster_row(cluster_id)["confirmation"] == "unknown"
    with db.conn() as c:
        state = assign_detailed(c, 168)["clusters"][0]
    assert state["stale_discovery"] is True and state["renewed_discussion"] is False
    assert state["total_mentions"] == 1


def test_old_event_needs_fresh_independent_discussion_to_renew(clean_db):
    """§6.4 step 4: an old essay alone stays out; with two fresh independent pieces it is
    published as a *renewed discussion*, never as a fresh event."""
    for sid in ("src-o1", "src-o2", "src-o3"):
        add_source(sid, name=f"Example Retrospective {sid}")
    data = summary_data(title="Old open-weights debate (synthetic)", subjects=(), modalities=(),
                        models=("Qwen3.5",), orgs=("Example Lab",), topics=("open_weights",))
    essay = publish_article("src-o1", data=data, published=_ago(days=500), is_archival=True,
                            relationship="commentary", forms=("opinion",))

    alone = snapshots.compute(168)
    assert alone["status"] == "empty", alone["items"]
    essay_cluster = _cluster_of(essay)
    assert _cluster_row(essay_cluster)["kind"] == "discussion"  # its only member is an opinion piece

    for sid, hours in (("src-o2", 20), ("src-o3", 30)):
        publish_article(sid, data=data, published=_ago(hours=hours),
                        relationship="original_reporting")
    item = snapshots.compute(168)["items"][0]
    assert item["label"] == "renewed_discussion"
    assert item["cluster_id"] == essay_cluster
    assert item["independent_sources"] == 3
    assert item["components"]["F"] > 0  # the fresh pieces are what make it timely


# ───────────────────────────── AC-12: honest empty + honest failure ─────────────────────────────


def test_items_are_ranked_and_capped_by_config(clean_db, monkeypatch):
    for sid in ("src-lab", "src-b1", "src-b2"):
        add_source(sid, name=f"Example Lab {sid}", source_type="lab")
    for tag, hours in (("Alpha", 2), ("Beta", 20)):
        data = summary_data(title=f"Example Model {tag} release (synthetic)",
                            subjects=((f"Example Model {tag} release", "model_release"),),
                            modalities=("announced",), models=(f"Example Model {tag}",),
                            orgs=("Example Foundation",))
        publish_article("src-lab", data=data, relationship="institutional",
                        forms=("announcement",), published=_ago(hours=hours))
        publish_article("src-b1", data=data, published=_ago(hours=hours + 1))
        publish_article("src-b2", data=data, published=_ago(hours=hours + 1))

    result = snapshots.compute(72)
    assert [i["rank"] for i in result["items"]] == [1, 2]
    assert [i["title_en"] for i in result["items"]] == [i["title_en"] for i in result["items"]]
    scores = [i["score"] for i in result["items"]]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] > scores[1]  # the fresher release outranks the older one

    monkeypatch.setattr(snapshots, "max_items", lambda: 1)
    capped = snapshots.compute(72)
    assert len(capped["items"]) == 1 and capped["eligible"] == 2
    assert capped["items"][0]["score"] == max(scores)


def test_hypothetical_speculation_is_not_an_event_until_it_ships(clean_db):
    add_source("src-op", name="Example Opinion")
    add_source("src-lab", name="Example Lab", source_type="lab")
    art = publish_article(
        "src-op",
        data=summary_data(title="What if Example Model shipped? (synthetic)",
                          subjects=(("Example Model 9 release", "model_release"),),
                          modalities=("hypothetical",)),
        relationship="commentary", forms=("opinion",),
    )
    result = snapshots.compute(72)
    assert result["items"] == []  # speculation alone is not a trend (TREND-07)
    cluster_id = _cluster_of(art)
    assert _cluster_row(cluster_id)["kind"] == "discussion"  # speculation, not an event
    assert _cluster_row(cluster_id)["confirmation"] == "unknown"

    shipped = summary_data(title="Example Model 9 is out (synthetic)",
                           subjects=(("Example Model 9 release", "model_release"),),
                           modalities=("announced",), models=("Example Model 9",))
    lab = publish_article("src-lab", data=shipped, relationship="institutional",
                          forms=("announcement",))
    add_coverage(shipped, count=1, prefix="src-covy")  # D-034 article floor
    item = snapshots.compute(72)["items"][0]
    assert item["cluster_id"] == cluster_id  # the speculation cluster grew into the event
    assert _cluster_of(lab) == cluster_id
    assert _cluster_row(cluster_id)["kind"] == "event"
    assert item["confirmation"] == "primary_announcement"


def test_two_source_rumour_stays_marked_rumour(clean_db):
    add_source("src-r1", name="Example Rumour Mill", source_type="aggregator")
    add_source("src-r2", name="Example Gossip Blog")
    data = summary_data(title="Example Model 9 rumour (synthetic)",
                        subjects=(("Example Model 9 release", "model_release"),),
                        modalities=("rumored",), models=("Example Model 9",))
    for sid in ("src-r1", "src-r2"):
        publish_article(sid, data=data)
    add_coverage(data, count=1, prefix="src-r3")  # D-034 article floor
    item = snapshots.compute(72)["items"][0]
    assert item["independent_sources"] == 3
    assert item["confirmation"] == "rumor"  # volume never launders a rumour (TREND-05)
    assert _cluster_row(item["cluster_id"])["confirmation"] == "rumor"


def test_recompute_is_idempotent_and_uses_the_configured_window(clean_db):
    _ac11_sources()
    _ac11_fixture()
    first = snapshots.compute()
    assert first["window_hours"] == 72  # [trends].default_window_hours
    with db.conn() as c:
        memberships = c.execute("SELECT count(*) AS n FROM cluster_memberships").fetchone()["n"]
        clusters = c.execute("SELECT count(*) AS n FROM event_clusters").fetchone()["n"]
    second = snapshots.compute()
    with db.conn() as c:
        assert c.execute("SELECT count(*) AS n FROM cluster_memberships").fetchone()["n"] == memberships
        assert c.execute("SELECT count(*) AS n FROM event_clusters").fetchone()["n"] == clusters
    assert [i["cluster_id"] for i in first["items"]] == [i["cluster_id"] for i in second["items"]]
    assert first["items"][0]["score"] == second["items"][0]["score"]
    assert first["items"][0]["components"] == second["items"][0]["components"]
    with db.conn() as c:  # no hidden caching: each snapshot is its own calculation
        runs = c.execute("SELECT count(*) AS n FROM processing_runs WHERE stage = 'trend_synthesis'").fetchone()["n"]
    assert runs == 2


def test_ac12_no_evidence_gives_an_empty_snapshot(clean_db):
    result = snapshots.compute(72)
    assert result["status"] == "empty" and result["items"] == []
    row = _snapshot_row(result["snapshot_id"])
    assert row["status"] == "empty" and row["diagnostics"] is None
    assert _items(result["snapshot_id"]) == []

    from cain.api import feeds

    block = feeds.trending_block(window_hours=72)
    assert block.status == "empty" and block.items == [] and block.calculated_at


def test_failed_synthesis_falls_back_to_the_deterministic_heading(clean_db, _fresh_fake):
    add_source("src-lab", name="Example Lab", source_type="lab")
    release = _release_data()
    publish_article("src-lab", data=release, relationship="institutional",
                    forms=("announcement",))
    add_coverage(release)  # D-034 floors: without them this cluster is not a trend at all
    _fresh_fake.script["TrendSynthesisOutput"] = [
        TransientProviderError("collective exploded (test script)")
    ]
    item = snapshots.compute(72)["items"][0]
    assert item["synthesis"] is None
    # Fallback heading = the newest member article's reviewed English headline (never invented analysis).
    assert item["title_en"] and item["title_en"] != _cluster_row(item["cluster_id"])["label_en"]
    # the fallback is contained: a later run with a healthy provider synthesises again
    second = snapshots.compute(72)["items"][0]
    assert second["synthesis"] is not None


def test_invalid_model_output_is_also_a_contained_failure(clean_db, _fresh_fake):
    add_source("src-lab", name="Example Lab", source_type="lab")
    release = _release_data()
    publish_article("src-lab", data=release, relationship="institutional",
                    forms=("announcement",))
    add_coverage(release)  # D-034 floors
    _fresh_fake.script["TrendSynthesisOutput"] = ["invalid"]
    result = snapshots.compute(72)
    assert result["status"] == "published"
    item = result["items"][0]
    assert item["synthesis"] is None and item["title_en"]
    assert _items(result["snapshot_id"])[0]["synthesis"] is None
    assert _items(result["snapshot_id"])[0]["synthesis_run_id"] is None


def test_budget_pause_fails_the_run_instead_of_silently_degrading(clean_db, _fresh_fake):
    from cain.jobs.runner import BudgetPaused

    add_source("src-lab", name="Example Lab", source_type="lab")
    release = _release_data()
    publish_article("src-lab", data=release, relationship="institutional",
                    forms=("announcement",))
    add_coverage(release)  # D-034 floors
    _fresh_fake.script["TrendSynthesisOutput"] = [BudgetPaused("daily token budget reached (test)")]
    with pytest.raises(BudgetPaused):
        snapshots.compute(72)
    state = _state("last_trend_run")
    assert state["status"] == "failed" and "budget" in state["diagnostics"]


def test_job_level_failure_records_a_failed_snapshot(clean_db, monkeypatch):
    add_source("src-lab", name="Example Lab", source_type="lab")
    release = _release_data()
    publish_article("src-lab", data=release, relationship="institutional")
    add_coverage(release)  # D-034 floors: the run must reach the synthesiser to fail in it

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("synthesis subsystem down (test)")

    monkeypatch.setattr(snapshots, "_synthesize", boom)
    with pytest.raises(RuntimeError):
        snapshots.compute(72)
    state = _state("last_trend_run")
    assert state["status"] == "failed" and "synthesis subsystem down" in state["diagnostics"]
    assert _snapshot_row(state["snapshot_id"])["status"] == "failed"
    from cain.api import feeds

    assert feeds.trending_block(window_hours=72).status == "never"  # API serves nothing fake


# ───────────────────────────── editor overrides (TREND-03) ─────────────────────────────


def test_editor_overrides_are_respected(clean_db):
    add_source("src-lab", name="Example Lab", source_type="lab")
    keep = publish_article("src-lab", data=_release_data(), relationship="institutional",
                           forms=("announcement",))
    excluded = publish_article("src-lab", data=_release_data(title="editor excluded (synthetic)"))
    merged_away = publish_article("src-lab", data=_release_data(title="merged away (synthetic)"))

    release_key = f"model_release|{normalize_subject('Qwen3.5 release')}"
    with db.conn() as c:
        survivor = new_id("clu")
        c.execute("INSERT INTO event_clusters (id, kind, label_en, key_terms) VALUES "
                  "(%s, 'event', 'Manual survivor cluster', %s)", (survivor, [release_key]))
        c.execute("INSERT INTO cluster_memberships (cluster_id, article_id, independent_group, relation) "
                  "VALUES (%s, %s, 'source:src-lab', 'excluded')", (survivor, excluded))
        merged = new_id("clu")
        c.execute("INSERT INTO event_clusters (id, kind, label_en, key_terms, status, merged_into, "
                  "confirmation) VALUES (%s, 'event', 'Merged away', %s, 'merged', %s, "
                  "'independently_reported')", (merged, [release_key], survivor))
        c.execute("INSERT INTO cluster_memberships (cluster_id, article_id, independent_group) "
                  "VALUES (%s, %s, 'source:src-lab')", (merged, merged_away))

    with db.conn() as c:
        touched = assign_detailed(c, 72)
    ids = {s["id"] for s in touched["clusters"]}
    assert survivor in ids
    assert _cluster_of(keep) == survivor          # re-used, not re-invented
    assert _cluster_of(merged_away) == survivor   # merged articles follow merged_into
    survivor_state = next(s for s in touched["clusters"] if s["id"] == survivor)
    assert _membership(survivor, excluded)["relation"] == "excluded"  # still excluded
    assert excluded not in [m["article_id"] for m in survivor_state["mentions"]]
    assert {m["article_id"] for m in survivor_state["members"]} == {keep, merged_away}

    merged_row = _cluster_row(merged)
    assert merged_row["status"] == "merged"
    assert merged_row["confirmation"] == "independently_reported"  # untouched, not recomputed
    assert merged not in ids
    with db.conn() as c:
        n = c.execute("SELECT count(*) AS n FROM cluster_memberships WHERE cluster_id = %s",
                      (merged,)).fetchone()["n"]
    assert n == 1  # nothing new was written to the locked cluster


# ───────────────────────────── job wiring ─────────────────────────────


def test_trends_job_handler_through_the_queue(clean_db):
    _ac11_sources()
    _ac11_fixture()
    job_id = queue.enqueue("trends", {"window": 72}, key="trends:test:1")
    assert job_id is not None
    assert runner.run_one("w-test", {}, 600) is True
    with db.conn() as c:
        job = c.execute("SELECT state, result FROM jobs WHERE id = %s", (job_id,)).fetchone()
        assert job["state"] == "succeeded"
        assert job["result"]["snapshot_id"]
        assert _items(job["result"]["snapshot_id"])
    assert queue.enqueue("trends", {"window": 72}, key="trends:test:1") is None  # idempotent key


def test_featured_word_handler_picks_a_day(clean_db):
    seed.load_seed()
    day = (datetime.now(UTC) + timedelta(days=400)).date().isoformat()
    with db.conn() as c:
        c.execute("INSERT INTO jobs (kind, idempotency_key, payload) VALUES "
                  "('featured_word', %s, %s)", (f"featured:{day}", Jsonb({"day": day})))
    result = runner.HANDLERS["featured_word"](_job("featured_word", {"day": day}))
    assert result["day"] == day
    assert result["reason"] in ("recent_article", "fallback_reuse")
    with db.conn() as c:
        assert c.execute("SELECT 1 FROM featured_words WHERE day = %s", (day,)).fetchone()


def test_featured_word_without_glossary_parks_the_job(clean_db):
    from cain.jobs.runner import PermanentError

    with pytest.raises(PermanentError):
        runner.HANDLERS["featured_word"](_job("featured_word", {"day": "2027-01-01"}))


def test_reconcile_handler_sweeps_health_leases_and_rights(clean_db):
    add_source("src-stale", name="Example Dead Feed", poll_interval_s=600,
               last_success=_ago(hours=10))
    add_source("src-fresh", name="Example Healthy Feed", poll_interval_s=86400,
               last_success=_ago(hours=1))
    add_source("src-never", name="Example New Feed", last_success=None)
    with db.conn() as c:  # registered long ago and never polled: also unhealthy
        c.execute("UPDATE sources SET created_at = now() - interval '3 days' WHERE id = 'src-never'")
    add_source("src-restrict", name="Example Restricted", rights_mode="link_only")
    publish_article("src-restrict", data=_release_data(), mode="summary_only")

    with db.conn() as c:
        c.execute("INSERT INTO jobs (kind, idempotency_key, payload, state) VALUES "
                  "('trends', 'reconcile:running', '{}', 'queued')")
        c.execute("UPDATE jobs SET state = 'running', lease_owner = 'ghost', "
                  "lease_expires_at = now() - interval '1 minute' WHERE kind = 'trends'")
        c.execute("INSERT INTO jobs (kind, idempotency_key, payload, state, finished_at) VALUES "
                  "('annotate', 'reconcile:dead', '{}', 'dead', now() - interval '2 hours')")

    result = runner.HANDLERS["reconcile"](_job("reconcile", {}))
    assert result["reaped"] == 1
    assert [s["source_id"] for s in result["stale_sources"]] == ["src-never", "src-stale"]
    assert result["stale_sources"][1]["ratio"] == 60.0
    assert result["stale_sources"][0]["never_succeeded"] is True
    assert result["revalidate"]["affected"] == 1
    assert result["revalidate"]["reasons"] == ["rights_downgraded"]
    assert result["dead_jobs_24h"] == 1
    assert _state("source_health")["stale_count"] == 2
    assert _state("reconcile")["reaped"] == 1
    assert queue.stats()["by_state"]["queued"] >= 1


def test_reconcile_calls_publish_when_the_stage_exists(clean_db, monkeypatch):
    import sys
    import types

    calls: list[str] = []

    def publish(article_id: str) -> str:
        calls.append(article_id)
        raise RuntimeError("gate said no")

    module = types.ModuleType("cain.publish.snapshot")
    module.publish = publish  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cain.publish.snapshot", module)

    add_source("src-restrict", name="Example Restricted", rights_mode="link_only")
    art = publish_article("src-restrict", data=_release_data(), mode="excerpt")
    result = runner.HANDLERS["reconcile"](_job("reconcile", {}))
    assert calls == [art]
    assert result["revalidate"]["attempts"] == 1
    assert result["revalidate"]["published"] == 0
    assert any("gate said no" in e for e in result["revalidate"]["errors"])
