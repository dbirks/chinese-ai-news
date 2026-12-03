"""D-033 (owner, 2026-12-01): the two extras a published page can still gain — the Chinese headline
split into words with pinyin and a gloss, and the Voices pull quote copied verbatim out of our own
translation. Each is one versioned model call per revision, is stored in `article_extras` with its
run, and is only projected while it still matches the text a reader is shown.

Everything here is obviously synthetic (示例… / "Example Lab"); no real people, quotes or outlets.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

from cain import db

from .conftest import rfc822, rows, scalar
from .test_ac_annotations import doc_for

# ─────────────────────────────── synthetic content ───────────────────────────────
GLOSS_TITLE = "示例笔记：推理成本的三次尝试"
GLOSS_PARAS = [
    "工程师在示例实验室记录了他压低单次推理价格的三次尝试，数字均为示例。",
    "第二次尝试换了批处理策略，作者强调这只是这台示例集群上的结果。",
    "文末提醒读者，换一批硬件之后这些数字可能完全不同，不能当作结论。",
]
#: a split that spells GLOSS_TITLE exactly, punctuation and order included
GLOSS_WORDS = [
    {"zh": "示例", "pinyin": "shìlì", "en": "sample"},
    {"zh": "笔记", "pinyin": "bǐjì", "en": "notes"},
    {"zh": "：", "pinyin": None, "en": None},
    {"zh": "推理", "pinyin": "tuīlǐ", "en": "inference"},
    {"zh": "成本", "pinyin": "chéngběn", "en": "cost"},
    {"zh": "的", "pinyin": "de", "en": "of"},
    {"zh": "三次", "pinyin": "sāncì", "en": "three"},
    {"zh": "尝试", "pinyin": "chángshì", "en": "attempts"},
]

VOICE_TITLE = "示例专栏：开源不能只看许可证"
VOICE_AUTHOR = "示例作者甲"
VOICE_PARAS = [
    "示例作者甲认为，开源的价值在于代码可以被任何人检验，而不在于许可证上写了什么。",
    "这位示例实验室的工程师说，团队自己踩过的坑是文档，而不是法律文本。",
    "他在结尾提醒，这些判断只来自示例项目，读者不必照搬。",
]
ROLE = "Engineer, Example Lab"

NEWS_TITLE = "示例实验室发布新的示例模型"
NEWS_PARAS = [
    "示例实验室公布了新的示例模型，团队提供了基准分数和训练细节。",
    "发布材料说明权重将在下周放出，示例数据均为虚构。",
    "文末列出了评测设置，没有给出对比结论。",
]

_TRANSLATION = re.compile(r"TRANSLATION:\n<<<ARTICLE[^\n]*>>>\n(.*?)\n<<<END ARTICLE>>>", re.DOTALL)
_TITLE_BLOCK = re.compile(r"TITLE:\n<<<ARTICLE[^\n]*>>>\n(.*?)\n<<<END ARTICLE>>>", re.DOTALL)
_SENTENCE = re.compile(r"[^。！？]*[。！？]")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _publish(pipe, fake, slug: str, title: str, paras: list[str], *, author: str | None = None, rights: str = "full"):
    """One owned-fixture story through the real pipeline until the queue is idle."""
    pipe.source(f"d33_{slug}", rights_mode=rights, rights_basis="owned_fixture",
                items=[{"slug": slug, "title": title, "paragraphs": paras, "author": author,
                        "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])
    return pipe.drain()


def script_title_gloss(fake, words: list[dict]) -> None:
    fake.script["TitleGlossOutput"] = [{"words": words}]


def split_every_title(fake) -> None:
    """A split that always fits the headline it was shown: one token per character."""

    def gen(user, rng):
        match = _TITLE_BLOCK.search(user)
        title = match.group(1) if match else ""
        return {"words": [{"zh": ch, "pinyin": "shìlì" if _HAN.fullmatch(ch) else None,
                           "en": "sample" if _HAN.fullmatch(ch) else None} for ch in title]}

    fake.generators["TitleGlossOutput"] = gen


def quote_the_translation(fake, *, role: str | None = ROLE, answers: list[dict] | None = None):
    """A voice_quote answer taken from what the model was actually shown (like a model that obeys)."""
    seen: list[str] = []

    def gen(user, rng):
        seen.append(user)
        if answers:
            return answers.pop(0)
        text = (_TRANSLATION.search(user).group(1) if _TRANSLATION.search(user) else "")
        sentences = [s.strip() for s in _SENTENCE.findall(text) if len(s.strip()) > 8]
        pick = sentences[-1] if len(sentences) > 1 else (sentences[0] if sentences else text[:200])
        return {"quote": pick, "author_role": role}

    fake.generators["VoiceQuoteOutput"] = gen
    return seen


def extras(kind: str) -> list[dict]:
    return rows("SELECT x.data, x.run_id, r.stage FROM article_extras x "
                "LEFT JOIN processing_runs r ON r.id = x.run_id WHERE x.kind = %s", kind)


# ─────────────────────────────── the glossed headline ───────────────────────────────


def test_a_chinese_headline_is_split_into_words_on_the_page(pipe, client, fake):
    script_title_gloss(fake, GLOSS_WORDS)
    _publish(pipe, fake, "gloss", GLOSS_TITLE, GLOSS_PARAS)

    stored = extras("title_words")
    assert len(stored) == 1, "one gloss per revision"
    assert stored[0]["data"] == {"words": GLOSS_WORDS}
    assert stored[0]["stage"] == "title_gloss", "provenance points at the stage's own run"

    doc = doc_for(client, GLOSS_TITLE)
    assert [w["zh"] for w in doc["title_gloss"]["words"]] == [w["zh"] for w in GLOSS_WORDS]
    assert doc["title_gloss"]["words"][0] == {"zh": "示例", "pinyin": "shìlì", "en": "sample"}
    assert doc["title_gloss"]["words"][2] == {"zh": "：", "pinyin": None, "en": None}, \
        "punctuation stays its own token with nothing invented next to it"
    assert doc["title_gloss"]["made_by"], "the gloss says which model made it"
    assert "".join(w["zh"] for w in doc["title_gloss"]["words"]) == GLOSS_TITLE


def test_a_split_that_does_not_spell_the_title_is_never_shown(pipe, client, fake):
    wrong = [w for w in GLOSS_WORDS if w["zh"] != "示例"]  # drops a word: the tokens no longer spell it
    script_title_gloss(fake, wrong)
    _publish(pipe, fake, "wrong", GLOSS_TITLE, GLOSS_PARAS)

    assert extras("title_words") == [], "a split that mispells the title is not stored"
    assert rows("SELECT id FROM jobs WHERE kind = 'title_gloss' AND state = 'succeeded'"), \
        "a refused split is a normal outcome, not a dead job"
    assert scalar("SELECT count(*) FROM processing_runs WHERE stage = 'title_gloss'") == 1, \
        "the call was made and recorded, it was simply refused"
    assert doc_for(client, GLOSS_TITLE)["title_gloss"] is None
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'title_gloss'") == 1, \
        "and the stage is not asked again for the same prompt version"


def test_a_story_without_chinese_in_its_title_is_never_asked(pipe, client, fake):
    """A Latin headline needs no word gloss, even on a Chinese story that uses one."""
    latin_title = "Example Lab notes on inference cost"
    _publish(pipe, fake, "notitle", latin_title, GLOSS_PARAS)

    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'title_gloss'") == 0
    doc = doc_for(client, latin_title)
    assert doc["mode"] == "full", "the story itself published normally"
    assert doc["title_gloss"] is None


# ─────────────────────────────── the Voices pull quote ───────────────────────────────


def test_a_verbatim_sentence_becomes_the_pull_quote(pipe, client, fake):
    seen = quote_the_translation(fake)
    _publish(pipe, fake, "voice", VOICE_TITLE, VOICE_PARAS, author=VOICE_AUTHOR)

    stored = extras("voice_quote")
    assert len(stored) == 1 and stored[0]["stage"] == "voice_quote"
    assert stored[0]["data"]["author_role"] == ROLE, "the article states this role, so it may be shown"
    assert seen and all("NOTE:" not in s for s in seen), "the first answer was usable"

    doc = doc_for(client, VOICE_TITLE)
    quote = doc["pull_quote"]
    assert quote and len(quote) <= 200
    assert any(quote in str(seg.get("en") or "") for seg in doc["reading"]["segments"]), \
        "the pull quote is a slice of the English the reader is shown"
    assert doc["author_role"] == ROLE

    card = next(c for c in client.get("/api/voices").json()["items"] if c["id"] == doc["id"])
    assert card["pull_quote"] == quote and card["author_role"] == ROLE, "the Voices card carries it too"


def test_a_quote_that_is_not_verbatim_is_dropped_after_one_more_try(pipe, client, fake):
    invented = "Open source means anyone can read the code, not what the licence says."
    seen = quote_the_translation(fake, answers=[{"quote": invented, "author_role": ROLE},
                                                {"quote": invented, "author_role": ROLE}])
    _publish(pipe, fake, "liar", VOICE_TITLE, VOICE_PARAS, author=VOICE_AUTHOR)

    assert len(seen) == 2 and "NOTE:" not in seen[0] and "NOTE:" in seen[1], \
        "the second call states what was wrong with the first"
    assert invented in seen[1], "and names the quote it refused"
    stored = extras("voice_quote")
    assert len(stored) == 1
    assert stored[0]["data"]["quote"] == "", "a sentence the translation does not contain is not shipped"
    assert stored[0]["data"]["author_role"] == ROLE, "the role was stated, so it survives"
    assert scalar("SELECT count(*) FROM processing_runs WHERE stage = 'voice_quote'") == 2

    doc = doc_for(client, VOICE_TITLE)
    assert doc["pull_quote"] is None, "no pull quote rather than an invented one"
    assert doc["author_role"] == ROLE


def test_a_story_that_is_not_a_voice_is_never_asked_for_a_quote(pipe, client, fake):
    _publish(pipe, fake, "news", NEWS_TITLE, NEWS_PARAS)

    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'voice_quote'") == 0
    assert scalar("SELECT count(*) FROM processing_runs WHERE stage = 'voice_quote'") == 0
    doc = doc_for(client, NEWS_TITLE)
    assert doc["pull_quote"] is None and doc["author_role"] is None
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'title_gloss'") == 1, \
        "the headline gloss is not limited to Voices"


def test_an_untranslated_story_waits_for_its_translation(pipe, client, fake):
    """A link_only source publishes nothing, so there is no English text to quote (RIGHTS-02, D-038)."""
    pipe.source("d33_limited", rights_mode="link_only", rights_basis="unknown",
                items=[{"slug": "limited", "title": VOICE_TITLE, "paragraphs": VOICE_PARAS}])
    pipe.drain()

    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'voice_quote'") == 0
    assert extras("voice_quote") == []


# ─────────────────────────────── `cain extras backfill` ───────────────────────────────


def _pretend_pre_d033() -> None:
    """Drop what these two stages made, as if the stories had gone out before D-033."""
    with db.conn() as c:
        c.execute("DELETE FROM article_extras")
        c.execute("""DELETE FROM job_attempts WHERE job_id IN
                     (SELECT id FROM jobs WHERE kind IN ('title_gloss', 'voice_quote'))""")
        c.execute("DELETE FROM jobs WHERE kind IN ('title_gloss', 'voice_quote')")


def _cli(*args: str) -> dict:
    from typer.testing import CliRunner

    from cain.cli import app

    result = CliRunner().invoke(app, ["extras", "backfill", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_backfill_queues_only_the_extras_that_are_missing(pipe, client, fake):
    split_every_title(fake)
    quote_the_translation(fake)
    _publish(pipe, fake, "old1", GLOSS_TITLE, GLOSS_PARAS)
    _publish(pipe, fake, "old2", VOICE_TITLE, VOICE_PARAS, author=VOICE_AUTHOR)
    assert len(extras("title_words")) == 2 and len(extras("voice_quote")) == 1
    _pretend_pre_d033()

    data = _cli("--days", "2", "--json")
    assert data["articles"] == 2, "both stories were published inside the window"
    assert data["by_kind"] == {"title_words": 2, "voice_quote": 1}, "only the Voices story is quotable"
    assert data["enqueued"] == 3
    jobs = rows("SELECT resource, priority FROM jobs WHERE kind IN ('title_gloss','voice_quote')")
    assert jobs and all(j["resource"] == "model:flash" and j["priority"] == 30 for j in jobs), jobs
    # queued on their model's bucket, below the pipeline's own stages

    pipe.drain()
    assert len(extras("title_words")) == 2, "the glosses are back"
    assert len(extras("voice_quote")) == 1 and extras("voice_quote")[0]["data"]["quote"]

    again = _cli("--days", "2", "--json")
    assert again["enqueued"] == 0, "a story that already has both extras is not asked again"


def test_backfill_can_run_one_kind_and_refuses_a_bad_one(pipe, client, fake):
    quote_the_translation(fake)
    _publish(pipe, fake, "pick", VOICE_TITLE, VOICE_PARAS, author=VOICE_AUTHOR)
    _pretend_pre_d033()

    data = _cli("--days", "2", "--kind", "voice_quote", "--json")
    assert data["by_kind"] == {"voice_quote": 1}
    assert scalar("SELECT count(*) FROM jobs WHERE kind = 'title_gloss'") == 0

    from typer.testing import CliRunner

    from cain.cli import app

    bad = CliRunner().invoke(app, ["extras", "backfill", "--days", "2", "--kind", "nope"])
    assert bad.exit_code == 1
