"""Checks for entity names in the reading layers."""
from cain.pipeline.annotate import _reading_names
from cain.pipeline.schemas import StructuredSummary
from cain.prompts import load


def test_summary_name_and_prompt():
    summary = StructuredSummary.model_validate({
        "title_en": "Sample", "input_scope": "full_text", "tldr": [],
        "entities": [{"surface": "示例人物", "kind": "person", "name_en": "A" * 90}],
    })
    assert summary.entities[0].name_en == "A" * 80
    assert load("summarize").version == 5  # D-035 pins summarize.v5 (faithful headline, no added hedges)


def test_reading_names_avoid_terms_and_match_word_boundaries():
    mentions = [{"surface": "示例人物", "name_en": "Sample Person", "kind": "person"}]
    texts = {"rev:s1": "示例人物在这里", "rev:s2": "示例人物在这里"}
    translation = {"id": "trn", "segments": [
        {"source_segment_ids": ["rev:s1"], "text": "Sample Person speaks."},
        {"source_segment_ids": ["rev:s2"], "text": "A Sample Personification."},
    ]}
    terms = [{"artifact_type": "source_segment", "segment_id": "rev:s1",
              "start_cp": 0, "end_cp": 4}]
    rows = _reading_names("rev", mentions, texts, translation, terms)
    assert [(r["artifact_type"], r["segment_id"]) for r in rows] == [
        ("source_segment", "rev:s2"), ("translation", "rev:s1")]


def _page(title: str, body: str, *, categories: str = "") -> str:
    return (f'<html><head><link rel="canonical" href="https://zh.wikipedia.org/wiki/{title}">'
            f'<script>RLCONF={{"wgCategories":[{categories}]}};</script></head><body>'
            f'<h1 id="firstHeading">{title}</h1><div class="mw-parser-output">'
            f'<p class="mw-empty-elt"></p><p>{body}<sup>[1]</sup></p><p>Second paragraph (sample).</p></div></body></html>')


def test_parse_article_keeps_the_lead_and_rejects_disambiguation_and_stubs():
    from cain.entities.wikipedia import parse_article

    page = parse_article(_page("示例人物", "示例人物是一位虚构的示例律师，只存在于合成测试数据中。[2]"),
                         lang="zh", fallback_url="http://x/wiki/a")
    assert page is not None and page.title == "示例人物" and page.lang == "zh"
    assert page.url == "https://zh.wikipedia.org/wiki/示例人物"
    assert "[1]" not in page.extract and "[2]" not in page.extract and page.extract.startswith("示例人物是")
    assert parse_article(_page("示例重名", "示例重名可以指以下多位虚构的示例人物，均为合成数据。",
                               categories='"消歧义"'), lang="zh", fallback_url="u") is None
    assert parse_article(_page("短", "太短"), lang="zh", fallback_url="u") is None


def test_pinyin_name_fallback_for_older_summaries():
    from cain.pipeline.annotate import pinyin_person_name

    assert pinyin_person_name({"surface": "林發立", "kind": "person"}) == "Lin Fali"
    assert pinyin_person_name({"surface": "示例机构", "kind": "organization"}) is None
    assert pinyin_person_name({"surface": "Sample", "kind": "person"}) is None


def test_background_text_is_english_only():
    from cain.publish.projection import english_only

    assert english_only("Sony (索尼) is a Japanese conglomerate.") == "Sony is a Japanese conglomerate."
    assert english_only("The Sample Institute (SI), abbreviated as 示例院, was founded in 1973.") == \
        "The Sample Institute (SI) was founded in 1973."
    assert english_only("Plain English.") == "Plain English."


def test_web_search_drops_engine_redirect_stubs(clean_db, monkeypatch):
    """Result URLs without a host (an engine's own redirect stub) are not usable citations."""
    import httpx

    from cain import config
    from cain.entities import websearch

    monkeypatch.setattr(config.settings(), "search_url", "http://search.invalid")
    monkeypatch.setattr(websearch, "_cfg", lambda: {"search_min_interval_s": 0})
    body = {"results": [{"title": "Stub", "url": "http:///go/v1/abc", "content": "x"},
                        {"title": "Real", "url": "https://example.test/a", "content": "Synthetic snippet."}]}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json=body))
    assert [r.url for r in websearch.search("示例 名字")] == ["https://example.test/a"]
    assert [r.url for r in websearch.search("示例 名字")] == ["https://example.test/a"]  # cached


def test_summarize_v5_headline_rule_forbids_added_hedges():
    """D-035: the English headline translates the original; a hedge appears only when the Chinese has one."""
    system = load("summarize").system
    assert "translate the ORIGINAL headline faithfully" in system
    for word in ("allegedly", "reportedly", "author argues"):
        assert word in system  # named as forbidden unless the original carries it
