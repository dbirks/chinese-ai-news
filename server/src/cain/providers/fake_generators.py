"""Content-aware generators for the fake provider (tests/demos, ARCHITECTURE §5).

The FakeProvider's built-in auto-filler produces schema-valid but meaningless payloads. These
generators read the *user text* — the numbered ``[s1] (kind) text`` segment lines the pipeline
sends — and produce coherent fake output from it: summaries that cite the real segment ids,
reviews that cover them, translations aligned per segment. Deterministic (same input → same
output), no network. Call :func:`install` after ``fake.reset()`` (reset clears generators).

Everything it emits is obviously sample content ("Sample: …", "EN: …", 示例) — never presented
as real editorial output.
"""
from __future__ import annotations

import random
import re
from typing import Any

from cain.pipeline.schemas import (
    AnnotateOutput,
    EntityProfileOutput,
    GlossaryCategoryOutput,
    GlossaryCharsOutput,
    ReviewOutput,
    ScreenOutput,
    StructuredSummary,
    TitleGlossOutput,
    TranslationOutput,
    TrendSynthesisOutput,
    TrendThemesOutput,
    VoiceQuoteOutput,
)
from cain.providers import router

__all__ = ["install", "uninstall"]

_SEG_LINE = re.compile(r"^\[s(\d+)\] \(([^)]*)\) (.*)$", re.MULTILINE)
_SHORT_ID = re.compile(r"\bs(\d+)\b")
_TITLE = re.compile(r"^(?:Original title|Title):\s*(.+)$", re.MULTILINE)
_INPUT_SCOPE = re.compile(r"^Input scope:\s*(\S+)", re.MULTILINE)
_SPEAKER = re.compile(r"([一-鿿A-Za-z0-9·]{2,10}?)(?:说|表示|认为|提到|强调)")

_VOICES = ("认为", "我認為", "我觉得", "我覺得", "观点", "觀點", "访谈", "訪談", "采访", "採訪")
_MODELS = ("模型", "论文", "論文", "基准", "基準", "训练", "訓練")
_OPEN_SOURCE = ("开源", "開源", "GitHub", "github", "代码", "代碼", "程式碼")
_SPAM = ("点击链接", "點擊連結", "优惠码", "優惠碼", "抽奖", "抽獎", "限时", "限時", "推广", "推廣")
_RELEASE = ("发布", "發布", "宣布", "宣佈", "上线", "上線", "推出")
_CLAIM = ("称", "宣称", "宣稱", "声称", "聲稱")
_CAVEAT = ("但", "不过", "不過", "只是", "尚未", "不足以", "承认", "承認", "谨慎", "謹慎")
_TOPIC_MAP = {
    "open_weights": ("开源", "開源"),
    "benchmarks": ("基准", "基準"),
    "research": ("论文", "論文"),
    "agents": ("智能体", "智能體"),
    "developer_tools": ("GitHub", "github", "代码", "程式碼"),
    "model_releases": ("发布", "發布", "推出"),
    "policy": ("监管", "監管", "政策"),
}

#: D-034 (owner: "the TL;DR lists many reflexive caveats"): the fake model mirrors the v4 prompt.
_MAX_CAVEATS = 2


def _segments(user: str) -> list[tuple[str, str, str]]:
    """[(short_id, kind, text)] for every segment line in the prompt."""
    return [(f"s{m.group(1)}", m.group(2), m.group(3)) for m in _SEG_LINE.finditer(user)]


def _all_short_ids(user: str) -> list[str]:
    seen: list[str] = []
    for m in _SHORT_ID.finditer(user):
        sid = f"s{m.group(1)}"
        if sid not in seen:
            seen.append(sid)
    return seen


def _title(user: str) -> str:
    m = _TITLE.search(user)
    return (m.group(1) if m else "Sample article").strip()


def _sample_title(user: str) -> str:
    # Never 16+ chars of the original (the publish gate withholds summaries that copy source text).
    return ("Sample: " + _title(user)[:10])[:300]


def _snippet(text: str, limit: int = 50) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _has(text: str, markers: tuple[str, ...]) -> bool:
    return any(m in text for m in markers)


def _score(rng: random.Random, base: float) -> float:
    return round(max(0.0, min(1.0, base + rng.uniform(-0.05, 0.05))), 2)


# --------------------------------------------------------------------------- stages


