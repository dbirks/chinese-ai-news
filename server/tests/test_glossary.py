"""Tests for glossary seed, pinyin utilities, lookup, search, text scan, and featured word."""
from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta

import yaml

from cain import db
from cain.db import Jsonb
from cain.glossary import featured, lookup, pinyin, seed
from cain.ids import new_id


def test_pinyin_utils():
    assert pinyin.plain("tuīlǐ") == "tuili"
    assert pinyin.plain("dà yǔyán móxíng") == "dayuyanmoxing"
    assert pinyin.plain("qiǎ bózi") == "qiabozi"
    assert pinyin.plain("bèi'àn") == "beian"
    assert pinyin.plain("lǜsè") == "lvse"
    assert pinyin.plain("LǙ") == "lv"
    assert pinyin.numbered("tuī lǐ") == "tui1 li3"
    suggested = pinyin.suggest("人工智能")
    assert "rén" in suggested and "néng" in suggested


def test_seed_idempotent_and_update(clean_db, tmp_path):
    first = seed.load_seed()
    assert first["inserted"] >= 70
    assert first["updated"] == 0
    assert first["unchanged"] == 0

    second = seed.load_seed()
    assert second == {"inserted": 0, "updated": 0, "unchanged": first["inserted"]}

    # Verify key seed entries & polyphones
    items, _ = lookup.search("推理")
    tuili = next(x for x in items if x["simplified"] == "推理")
    assert tuili["pinyin"] == "tuīlǐ"
    assert len(tuili["senses"]) == 2
    assert all(s["example_kind"] == "generated_example" for s in tuili["senses"] if s["example_zh"])

    qia_items, _ = lookup.search("卡脖子")
    assert qia_items[0]["pinyin"] == "qiǎ bózi"

    # Update via a custom YAML: updates only the modified entry, leaves missing entries intact
    subset_yaml = tmp_path / "glossary.yaml"
    subset_yaml.write_text(
        yaml.safe_dump(
            {
                "entries": [
                    {
                        "simplified": "推理",
                        "pinyin": "tuīlǐ",
                        "category": "technical",
                        "senses": [
                            {"english": "Inference (updated)", "example_kind": "generated_example"},
                        ],
                    }
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    res = seed.load_seed(subset_yaml)
    assert res == {"inserted": 0, "updated": 1, "unchanged": 0}

    with db.conn() as c:
        total = c.execute("SELECT count(*) AS n FROM glossary_entries").fetchone()["n"]
        ver = c.execute("SELECT version FROM glossary_entries WHERE simplified = '推理'").fetchone()["version"]
    assert total == first["inserted"]  # entries removed from YAML are not deleted
    assert ver == 2
    updated_tuili = lookup.get_entry(tuili["id"])
    assert len(updated_tuili["senses"]) == 1
    assert updated_tuili["senses"][0]["english"] == "Inference (updated)"


def test_search_and_pagination(clean_db):
    seed.load_seed()

    for query in ("suanli", "算", "compute", "suànlì"):
        items, _ = lookup.search(query)
        assert any(it["simplified"] == "算力" for it in items), f"missing 算力 for query {query!r}"
        assert items[0]["simplified"] == "算力"

    # Candidate entries are excluded from search
    cand_id = new_id("gls")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status, source)
            VALUES (%s, '候选词', 'hòuxuǎncí', 'houxuanci', 'vocab', 'candidate', 'generated')
            """,
            (cand_id,),
        )
    cand_items, _ = lookup.search("候选词")
    assert cand_items == []

    # Cursor pagination
    page1, cursor1 = lookup.search("", category="technical", limit=5)
    assert len(page1) == 5
    assert cursor1 is not None
    page2, _ = lookup.search("", category="technical", limit=5, cursor=cursor1)
    assert len(page2) == 5
    assert {x["id"] for x in page1}.isdisjoint({x["id"] for x in page2})


def test_get_entry_redirect_and_retired(clean_db):
    seed.load_seed()
    target = lookup.search("算力")[0][0]

    # Build a 3-hop redirect chain and a retired standalone entry
    hop3 = new_id("gls")
    hop2 = new_id("gls")
    hop1 = new_id("gls")
    retired_id = new_id("gls")
    with db.conn() as c:
        c.execute(
            """
            INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status, redirect_to)
            VALUES
              (%s, '旧词三', 'jiùcí sān', 'jiucisan', 'vocab', 'retired', %s),
              (%s, '旧词二', 'jiùcí èr', 'jiucier', 'vocab', 'retired', %s),
              (%s, '旧词一', 'jiùcí yī', 'jiuciyi', 'vocab', 'retired', %s),
              (%s, '退役词', 'tuìyìcí', 'tuiyici', 'vocab', 'retired', NULL)
            """,
            (hop3, target["id"], hop2, hop3, hop1, hop2, retired_id),
        )

    resolved = lookup.get_entry(hop1)
    assert resolved is not None
    assert resolved["id"] == target["id"]
    assert resolved["simplified"] == "算力"

    # Max 5 hops cap: 6th hop is not followed
    h6_target = target["id"]
    chain_ids = [new_id("gls") for _ in range(6)]
    with db.conn() as c:
        prev = h6_target
        for cid in reversed(chain_ids):
            c.execute(
                """
                INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status, redirect_to)
                VALUES (%s, %s, 'x', 'x', 'vocab', 'retired', %s)
                """,
                (cid, f"链_{cid[-4:]}", prev),
            )
            prev = cid
    capped = lookup.get_entry(chain_ids[0])
    assert capped is not None
    assert capped["id"] == chain_ids[5]

    # Retired entry without redirect still resolves (SAVE-05)
    retired = lookup.get_entry(retired_id)
    assert retired is not None
    assert retired["status"] == "retired"
    assert lookup.get_entry("gls_nonexistent") is None


def test_find_in_text_offsets_and_longest_match(clean_db):
    seed.load_seed()
    # Add overlapping subterms as approved entries to verify leftmost-longest behavior
    with db.conn() as c:
        for term, py in (("语言", "yǔyán"), ("模型", "móxíng")):
            c.execute(
                """
                INSERT INTO glossary_entries (id, simplified, pinyin, pinyin_plain, category, status)
                VALUES (%s, %s, %s, %s, 'vocab', 'approved')
                """,
                (new_id("gls"), term, py, pinyin.plain(py)),
            )
    lookup.invalidate_cache()

    text = "我们讨论大语言模型的推理和算力"
    matches = lookup.find_in_text(text)
    matched_terms = [text[s:e] for s, e, _ in matches]
    assert matched_terms == ["大语言模型", "推理", "算力"]
    assert "语言" not in matched_terms
    assert "模型" not in matched_terms

    # Verify code-point offsets when supplementary/emoji characters precede terms
    emoji_text = "🚀開源996与1996年的算力"
    emoji_matches = lookup.find_in_text(emoji_text)
    assert [emoji_text[s:e] for s, e, _ in emoji_matches] == ["開源", "996", "算力"]


def test_featured_word_fallback_determinism_and_no_repeat(clean_db):
    seed.load_seed()
    day0 = date(2026, 11, 28)

    pick1 = featured.pick_for_day(day0)
    assert pick1["day"] == "2026-11-28"
    assert pick1["reason"] == "fallback_reuse"
    assert pick1["article_id"] is None
    assert pick1["entry"] is not None

    # Idempotent on same day
    pick2 = featured.pick_for_day(day0)
    assert pick2 == pick1

    # Deterministic across clean DB for same day
    with db.conn() as c:
        c.execute("DELETE FROM featured_words WHERE day = %s", (day0,))
    pick3 = featured.pick_for_day(day0)
    assert pick3 == pick1

    # No repeat within 30 days across 10 consecutive days (>= 40 entries exist)
    seen_ids: list[str] = [pick3["entry"]["id"]]
    for offset in range(1, 10):
        res = featured.pick_for_day(day0 + timedelta(days=offset))
        seen_ids.append(res["entry"]["id"])
    assert len(set(seen_ids)) == 10


def test_featured_word_recent_article_and_override(clean_db):
    seed.load_seed()
    day = date(2026, 11, 28)
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

    suanli = lookup.search("算力")[0][0]
    tuili = lookup.search("推理")[0][0]
    hash_a = hashlib.sha256(f"{day.isoformat()}{suanli['id']}".encode()).hexdigest()
    hash_b = hashlib.sha256(f"{day.isoformat()}{tuili['id']}".encode()).hexdigest()
    expected_entry = suanli if hash_a < hash_b else tuili

    with db.conn() as c:
        c.execute(
            """
            INSERT INTO sources (id, name, homepage, source_type, adapter, enabled)
            VALUES ('src_test', 'Example Lab', 'https://example.invalid', 'lab', 'rss', true)
            """
        )
        # Insert two published articles (older and newer) referencing expected_entry
        art_old = new_id("art")
        rev_old = new_id("rev")
        pub_old = new_id("pub")
        art_new = new_id("art")
        rev_new = new_id("rev")
        pub_new = new_id("pub")

        for art_id, rev_id, pub_id, pub_at in (
            (art_old, rev_old, pub_old, now - timedelta(days=3)),
            (art_new, rev_new, pub_new, now - timedelta(hours=2)),
        ):
            c.execute(
                """
                INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title, published_at, status)
                VALUES (%s, 'src_test', %s, %s, 'Sample Article', %s, 'published')
                """,
                (art_id, f"https://example.invalid/{art_id}", art_id, pub_at),
            )
            c.execute(
                """
                INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title, extraction_scope, parser_version, rights_mode)
                VALUES (%s, %s, 1, %s, 'Sample Article', 'feed_excerpt', 'test', 'summary_only')
                """,
                (rev_id, art_id, rev_id),
            )
            c.execute(
                """
                INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason, public_doc, published_at)
                VALUES (%s, %s, %s, 'summary_only', 'test', %s, %s)
                """,
                (pub_id, art_id, rev_id, Jsonb({"id": art_id}), pub_at),
            )
            c.execute(
                "UPDATE articles SET current_revision_id = %s, current_snapshot_id = %s WHERE id = %s",
                (rev_id, pub_id, art_id),
            )

        # Annotate both suanli and tuili on old & new articles
        for art_rev, entry in ((rev_old, expected_entry), (rev_new, suanli), (rev_new, tuili)):
            c.execute(
                """
                INSERT INTO annotation_occurrences
                  (id, revision_id, artifact_type, artifact_id, segment_id, start_cp, end_cp, surface, surface_hash, kind, glossary_entry_id, valid)
                VALUES (%s, %s, 'source_segment', 'seg1', 'seg1', 0, 2, %s, %s, 'term', %s, true)
                """,
                (new_id("ann"), art_rev, entry["simplified"], entry["id"], entry["id"]),
            )

    picked = featured.pick_for_day(day)
    assert picked["reason"] == "recent_article"
    assert picked["entry"]["id"] == expected_entry["id"]
    assert picked["article_id"] == art_new

    # Editor override writes featured_words and editorial_actions
    other = tuili if expected_entry["id"] == suanli["id"] else suanli
    overridden = featured.override(day, other["id"], actor="editor@example", reason="Timely discussion")
    assert overridden["reason"] == "editor_override"
    assert overridden["entry"]["id"] == other["id"]
    assert overridden["article_id"] is None

    with db.conn() as c:
        act = c.execute(
            "SELECT actor, action, target_type, target_id, reason FROM editorial_actions WHERE target_id = %s",
            (day.isoformat(),),
        ).fetchone()
    assert act == {
        "actor": "editor@example",
        "action": "feature_word",
        "target_type": "featured_word",
        "target_id": day.isoformat(),
        "reason": "Timely discussion",
    }
