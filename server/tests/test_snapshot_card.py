"""publication_snapshots.card (migration 0008): the light copy list queries read.

It must carry every StoryCard field (so cards built from it equal cards built from public_doc) and
none of the heavy article-page keys (so list queries never detoast the reading text).
"""
from __future__ import annotations

from cain import db
from cain.api import schemas
from cain.db import Jsonb
from cain.ids import new_id
from cain.publish.projection import STORY_CARD_KEYS

HEAVY = ("reading", "annotations", "related", "entities", "tldr", "provenance", "title_gloss",
         "author_profile", "corrections")


def test_card_keeps_story_card_fields_and_drops_heavy_keys(clean_db):
    doc = {key: f"v-{key}" for key in STORY_CARD_KEYS}
    doc.update({"id": "art_card", "source": {"id": "src-x", "name": "Example Lab"}, "forms": ["news"],
                "topics": ["open_weights"], "teaser": ["Sample teaser."], "score": 0.5,
                "dither_seed": 1, "is_archival": False, "lead_appeal": 0.7, "body_chars": 2000,
                "discovered_at": "2026-01-01T00:00:00Z", "published_at": "2026-01-01T00:00:00Z"})
    for key in HEAVY:
        doc[key] = {"big": "x" * 5000}
    with db.conn() as c:
        c.execute("INSERT INTO sources (id, name, homepage, source_type, adapter, enabled, rights_mode)"
                  " VALUES ('src-x', 'Example Lab', 'https://example.org', 'independent_blog', 'rss',"
                  " true, 'full')")
        c.execute("INSERT INTO articles (id, source_id, canonical_url, url_fingerprint, original_title,"
                  " discovered_at, status) VALUES ('art_card', 'src-x', 'https://example.org/a', %s,"
                  " 'Synthetic', now(), 'published')", (new_id("fp"),))
        rev = new_id("rev")
        c.execute("INSERT INTO article_revisions (id, article_id, ordinal, content_hash, title,"
                  " extraction_scope, parser_version, rights_mode) VALUES (%s, 'art_card', 1, %s,"
                  " 'Synthetic', 'full_text', 'test', 'full')", (rev, new_id("h")))
        snap = new_id("pub")
        c.execute("INSERT INTO publication_snapshots (id, article_id, revision_id, mode, mode_reason,"
                  " public_doc) VALUES (%s, 'art_card', %s, 'full', 'fixture', %s)",
                  (snap, rev, Jsonb(doc)))
        card = c.execute("SELECT card FROM publication_snapshots WHERE id = %s", (snap,)).fetchone()["card"]
    assert not set(HEAVY) & set(card)
    assert set(STORY_CARD_KEYS) <= set(card)
    assert schemas.StoryCard.model_validate(card) == schemas.StoryCard.model_validate(doc)
