"""The last implementable P0 gaps in docs/REQUIREMENTS.md "Known gaps".

RNK-03  the three article levers (pin / suppress / reclassify) end to end, feed effects included
CLS-01  the editorial classification override is recorded in ``editorial_actions`` with its reason
SRC-05  the editor URL-submission path: validate the address, file the article, queue ``extract``
PIPE-08 the reconcile sweep now reports stalled reviews and a spending anomaly
ED-06   the overview describes the published mix (sections, top forms, source concentration)
ANN-07  a questionable annotation can be suppressed, and the projection honours that

Database, the fake provider and direct row builders only — nothing here reaches the internet; the
one URL that must look reachable has its host probe stubbed. Content is synthetic ("Example Lab",
"Sample Weekly", 示例…). Row builders come from ``test_publish``.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from publication_policy import LOOSE, set_publication
from test_publish import (  # row builders from the publication test suite
    CLAIM_TEXT,
    SEG_ZH,
    add_annotation,
    add_article,
    add_classification,
    add_glossary,
    add_score,
    add_source,
    add_summary,
    add_translation,
    current_doc,
    current_summary_id,
    snapshot_count,
)

from cain import config, db
from cain.fetch import safe
from cain.ids import new_id
from cain.jobs import queue
from cain.pipeline import reconcile
from cain.publish import snapshot

ADMIN_TOKEN = "s3cr3t-admin-token"

pytestmark = pytest.mark.timeout(90)


# ─────────────── fixtures ───────────────

@pytest.fixture(autouse=True)
def _clean(clean_db):
    from cain.admin import auth

    auth._FAILED.clear()
    yield
    auth._FAILED.clear()


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config.settings(), "admin_token", ADMIN_TOKEN)


@pytest.fixture
def client() -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    """A logged-in client with the CSRF header the writes require (AC-26)."""
    r = client.post("/api/admin/login", json={"token": ADMIN_TOKEN})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF"] = "1"
    return client


@pytest.fixture
def loose(monkeypatch) -> dict[str, Any]:
    """These gaps are about the levers and the reporting, not ADR 0005's completeness policy."""
    return set_publication(monkeypatch, **LOOSE)


# ─────────────── helpers ───────────────

def one(sql: str, *params: Any) -> dict[str, Any] | None:
    with db.conn() as c:
        return c.execute(sql, params).fetchone()


def count(table: str, *, where: str = "TRUE", **params: Any) -> int:
    with db.conn() as c:
        return int(c.execute(f"SELECT count(*) AS n FROM {table} WHERE {where}",
                             tuple(params.values())).fetchone()["n"])


def action(name: str, target_id: str) -> dict[str, Any] | None:
    return one("SELECT * FROM editorial_actions WHERE action = %s AND target_id = %s", name,
               target_id)


def feed_ids(client: TestClient, path: str) -> list[str]:
    r = client.get(path)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"] if isinstance(body, dict) and "items" in body else body
    return [item["id"] for item in items]


def story(*, rights: str = "full", section: str | None = "models_research",
          forms: tuple[str, ...] = ("news",), score: float = 0.7, name: str = "Example Lab",
          source: str | None = None, **art_kw: Any) -> dict[str, Any]:
    """A published story: revision, approved summary and translation, classification, score, snapshot."""
    sid = source or add_source(rights, rights_basis="owned_fixture", name=name)
    art, rev = add_article(sid, rights_mode=rights, segments=list(SEG_ZH.values()), **art_kw)
    add_summary(rev)
    add_classification(rev, section=section, forms=forms)
    add_score(rev, score=score)
    add_translation(rev)  # D-038: nothing publishes without a complete, reviewed translation
    result = snapshot.publish(art)
    assert result["published"], result
    return {"article": art, "revision": rev, "source": sid}


def backdate(table: str, row_id: str, hours: int) -> None:
    with db.conn() as c:
        c.execute(f"UPDATE {table} SET created_at = now() - make_interval(hours => %s) WHERE id = %s",
                  (hours, row_id))