def screen_output(user: str, rng: random.Random) -> dict[str, Any]:
    segs = _segments(user)
    blob = _title(user) + " " + " ".join(t for _, _, t in segs)
    spam = _has(blob, _SPAM)
    opinion = _has(blob, _VOICES)
    forms: list[str] = []
    if _has(blob, ("访谈", "訪談", "采访", "採訪")):
        forms.append("interview")
    if opinion:
        forms.append("opinion")
    if spam:
        forms.append("release")
    if not forms:
        forms.append("news")
    if _has(blob, ("论文", "論文", "研究")) and "research" not in forms:
        forms.append("research")
    if _has(blob, _OPEN_SOURCE) and not spam:
        forms.append("engineering_blog")
    forms = forms[:4]

    if spam:
        section: str = "industry_society"
    elif opinion:
        section = "voices"
    elif _has(blob, _OPEN_SOURCE):
        section = "open_source"
    elif _has(blob, _MODELS):
        section = "models_research"
    else:
        section = "industry_society"

    topics = [tag for tag, marks in _TOPIC_MAP.items() if _has(blob, marks)][:8]
    low = spam
    return {
        "title_en": _sample_title(user),
        "forms": forms,
        "source_relationship": "institutional" if _has(blob, ("实验室", "公司", "官方博客")) else "unknown",
        "section": section,
        "topics": topics,
        "has_stance": opinion and not spam,
        "relevant": not spam,
        "spam": spam,
        "depth": _score(rng, 0.05 if low else 0.6),
        "originality": _score(rng, 0.05 if low else 0.5),
        "relevance": _score(rng, 0.05 if low else 0.8),
        "cross_cultural": _score(rng, 0.05 if low else 0.6),
        "evidence": _score(rng, 0.05 if low else 0.55),
        "rationale": (
            "Sample rationale: promotional content with no substance." if spam
            else "Sample rationale: substantive Chinese-language writing worth a closer look."
        ),
    }


def _claim_for(sid: str, text: str) -> dict[str, Any]:
    speaker_m = _SPEAKER.search(text)
    speaker = speaker_m.group(1) if speaker_m else None
    if speaker and _has(text, ("说", "說", "表示", "认为", "認為", "提到", "强调", "強調")):
        claim_type, who = "attributed_opinion", speaker
    elif _has(text, _RELEASE):
        claim_type, who = "announcement", None
    elif _has(text, ("论文", "論文", "实验", "實驗", "评测", "評測")):
        claim_type, who = "research_claim", None
    elif _has(text, ("我", "本")) and _has(text, ("认为", "認為", "觉得", "覺得")):
        claim_type, who = "author_claim", "the author"
    else:
        claim_type, who = "reported_fact", None
    # English only, never the source text itself: a real summary is written, not copied (RIGHTS-02).
    body = f"Sample point from {sid} ({len(text)} characters of source)."
    if who and claim_type == "attributed_opinion":
        body = f"{who} argues a sample point ({sid})."
    return {
        "text": body[:400],
        "claim_type": claim_type,
        "speaker": who if claim_type == "attributed_opinion" else None,
        "segment_ids": [sid],
    }


def summary_output(user: str, rng: random.Random) -> dict[str, Any]:
    segs = _segments(user)
    scope_m = _INPUT_SCOPE.search(user)
    scope = scope_m.group(1) if scope_m else "full_text"
    if scope not in ("full_text", "partial_text", "feed_excerpt", "title_only"):
        scope = "full_text"
    tldr: list[dict[str, Any]] = []
    caveats: list[str] = []
    entities: list[dict[str, Any]] = []
    if scope != "title_only":
        for sid, kind, text in segs[:5]:
            if kind == "h":
                continue
            claim = _claim_for(sid, text)
            tldr.append(claim)  # keep every substantive segment: bullets cap at 6 anyway
            tldr = tldr[:5]
            if _has(text, _CAVEAT) and len(caveats) < _MAX_CAVEATS:
                caveats.append(f"Stated caveat in {sid} (sample).")
            sp = _SPEAKER.search(text)
            if sp and len(entities) < 20:
                entities.append({
                    "surface": sp.group(1), "kind": "person",
                    "role": "quoted" if claim["claim_type"] == "attributed_opinion" else "mentioned",
                })
    blob = " ".join(t for _, _, t in segs)
    opinion = _has(blob, _VOICES)
    thesis = ("The author argues a position (sample)." if opinion and tldr else None)
    events: list[dict[str, Any]] = []
    for sid, _kind, text in segs:
        if _has(text, _RELEASE) and len(events) < 6:
            events.append({
                "kind": "model_release" if _has(text, ("模型",)) else "other",
                "subject": _snippet(text, 10),
                "event_date": None,
                "modality": "announced" if _has(text, _CLAIM + _RELEASE) else "reported",
                "segment_ids": [sid],
            })
    topics = [tag for tag, marks in _TOPIC_MAP.items() if _has(blob, marks)][:8]
    return {
        "title_en": _sample_title(user),
        "input_scope": scope,
        "tldr": tldr,
        "thesis": (thesis[:400] if thesis else None),
        "caveats": caveats,
        "entities": entities,
        "topics": topics,
        "event_candidates": events,
    }


def review_output(user: str, rng: random.Random) -> dict[str, Any]:
    covered = _all_short_ids(user)
    return {"result": "passed", "covered_segment_ids": covered, "findings": []}


def translation_output(user: str, rng: random.Random) -> dict[str, Any]:
    segments = [
        {"id": f"t{i}", "source_segment_ids": [sid], "text": f"EN: {_snippet(text, 200)}"}
        for i, (sid, _kind, text) in enumerate(_segments(user), start=1)
    ]
    return {"segments": segments, "warnings": []}


