"""D-030 (owner, 2026-11-30): names in an article are underlined, and a person's card carries a short background
taken only from a retrieved Wikipedia page, attached only when the model says the page is the same person.

Fixture Wikipedia pages are served by the local fixture server; content is obviously synthetic.
"""
from __future__ import annotations

from urllib.parse import quote

import pytest

from cain import config
from cain.entities import wikipedia

from .conftest import rows, scalar
from .test_ac_annotations import doc_for, full_source, script_summary_entities

NAME = "示例律师甲"
TITLE = "示例播客：示例律师甲谈示例著作权"
PARAS = [f"{NAME}表示，示例出版社应该先建立授权机制，这只是合成的示例文字。",
         "示例主持人认为这个话题值得继续讨论，示例数据均为虚构。"]
WIKI_TEXT = f"{NAME}是一位虚构的示例律师，只出现在本项目的合成测试数据中，从未真实存在。这一段文字是为了测试而编写的示例内容。"
BACKGROUND = "Sample Lawyer A is a fictional lawyer who exists only in this project's synthetic test data."


def _wiki_html(title: str, body: str, categories: str = "") -> bytes:
    return (f'<html><head><link rel="canonical" href="https://zh.wikipedia.org/wiki/{quote(title)}">'
            f'<script>RLCONF={{"wgCategories":[{categories}]}};</script></head><body>'
            f'<h1 id="firstHeading">{title}</h1><div class="mw-parser-output"><p>{body}</p></div></body></html>'
            ).encode()


@pytest.fixture
def wiki(web, monkeypatch):
    monkeypatch.setattr(config.settings(), "entity_profiles", True)
    monkeypatch.setattr(wikipedia, "_base", lambda lang: web.url(f"/{lang}"))

    def serve(lang: str, title: str, html: bytes) -> str:
        path = f"/{lang}/wiki/{quote(title, safe='')}"
        web.raw(path, html)
        return path
    return serve


def _publish(pipe, fake, slug: str, title: str) -> None:
    script_summary_entities(fake, title, [{"surface": NAME, "kind": "person", "name_en": "Sample Lawyer A",
                                           "role": "quoted"}])
    full_source(pipe, f"ent_{slug}", slug, title, PARAS)
    pipe.drain()


def _person_cards(doc):
    return [a for a in doc["annotations"] if a["kind"] == "person" and a["surface"] == NAME]


def test_same_person_page_attaches_a_cited_background(pipe, client, fake, wiki):
    wiki("zh", NAME, _wiki_html(NAME, WIKI_TEXT))
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "summary_en": BACKGROUND, "name_en": "Sample Lawyer A"}]
    _publish(pipe, fake, "yes", TITLE)

    doc = doc_for(client, TITLE)
    cards = _person_cards(doc)
    assert cards, "the name is underlined in the Chinese text"
    background = cards[0]["entity"]["background"]
    assert background["text_en"] == BACKGROUND
    assert background["source_url"].startswith("https://zh.wikipedia.org/wiki/")
    assert background["source_lang"] == "zh" and background["summarized_by"]
    assert scalar("SELECT count(*) FROM entities WHERE status = 'auto'") == 1


def test_unsure_or_disambiguation_never_attaches(pipe, client, fake, wiki):
    """D-034: no background means no underline — an unsure name is not worth a dead tap."""
    wiki("zh", NAME, _wiki_html(NAME, WIKI_TEXT))
    fake.script["EntityProfileOutput"] = [{"same_entity": "unsure", "summary_en": "", "name_en": None}]
    _publish(pipe, fake, "unsure", TITLE)
    assert _person_cards(doc_for(client, TITLE)) == []
    assert scalar("SELECT count(*) FROM entities") == 0


def test_disambiguation_page_skips_the_model(pipe, client, fake, wiki):
    wiki("zh", NAME, _wiki_html(NAME, f"{NAME}可以指以下多位虚构的示例人物，均为合成数据，仅供测试。", '"消歧义"'))
    _publish(pipe, fake, "dis", TITLE)
    assert scalar("SELECT count(*) FROM entities") == 0
    assert not rows("SELECT id FROM processing_runs WHERE stage = 'profile_entities'")


def test_two_articles_share_one_entity_for_one_page(pipe, client, fake, wiki):
    wiki("zh", NAME, _wiki_html(NAME, WIKI_TEXT))
    yes = {"same_entity": "yes", "summary_en": BACKGROUND, "name_en": "Sample Lawyer A"}
    fake.script["EntityProfileOutput"] = [dict(yes), dict(yes)]
    _publish(pipe, fake, "one", TITLE)
    second = "示例播客第二集：示例律师甲再谈授权"
    _publish(pipe, fake, "two", second)
    assert scalar("SELECT count(*) FROM entities") == 1
    for title in (TITLE, second):
        assert any((c["entity"] or {}).get("background") for c in _person_cards(doc_for(client, title)))


def test_backfill_reannotates_and_republishes_already_published_articles(pipe, client, fake, wiki, monkeypatch):
    """`cain entities backfill`: an article published before D-030 gets name underlines and its background."""
    from typer.testing import CliRunner

    from cain.cli import app

    wiki("zh", NAME, _wiki_html(NAME, WIKI_TEXT))
    monkeypatch.setattr(config.settings(), "entity_profiles", False)  # published "before" the feature
    _publish(pipe, fake, "old", TITLE)
    before = scalar("SELECT count(*) FROM publication_snapshots")
    assert scalar("SELECT count(*) FROM entities") == 0

    monkeypatch.setattr(config.settings(), "entity_profiles", True)
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "summary_en": BACKGROUND, "name_en": "Sample Lawyer A"}]
    result = CliRunner().invoke(app, ["entities", "backfill", "--days", "2", "--json"])
    assert result.exit_code == 0, result.output
    pipe.drain()
    assert scalar("SELECT count(*) FROM publication_snapshots") > before
    assert any((c["entity"] or {}).get("background") for c in _person_cards(doc_for(client, TITLE)))