def set_ledger(*, today: int, baseline: int) -> None:
    """Today's spend plus an identical amount on each of the seven days before it."""
    with db.conn() as c:
        c.execute("DELETE FROM budget_ledger")
        if today:
            c.execute("INSERT INTO budget_ledger (day, stage, model, tokens) VALUES "
                      "((now() AT TIME ZONE 'utc')::date, 'translate', 'flash', %s)", (today,))
        if baseline:
            c.execute("INSERT INTO budget_ledger (day, stage, model, tokens) SELECT "
                      "(now() AT TIME ZONE 'utc')::date - d, 'summarize', 'flash', %s "
                      "FROM generate_series(1, 7) AS d", (baseline,))


def run_reconcile() -> dict[str, Any]:
    queue.enqueue("reconcile", {}, key=f"reconcile:{new_id('x')}")
    job = queue.claim("test-worker", kinds=["reconcile"], limits={}, lease_s=600)
    assert job is not None, "the reconcile job should be claimable"
    return reconcile.handle(job)


def anon_client() -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app())


# ─────────────── RNK-03: pin ───────────────

def test_pin_puts_a_story_first_only_until_its_date(admin, loose):
    lead = story(name="Example Lab", score=0.9, published_at=datetime.now(UTC) - timedelta(hours=5))
    also = story(name="Sample Weekly", score=0.3,
                 published_at=datetime.now(UTC) - timedelta(hours=4))
    assert feed_ids(admin, "/api/ranked")[0] == lead["article"], "the better score leads on its own"

    until = datetime.now(UTC) + timedelta(hours=2)
    r = admin.post(f"/api/admin/articles/{also['article']}/pin",
                   json={"reason": "today's lead story", "until": until.isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["pinned_until"] is not None
    assert feed_ids(admin, "/api/ranked")[0] == also["article"], "pinned outranks the better score"
    assert admin.get("/api/home").json()["top_pick"]["id"] == also["article"]

    row = action("pin", also["article"])
    assert row is not None and row["reason"] == "today's lead story"
    assert row["after"]["pinned_until"] and row["before"]["pinned_until"] is None

    # the pin expires on its own: the same snapshot, no editorial action needed to undo it
    with db.conn() as c:
        c.execute("UPDATE articles SET pinned_until = now() - make_interval(mins => 1) WHERE id = %s",
                  (also["article"],))
    assert feed_ids(admin, "/api/ranked")[0] == lead["article"]


def test_unpin_and_bad_dates(admin, loose):
    lead = story(name="Example Lab", score=0.9,
                 published_at=datetime.now(UTC) - timedelta(hours=5))
    also = story(name="Sample Weekly", score=0.3,
                 published_at=datetime.now(UTC) - timedelta(hours=4))
    admin.post(f"/api/admin/articles/{also['article']}/pin", json={"reason": "pin", "until":
               (datetime.now(UTC) + timedelta(hours=2)).isoformat()})
    assert feed_ids(admin, "/api/ranked")[0] == also["article"]

    assert admin.post(f"/api/admin/articles/{also['article']}/pin",
                      json={"reason": "no longer the lead"}).status_code == 200
    assert one("SELECT pinned_until FROM articles WHERE id = %s", also["article"])["pinned_until"] is None
    assert feed_ids(admin, "/api/ranked")[0] == lead["article"]

    bad = admin.post(f"/api/admin/articles/{lead['article']}/pin",
                     json={"reason": "x", "until": "next Tuesday"})
    assert bad.status_code == 422
    assert admin.post(f"/api/admin/articles/{lead['article']}/pin",
                      json={"until": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}).status_code == 422
    assert admin.post("/api/admin/articles/art_missing/pin", json={"reason": "x"}).status_code == 404


# ─────────────── RNK-03: suppress ───────────────

def test_suppressed_story_leaves_the_feeds_but_keeps_its_url(admin, loose):
    art = story()["article"]
    assert art in feed_ids(admin, "/api/latest")
    assert art in feed_ids(admin, "/api/ranked")
    assert art in feed_ids(admin, "/api/search?q=Example+Lab")
    assert admin.get(f"/api/articles/{art}").status_code == 200
    snapshots = snapshot_count(art)

    r = admin.post(f"/api/admin/articles/{art}/suppress", json={"reason": "duplicate coverage"})
    assert r.status_code == 200, r.text
    assert r.json()["suppressed"] is True

    assert art not in feed_ids(admin, "/api/latest")
    assert art not in feed_ids(admin, "/api/ranked")
    assert art not in feed_ids(admin, "/api/search?q=Example+Lab")
    # RNK-03: suppression de-lists the story, it does not withdraw it — the address still resolves
    assert admin.get(f"/api/articles/{art}").status_code == 200
    assert one("SELECT status FROM articles WHERE id = %s", art)["status"] == "published"
    assert snapshot_count(art) == snapshots, "suppressing must not republish"

    row = action("suppress", art)
    assert row["reason"] == "duplicate coverage"
    assert row["before"] == {"suppressed": False} and row["after"] == {"suppressed": True}

    back = admin.post(f"/api/admin/articles/{art}/suppress",
                      json={"reason": "not a duplicate after all", "suppressed": False})
    assert back.status_code == 200 and back.json()["suppressed"] is False
    assert art in feed_ids(admin, "/api/latest")

    assert admin.post(f"/api/admin/articles/{art}/suppress", json={}).status_code == 422
    assert anon_client().post(f"/api/admin/articles/{art}/suppress",
                              json={"reason": "x"}).status_code == 401


# ─────────────── RNK-03 / CLS-01: reclassify ───────────────

def test_reclassify_override_wins_in_the_next_snapshot(admin, loose):
    st = story(section="models_research", forms=("news",))
    art, rev = st["article"], st["revision"]
    before = current_doc(art)
    assert before["doc"]["section"] == "models_research" and before["doc"]["forms"] == ["news"]
    assert art not in feed_ids(admin, "/api/voices")

    r = admin.post(f"/api/admin/articles/{art}/reclassify",
                   json={"reason": "opinion, not news", "section": "voices",
                         "forms": ["opinion", "interview"]})
    assert r.status_code == 200, r.text

    after = current_doc(art)
    assert after["snap_id"] != before["snap_id"], "the override must mint a new snapshot"
    assert after["doc"]["section"] == "voices"
    assert after["doc"]["forms"] == ["opinion", "interview"]
    assert art in feed_ids(admin, "/api/voices"), "the override is what the feeds now group by"

    # the model's own verdict survives untouched; only `override` moved
    cls = one("SELECT * FROM classifications WHERE revision_id = %s", rev)
    assert cls["section"] == "models_research" and list(cls["forms"]) == ["news"]
    assert cls["override"]["section"] == "voices"
    assert cls["override"]["forms"] == ["opinion", "interview"]

    # CLS-01: the override is an editorial action, with the reason that justified it
    row = action("reclassify", art)
    assert row is not None and row["reason"] == "opinion, not news"
    assert row["after"]["override"]["section"] == "voices"
    assert row["after"]["override"]["reason"] == "opinion, not news"
    assert row["after"]["override"]["actor"] == "admin" and row["after"]["override"]["at"]

    # and the next override replaces the previous one rather than piling up
    admin.post(f"/api/admin/articles/{art}/reclassify", json={"reason": "back", "section": "voices",
                                                             "forms": ["opinion"]})
    assert current_doc(art)["doc"]["forms"] == ["opinion"]


def test_reclassify_refuses_nothing_to_do_and_no_classification(admin, loose):
    st = story()
    art = st["article"]
    assert admin.post(f"/api/admin/articles/{art}/reclassify",
                      json={"reason": "x"}).status_code == 422
    assert admin.post(f"/api/admin/articles/{art}/reclassify",
                      json={"reason": "x", "section": "not_a_section"}).status_code == 422
    assert admin.post(f"/api/admin/articles/{art}/reclassify",
                      json={"section": "voices"}).status_code == 422

    sid = add_source("full", rights_basis="owned_fixture")
    bare, bare_rev = add_article(sid, segments=list(SEG_ZH.values()))
    add_summary(bare_rev)
    add_translation(bare_rev)  # D-038: it takes a complete translation to be on the site at all
    assert snapshot.publish(bare)["published"] is True
    r = admin.post(f"/api/admin/articles/{bare}/reclassify",
                   json={"reason": "x", "section": "voices"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


# ─────────────── SRC-05: manual URL submission ───────────────

@pytest.fixture
def probe_ok(monkeypatch) -> list[tuple[str, dict[str, Any]]]:
    """Stand in for the address probe: the submitted host is a reachable public server."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake(url: str, **kw: Any) -> safe.FetchResult:
        calls.append((url, kw))
        return safe.FetchResult(url=url, final_url=url, status=200)

    monkeypatch.setattr(safe, "fetch", fake)
    return calls


def test_submit_url_creates_the_article_and_enqueues_extract(admin, probe_ok):
    r = admin.post("/api/admin/submit-url",
                   json={"url": "https://example.org/story/42?utm_source=wechat",
                         "reason": "reader tip"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"] == "https://example.org/story/42", "tracking parameters are not identity (ING-04)"
    assert body["source_id"] == "manual" and body["extract_job_id"] is not None

    art = one("SELECT * FROM articles WHERE canonical_url = %s", body["url"])
    assert art is not None and art["id"] == body["article_id"]
    assert art["status"] == "discovered" and art["source_id"] == "manual"
    job = one("SELECT kind, payload FROM jobs WHERE id = %s", body["extract_job_id"])
    assert job["kind"] == "extract" and job["payload"] == {"article_id": art["id"]}

    # the submission source exists, is disabled and link-only: nothing about it implies permission
    manual = one("SELECT * FROM sources WHERE id = 'manual'")
    assert manual is not None and manual["enabled"] is False
    assert manual["rights_mode"] == "link_only" and manual["rights_basis"] == "unknown"

    assert len(probe_ok) == 1, "the address is probed once, the page is not downloaded"
    assert probe_ok[0][0] == body["url"] and probe_ok[0][1]["max_bytes"] == 1

    row = action("submit_url", art["id"])
    assert row["reason"] == "reader tip" and row["after"]["url"] == body["url"]
    assert row["after"]["source_id"] == "manual"


def test_submit_url_under_a_known_source(admin, probe_ok):
    sid = add_source("link_only", name="Sample Weekly")
    r = admin.post("/api/admin/submit-url",
                   json={"url": "https://weekly.example/post", "source_id": sid,
                         "reason": "editor pick"})
    assert r.status_code == 200, r.text
    assert r.json()["source_id"] == sid
    assert one("SELECT source_id FROM articles WHERE canonical_url = %s",
               "https://weekly.example/post")["source_id"] == sid

    missing = admin.post("/api/admin/submit-url",
                         json={"url": "https://weekly.example/other", "source_id": "no_such_source",
                               "reason": "x"})
    assert missing.status_code == 404
    assert count("articles", where="canonical_url = %s", url="https://weekly.example/other") == 0


@pytest.mark.parametrize("url", [
    "http://example.org/plain",              # not https
    "https://127.0.0.1/private",             # loopback
    "https://10.1.2.3/internal",             # private range
    "https://192.168.4.20/report",           # private range
    "https://169.254.169.254/latest/meta-data/",  # cloud metadata
    "ftp://example.org/feed",                # unsupported scheme
    "not a url at all",
])
def test_submit_url_rejects_addresses_it_may_not_fetch(admin, url, monkeypatch):
    """No allow_private here: the SSRF rules are the ones production uses."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", False)
    before = count("articles")
    r = admin.post("/api/admin/submit-url", json={"url": url, "reason": "try"})
    assert r.status_code == 422, f"{url} → {r.status_code}"
    assert count("articles") == before, "a rejected address must not leave an article behind"
    assert count("jobs", where="kind = 'extract'") == 0


def test_submit_url_private_address_says_why(admin, monkeypatch):
    monkeypatch.setattr(config.settings(), "fetch_allow_private", False)
    r = admin.post("/api/admin/submit-url",
                   json={"url": "https://192.168.4.20/report", "reason": "try"})
    assert r.status_code == 422
    assert "unsupported url" in r.json()["error"]["message"]


def test_submit_url_requires_a_reason_and_ignores_duplicates(admin, probe_ok):
    assert admin.post("/api/admin/submit-url",
                      json={"url": "https://example.org/a"}).status_code == 422
    assert admin.post("/api/admin/submit-url",
                      json={"url": "https://example.org/a", "reason": "   "}).status_code == 400
    assert count("articles") == 0

    first = admin.post("/api/admin/submit-url",
                       json={"url": "https://example.org/b?utm_source=x", "reason": "one"})
    assert first.status_code == 200
    again = admin.post("/api/admin/submit-url", json={"url": "https://example.org/b", "reason": "two"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "conflict"
    assert count("articles") == 1

    assert anon_client().post("/api/admin/submit-url",
                              json={"url": "https://example.org/c", "reason": "x"}).status_code == 401


# ─────────────── PIPE-08: what the reconcile sweep reports ───────────────

def test_reconcile_reports_reviews_stalled_over_a_day(clean_db, loose):
    sid = add_source("full", rights_basis="owned_fixture")
    old_art, old_rev = add_article(sid, segments=list(SEG_ZH.values()))
    _fresh_art, fresh_rev = add_article(sid, segments=list(SEG_ZH.values()))
    _done_art, done_rev = add_article(sid, segments=list(SEG_ZH.values()))

    stalled_sum = add_summary(old_rev, status="pending_review")
    stalled_trn = add_translation(old_rev, status="pending_review", review=None)
    add_summary(fresh_rev, status="pending_review")            # waiting, but not yet a day
    add_summary(done_rev, status="passed")                     # already reviewed

    backdate("summary_versions", stalled_sum, 30)
    backdate("translation_versions", stalled_trn, 51)

    summary = run_reconcile()
    stale = summary["stale_reviews"]
    assert stale["window_hours"] == 24
    assert (stale["summaries"], stale["translations"], stale["total"]) == (1, 1, 2)
    assert stale["oldest_age_hours"] == pytest.approx(51.0, abs=0.2)
    by_id = {item["id"]: item for item in stale["items"]}
    assert set(by_id) == {stalled_sum, stalled_trn}
    assert by_id[stalled_sum]["kind"] == "summary"
    assert by_id[stalled_sum]["age_hours"] == pytest.approx(30.0, abs=0.2)
    assert by_id[stalled_trn]["article_id"] == old_art

    kv = one("SELECT value FROM kv_state WHERE key = 'reconcile'")["value"]
    assert kv["stale_reviews"]["total"] == 2
    assert kv["spend"]["today_tokens"] == 0 and kv["spend"]["anomaly"] is False


def test_reconcile_spend_anomaly_needs_both_conditions(clean_db):
    set_ledger(today=500_000, baseline=100_000)
    low = reconcile.spend()
    assert low["today_tokens"] == 500_000 and low["avg_7d_tokens"] == 100_000
    assert low["anomaly"] is False, "over 3× but under the 1M floor: ordinary traffic on a small week"

    set_ledger(today=2_000_000, baseline=900_000)
    flat = reconcile.spend()
    assert flat["avg_7d_tokens"] == 900_000
    assert flat["anomaly"] is False, "a big day that is not out of line with its own week"

    set_ledger(today=2_800_000, baseline=900_000)
    spike = reconcile.spend()
    assert spike["anomaly"] is True
    assert "3" in spike["rule"] and "1,000,000" in spike["rule"]

    set_ledger(today=1_200_000, baseline=0)
    fresh = reconcile.spend()
    assert fresh["avg_7d_tokens"] == 0 and fresh["anomaly"] is True, "a first week has no baseline"
    assert fresh["rule"], "the reported figure always comes with the rule that judged it"


def test_reconcile_writes_both_into_kv_state(clean_db):
    set_ledger(today=4_000_000, baseline=100_000)
    summary = run_reconcile()
    assert summary["spend"]["anomaly"] is True
    assert summary["stale_reviews"]["total"] == 0
    kv = one("SELECT value FROM kv_state WHERE key = 'reconcile'")["value"]
    assert kv["spend"]["today_tokens"] == 4_000_000
    assert kv["stale_reviews"]["window_hours"] == 24


def test_overview_shows_pipeline_health(admin, loose):
    """The sweep's findings reach the admin Overview, and 'never swept' is stated as such."""
    data = admin.get("/api/admin/overview").json()["pipeline_health"]
    assert data["measured"] is False and data["checked_at"] is None
    assert data["stale_reviews"] is None and data["spend"] is None

    sid = add_source("full", rights_basis="owned_fixture")
    _art, rev = add_article(sid, segments=list(SEG_ZH.values()))
    stalled = add_summary(rev, status="pending_review")
    backdate("summary_versions", stalled, 40)
    set_ledger(today=3_000_000, baseline=200_000)
    run_reconcile()

    data = admin.get("/api/admin/overview").json()["pipeline_health"]
    assert data["measured"] is True and data["checked_at"]
    assert data["stale_reviews"]["summaries"] == 1 and data["stale_reviews"]["total"] == 1
    assert data["spend"]["today_tokens"] == 3_000_000 and data["spend"]["avg_7d_tokens"] == 200_000
    assert data["spend"]["anomaly"] is True and data["spend"]["rule"]
    assert admin.get("/api/admin/overview").status_code == 200
    assert anon_client().get("/api/admin/overview").status_code == 401


# ─────────────── ED-06: the published content mix ───────────────

def test_overview_counts_the_published_mix_without_quotas(admin, loose):
    lab = add_source("full", rights_basis="owned_fixture", name="Example Lab")
    weekly = add_source("full", rights_basis="owned_fixture", name="Sample Weekly")
    a = story(source=lab, section="models_research", forms=("news",), score=0.9)
    story(source=lab, section="models_research", forms=("release",), score=0.8)
    story(source=lab, section="voices", forms=("opinion",), score=0.7)
    story(source=weekly, section="open_source", forms=("tutorial", "news"), score=0.6)

    mix = admin.get("/api/admin/overview").json()["content_mix"]
    assert mix["total"] == 4
    sections = {s["key"]: s for s in mix["sections"]}
    assert sections["models_research"]["count"] == 2 and sections["models_research"]["share"] == 0.5
    assert [s["key"] for s in mix["sections"]][:2] == ["models_research", "open_source"]
    # only the *top* form counts, and the second form of a story is not double-counted
    assert {f["key"]: f["count"] for f in mix["forms"]} == {"news": 1, "release": 1, "opinion": 1,
                                                           "tutorial": 1}
    top = mix["top_source"]
    assert top["key"] == a["source"] and top["name"] == "Example Lab"
    assert top["count"] == 3 and top["share"] == 0.75
    assert sum(s["count"] for s in mix["sources"]) == mix["total"], "every story has one source"

    # it tracks what is visible: suppressing a story changes the mix, nothing else moves
    admin.post(f"/api/admin/articles/{a['article']}/suppress", json={"reason": "duplicate"})
    mix2 = admin.get("/api/admin/overview").json()["content_mix"]
    assert mix2["total"] == 3
    assert mix2["top_source"]["count"] == 2
    assert mix2["top_source"]["share"] == pytest.approx(0.667)


def test_overview_content_mix_is_honest_when_there_is_nothing(admin, loose):
    empty = admin.get("/api/admin/overview").json()["content_mix"]
    assert empty == {"total": 0, "sections": [], "forms": [], "sources": [], "top_source": None}

    story(section=None, forms=())
    mix = admin.get("/api/admin/overview").json()["content_mix"]
    assert mix["total"] == 1
    assert mix["sections"][0]["key"] == "(none)" and mix["sections"][0]["share"] == 1.0
    assert mix["forms"][0]["key"] == "(none)"
    assert mix["top_source"]["share"] == 1.0, "a one-source day is stated, not hidden"


# ─────────────── ANN-07: annotation review state ───────────────

def test_suppress_annotation_takes_the_note_out_of_the_public_document(admin, loose):
    st = story()
    art, rev = st["article"], st["revision"]
    sum_id = current_summary_id(rev)
    entry_id, sense_id = add_glossary()
    good = add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c0",
                          text=CLAIM_TEXT, surface="inference cost", glossary_id=entry_id,
                          sense_id=sense_id, note="Sample glossary note.")
    bad = add_annotation(rev, artifact_type="summary", artifact_id=sum_id, segment_id="c0",
                         text=CLAIM_TEXT, surface="Example Lab", kind="contested",
                         note="The annotator guessed at this one.")
    assert snapshot.publish(art)["changed"] is True
    assert {a["id"] for a in current_doc(art)["doc"]["annotations"]} == {good, bad}

    listed = admin.get(f"/api/admin/articles/{art}/annotations").json()
    assert listed["count"] == 2 and listed["valid_count"] == 2
    by_id = {item["id"]: item for item in listed["items"]}
    assert by_id[bad]["surface"] == "Example Lab" and by_id[bad]["kind"] == "contested"
    assert by_id[bad]["note"] == "The annotator guessed at this one."
    assert by_id[bad]["valid"] is True and by_id[bad]["artifact_type"] == "summary"

    r = admin.post(f"/api/admin/annotations/{bad}/suppress", json={"reason": "wrong entity"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["article_id"] == art and body["valid"] is False
    assert body["publish"]["changed"] is True, "the article is republished without the note"

    doc = current_doc(art)["doc"]
    assert [a["id"] for a in doc["annotations"]] == [good], "the projection ships valid notes only"
    assert one("SELECT valid FROM annotation_occurrences WHERE id = %s", bad)["valid"] is False
    assert one("SELECT id FROM annotation_occurrences WHERE id = %s", bad) is not None, "not deleted"

    row = action("suppress_annotation", bad)
    assert row["target_type"] == "annotation" and row["reason"] == "wrong entity"
    assert row["before"]["article_id"] == art and row["before"]["valid"] is True

    again = admin.post(f"/api/admin/annotations/{bad}/suppress", json={"reason": "double click"})
    assert again.status_code == 200 and again.json()["already_invalid"] is True
    assert [a["id"] for a in current_doc(art)["doc"]["annotations"]] == [good]

    listed2 = admin.get(f"/api/admin/articles/{art}/annotations").json()
    assert listed2["valid_count"] == 1
    assert {item["id"]: item["valid"] for item in listed2["items"]} == {good: True, bad: False}


def test_suppress_annotation_is_reason_gated_and_admin_only(admin, loose):
    st = story()
    art, rev = st["article"], st["revision"]
    ann = add_annotation(rev, artifact_type="summary", artifact_id=current_summary_id(rev),
                         segment_id="c0", text=CLAIM_TEXT, surface="inference cost")
    assert snapshot.publish(art)["published"] is True

    assert admin.post(f"/api/admin/annotations/{ann}/suppress", json={}).status_code == 422
    assert admin.post(f"/api/admin/annotations/{ann}/suppress", json={"reason": "  "}).status_code == 400
    assert one("SELECT valid FROM annotation_occurrences WHERE id = %s", ann)["valid"] is True

    missing = admin.post("/api/admin/annotations/ann_nope/suppress", json={"reason": "x"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"

    anon = anon_client()
    assert anon.get(f"/api/admin/articles/{art}/annotations").status_code == 401
    assert anon.post(f"/api/admin/annotations/{ann}/suppress",
                     json={"reason": "x"}).status_code == 401

    del admin.headers["X-CSRF"]
    assert admin.post(f"/api/admin/annotations/{ann}/suppress",
                      json={"reason": "x"}).status_code == 403
    assert one("SELECT valid FROM annotation_occurrences WHERE id = %s", ann)["valid"] is True

    assert admin.get("/api/admin/articles/art_missing/annotations").status_code == 404
