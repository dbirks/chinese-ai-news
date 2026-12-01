"""D-031 (owner, 2026-11-30): a name's card carries a short intro written from a web search (and Wikipedia when
there is a page), checked against the article's context because two people can share one name; names US readers
already know (Anthropic…) are not underlined; podcasts and products get intros too.

Search answers come from a fixture SearXNG JSON endpoint; all content is obviously synthetic.
"""
from __future__ import annotations

import json

import pytest

from cain import config
from cain.entities import websearch, wikipedia

from .conftest import rows, scalar
from .test_ac_annotations import doc_for, full_source, script_summary_entities

PERSON = "示例人物乙"
PARAS = [f"{PERSON}表示，示例云公司将继续投入合成的示例模型研发，这只是虚构的示例文字。",
         "示例播客《示例闲聊》本期讨论了 Anthropic 的示例案例，示例数据均为虚构。"]
NAMESAKE = {"title": "Sample Person B (scientist) — Example Encyclopedia", "url": "https://example.test/scientist",
            "content": "Sample Person B is a fictional computer scientist at Example University."}
MATCH = {"title": "Sample Person B, Example Cloud executive", "url": "https://example.test/executive",
         "content": "Sample Person B is a fictional chief technology officer of Example Cloud."}
INTRO = "Sample Person B is a fictional chief technology officer of Example Cloud, which builds sample models."


@pytest.fixture
def search(web, monkeypatch):
    monkeypatch.setattr(config.settings(), "entity_profiles", True)
    monkeypatch.setattr(config.settings(), "search_url", web.url(""))
    monkeypatch.setattr(websearch, "_cfg", lambda: {"search_min_interval_s": 0})
    monkeypatch.setattr(wikipedia, "_base", lambda lang: web.url(f"/{lang}"))  # no page: fixture 404

    def serve(results: list[dict]) -> None:
        web.raw("/search", json.dumps({"results": results}).encode(), "application/json")
    return serve


def _publish(pipe, fake, slug: str, title: str, entities: list[dict]) -> None:
    script_summary_entities(fake, title, entities)
    full_source(pipe, f"src_{slug}", slug, title, PARAS)
    pipe.drain()


def _cards(doc, surface):
    return [a for a in doc["annotations"] if a["surface"] == surface]


def _seen_prompts(fake) -> list[str]:
    seen: list[str] = []
    queued = fake.script.get("EntityProfileOutput") or []

    def gen(user, rng):
        seen.append(user)
        return queued.pop(0) if queued else {"same_entity": "unsure", "summary_en": "", "familiarity": "niche"}
    fake.script.pop("EntityProfileOutput", None)
    fake.generators["EntityProfileOutput"] = gen
    return seen


def test_namesake_is_told_apart_by_the_article_context(pipe, client, fake, search):
    search([NAMESAKE, MATCH])
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "familiarity": "niche", "summary_en": INTRO,
                                           "source_ids": ["r2"], "name_en": "Sample Person B"}]
    seen = _seen_prompts(fake)
    title = "示例云公司高管示例人物乙谈示例模型"
    _publish(pipe, fake, "ctx", title, [{"surface": PERSON, "kind": "person", "name_en": "Sample Person B",
                                         "role": "quoted"}])

    assert seen and NAMESAKE["url"] in seen[0] and MATCH["url"] in seen[0], "the model sees every search result"
    assert title in seen[0], "and the article context to tell namesakes apart"
    cards = _cards(doc_for(client, title), PERSON)
    assert cards, "the name is underlined in the Chinese text"
    background = cards[0]["entity"]["background"]
    assert background["text_en"] == INTRO
    assert [s["url"] for s in background["sources"]] == [MATCH["url"]], "cites the matching source, not the namesake"
    assert background["source_lang"] == "web"


def test_same_name_in_another_article_is_checked_again(pipe, client, fake, search):
    """An auto profile is never attached by name alone: each article's mention gets its own context check."""
    search([NAMESAKE, MATCH])
    fake.script["EntityProfileOutput"] = [
        {"same_entity": "yes", "familiarity": "niche", "summary_en": INTRO, "source_ids": ["r2"]},
        {"same_entity": "unsure", "familiarity": "niche", "summary_en": ""},
    ]
    person = [{"surface": PERSON, "kind": "person", "role": "quoted"}]
    _publish(pipe, fake, "a1", "示例云公司高管示例人物乙谈示例模型", person)
    _publish(pipe, fake, "a2", "示例大学学者示例人物乙谈示例研究", person)
    assert scalar("SELECT count(*) FROM processing_runs WHERE stage = 'profile_entities'") == 2
    assert _cards(doc_for(client, "示例大学学者示例人物乙谈示例研究"), PERSON) == [], \
        "D-034: an unsure name is not underlined at all — no card that can only say 'no context'"