def annotate_output(user: str, rng: random.Random) -> dict[str, Any]:
    return {"picks": [], "learning_term_ids": []}


#: D-034 step 0: the fake model refuses to write an intro for a name the article itself hides.
_PSEUDONYM = ("pseudonym", "pseudo-", "alias", "化名", "化名報導", "asked not to be named", "not their real name")


def entity_profile_output(user: str, rng: random.Random) -> dict[str, Any]:
    """Neutral by default (no match); "notable: no" when the article says the name is not a real one."""
    low = user.lower()
    if any(marker.lower() in low for marker in _PSEUDONYM):
        return {"same_entity": "unsure", "summary_en": "", "name_en": None, "familiarity": "niche",
                "source_ids": [], "notable": "no", "notable_reason": "Sample: quoted under a pseudonym."}
    return {"same_entity": "unsure", "summary_en": "", "name_en": None, "familiarity": "niche",
            "source_ids": [], "notable": "yes", "notable_reason": None}


def trend_output(user: str, rng: random.Random) -> dict[str, Any]:
    return {"title_en": "Sample trend", "title_zh": "示例话题", "synthesis": "Sample synthesis text."}


#: D-034: one ``[aN] source: … | topics: … | title — bullet`` line of the theme-pass input
_THEME_LINE = re.compile(r"^\[(a\d+)\] source: (?P<source>[^|]*?) \| topics: (?P<topics>[^|]*?) \|", re.MULTILINE)


def trend_themes_output(user: str, rng: random.Random) -> dict[str, Any]:
    """Deterministic theme finder for fixtures and the offline demo (never a real editorial answer).

    Reads the ``[aN] … | topics: …`` lines it was given and returns ONE obviously synthetic theme for
    the most common topic tag carried by at least three lines from at least two sources; anything
    else returns ``{"themes": []}``, so a fixture corpus with no shared topic gets an empty rail —
    the same honest answer the real model is asked for.
    """
    lines = [(m.group(1), m.group("source").strip(),
              [t.strip() for t in m.group("topics").split(",") if t.strip() and t.strip() != "none"])
             for m in _THEME_LINE.finditer(user)]
    if len(lines) < 3:
        return {"themes": []}
    by_topic: dict[str, list[tuple[str, str]]] = {}
    for ref, source, topics in lines:
        for topic in topics:
            by_topic.setdefault(topic, []).append((ref, source))
    # most shared topic wins; ties break on the topic name so the output stays deterministic
    best = max(by_topic.items(), key=lambda item: (len(item[1]), -_topic_rank(item[0]), item[0]), default=None)
    if best is None:
        return {"themes": []}
    topic, hits = best
    sources = sorted({source for _ref, source in hits})
    if len(hits) < 3 or len(sources) < 2:
        return {"themes": []}
    refs = [ref for ref, _source in hits][:10]
    label = topic.replace("_", " ")
    return {"themes": [{
        "title_en": f"Sample theme: {label}"[:120],
        "title_zh": None,
        "synthesis": (f"Sample theme (synthetic): {len(refs)} published articles from {len(sources)} "
                      f"sources ({', '.join(sources)}) all carry the topic {label}. Fixture text for "
                      "tests and the offline demo — not a real editorial judgement."),
        "article_refs": refs,
    }]}


def _topic_rank(topic: str) -> int:
    """Stable tie-break: earlier in ``_TOPIC_MAP`` wins, unknown topics sort last."""
    order = list(_TOPIC_MAP)
    return order.index(topic) if topic in order else len(order)


_GENERATORS: dict[str, Any] = {
    ScreenOutput.__name__: screen_output,
    StructuredSummary.__name__: summary_output,
    ReviewOutput.__name__: review_output,
    TranslationOutput.__name__: translation_output,
    AnnotateOutput.__name__: annotate_output,
    EntityProfileOutput.__name__: entity_profile_output,
    TrendSynthesisOutput.__name__: trend_output,
    TrendThemesOutput.__name__: trend_themes_output,
    # D-033 stages: deliberately empty/neutral; tests script real answers.
    TitleGlossOutput.__name__: lambda user, rng: {"words": [{"zh": "示例", "pinyin": "shìlì", "en": "sample"}]},
    VoiceQuoteOutput.__name__: lambda user, rng: {"quote": "", "author_role": None},
    GlossaryCharsOutput.__name__: lambda user, rng: {
        "characters": [{"char": "示", "pinyin": "shì", "english": "to show", "words": []}], "note": None},
    GlossaryCategoryOutput.__name__: lambda user, rng: {"category": "technical"},
}


def install() -> None:
    """Register the generators on the fake provider singleton."""
    router.fake_provider().generators.update(_GENERATORS)


def uninstall() -> None:
    fake = router.fake_provider()
    for name in _GENERATORS:
        fake.generators.pop(name, None)