def test_well_known_names_are_not_underlined_or_looked_up(pipe, client, fake, search):
    search([MATCH])
    title = "示例播客谈 Anthropic 示例案例"
    _publish(pipe, fake, "wk", title, [{"surface": "Anthropic", "kind": "organization", "role": "subject"}])
    assert not _cards(doc_for(client, title), "Anthropic")
    assert not rows("SELECT id FROM processing_runs WHERE stage = 'profile_entities'")
    assert scalar("SELECT count(*) FROM article_entities WHERE surface = 'Anthropic' AND well_known") == 1


def test_model_marks_household_names_and_they_lose_the_underline(pipe, client, fake, search):
    search([MATCH])
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "familiarity": "household", "summary_en": INTRO,
                                           "source_ids": ["r1"]}]
    title = "示例云公司高管示例人物乙谈示例模型"
    _publish(pipe, fake, "hh", title, [{"surface": PERSON, "kind": "person", "role": "quoted"}])
    assert not _cards(doc_for(client, title), PERSON)
    assert scalar("SELECT count(*) FROM entities") == 0


def test_podcast_gets_an_underline_and_an_intro(pipe, client, fake, search):
    search([{"title": "Sample Chat podcast", "url": "https://example.test/podcast",
             "content": "Sample Chat is a fictional Taiwanese podcast about technology."}])
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "familiarity": "niche",
                                           "summary_en": "Sample Chat is a fictional Taiwanese tech podcast.",
                                           "source_ids": ["r1"], "name_en": "Sample Chat"}]
    title = "示例播客示例闲聊本期节目"
    _publish(pipe, fake, "pod", title, [{"surface": "示例闲聊", "kind": "project", "role": "mentioned"}])
    cards = _cards(doc_for(client, title), "示例闲聊")
    assert cards and cards[0]["layer"] == "zh"
    assert cards[0]["entity"]["background"]["text_en"].startswith("Sample Chat is")


def test_no_search_configured_means_no_web_lookup(pipe, client, fake, search, monkeypatch):
    monkeypatch.setattr(config.settings(), "search_url", "")
    title = "示例云公司高管示例人物乙谈示例模型"
    _publish(pipe, fake, "off", title, [{"surface": PERSON, "kind": "person", "role": "quoted"}])
    assert not rows("SELECT id FROM processing_runs WHERE stage = 'profile_entities'")


def test_listed_names_lose_the_underline_even_past_the_per_article_cap(pipe, client, fake, search, monkeypatch):
    from cain.pipeline import profile_entities

    cfg = dict(profile_entities._cfg(), max_per_article=1)
    monkeypatch.setattr(profile_entities, "_cfg", lambda: cfg)
    search([MATCH])
    title = "示例云公司高管示例人物乙谈 Anthropic"
    _publish(pipe, fake, "cap", title, [{"surface": PERSON, "kind": "person", "role": "quoted"},
                                         {"surface": "Anthropic", "kind": "organization", "role": "mentioned"}])
    assert scalar("SELECT count(*) FROM article_entities WHERE surface = 'Anthropic' AND well_known") == 1
    assert not _cards(doc_for(client, title), "Anthropic")


def test_english_underline_uses_the_translations_spelling(pipe, client, fake, search):
    """The summary and the model may spell a Chinese name differently from the translation ("Shi-Li Lin" vs the
    text's "Lin Shili"): the intro still reaches the English underline through the pinyin spelling."""
    search([MATCH])
    fake.script["EntityProfileOutput"] = [{"same_entity": "yes", "familiarity": "niche", "summary_en": INTRO,
                                           "source_ids": ["r1"], "name_en": "Shi-Li Lin"}]
    title = "示例云公司高管林示例谈示例模型"
    script_summary_entities(fake, title, [{"surface": "林示例", "kind": "person", "name_en": "Shili Lin",
                                           "role": "quoted"}])
    full_source(pipe, "src_spell", "spell", title, ["林示例（Lin Shili）表示，这只是虚构的示例文字。"])
    pipe.drain()
    en = [a for a in doc_for(client, title)["annotations"] if a["layer"] == "en" and a["surface"] == "Lin Shili"]
    assert en, "the translation's spelling is underlined"
    assert en[0]["entity"]["background"]["text_en"] == INTRO
