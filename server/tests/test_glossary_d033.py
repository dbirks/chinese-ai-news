"""D-033 glossary model passes: the character breakdown (`glossary_chars`) and the one-off recategorisation.

Everything is our own synthetic dictionary (hand-written entries, "Sample" glosses) and the fake
provider, scripted per test — no network, no production-seed expectations.

Covers: the breakdown is stored when it really describes the word and refused when the characters or
their readings do not match; it is never asked for a single character; the enqueue points (the CLI's
``--missing`` sweep and the daily featured word); the recategorisation pass, its ``category_legacy``
column, its ``--dry-run`` and its budget pause; and that the four new category values are accepted
while the old ones stay readable.
"""
from __future__ import annotations

import json
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from cain import cli, db
from cain.db import Jsonb
from cain.glossary import annotator, lookup, recategorise, seed
from cain.glossary import pinyin as pinyin_utils
from cain.ids import new_id
from cain.jobs.queue import Job
from cain.jobs.runner import BudgetPaused, PermanentError
from cain.pipeline import featured_job, glossary_chars, registry
from cain.providers import router


@pytest.fixture(autouse=True)
def fake():
    provider = router.fake_provider()
    provider.reset()
    yield provider
    provider.reset()


@pytest.fixture(autouse=True)
def _db(clean_db):
    registry.load_all()
    lookup.invalidate_cache()
    yield
    lookup.invalidate_cache()


# ─────────────────────────── helpers ───────────────────────────


def add_entry(simplified: str, pinyin: str, *, category: str = "vocab", status: str = "approved",
              senses: tuple[str, ...] = ("Sample sense for tests.",), traditional: str | None = None) -> str:
    """One glossary entry exactly as written here (the production seed is not used, so nothing drifts)."""
    entry_id = new_id("gls")
    with db.conn() as c:
        c.execute(
            "INSERT INTO glossary_entries (id, simplified, traditional, pinyin, pinyin_plain, category, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (entry_id, simplified, traditional, pinyin, pinyin_utils.plain(pinyin), category, status))
        for ordinal, english in enumerate(senses, start=1):
            c.execute("INSERT INTO glossary_senses (id, entry_id, ordinal, english) VALUES (%s, %s, %s, %s)",
                      (new_id("sns"), entry_id, ordinal, english))
    lookup.invalidate_cache()
    return entry_id


def stage_job(kind: str, payload: dict[str, Any]) -> Job:
    return Job(id=0, kind=kind, payload=payload, resource="model:flash", priority=30, attempts=1,
               max_attempts=5, idempotency_key=f"{kind}-{new_id('x')}", lease_owner="test")


def chars_job(entry_id: str) -> Job:
    return stage_job(glossary_chars.STAGE, {"entry_id": entry_id})


def extras(entry_id: str) -> dict[str, Any] | None:
    with db.conn() as c:
        row = c.execute("SELECT * FROM glossary_extras WHERE entry_id = %s AND kind = %s",
                        (entry_id, glossary_chars.KIND)).fetchone()
    return dict(row) if row else None


def jobs(kind: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM jobs WHERE kind = %s ORDER BY id", (kind,)).fetchall()]


def runs(stage: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM processing_runs WHERE stage = %s "
                                           "ORDER BY started_at, id", (stage,)).fetchall()]


def entry_row(entry_id: str) -> dict[str, Any]:
    with db.conn() as c:
        return dict(c.execute("SELECT * FROM glossary_entries WHERE id = %s", (entry_id,)).fetchone())


def chars_output(chars: list[tuple[str, str]], english: str = "Sample meaning; test only") -> dict[str, Any]:
    """A well-formed answer for ``[(char, pinyin), …]``, with one obviously synthetic example word each."""
    return {"characters": [{"char": ch, "pinyin": py, "english": english,
                            "words": [{"zh": f"{ch}示例", "en": "Sample word"}]} for ch, py in chars],
            "note": "Sample note: the two characters together point at testing."}


def answers(*categories: str) -> list[dict[str, Any]]:
    return [{"category": category} for category in categories]


def out(result: Any) -> str:
    """What the command printed (CliRunner's ``output`` also carries the log lines on stderr)."""
    return result.stdout


def cli_json(result: Any) -> Any:
    return json.loads(out(result))


# ─────────────────────────── glossary_chars: storage ───────────────────────────


def test_two_character_entry_gets_its_breakdown(fake):
    entry_id = add_entry("推理", "tuīlǐ", senses=("To reason; inference.",))
    fake.script["GlossaryCharsOutput"] = [chars_output([("推", "tuī"), ("理", "lǐ")])]

    out = glossary_chars.handle(chars_job(entry_id))

    assert out["stored"] is True and out["characters"] == 2
    row = extras(entry_id)
    assert row is not None and row["kind"] == "characters"
    assert [c["char"] for c in row["data"]["characters"]] == ["推", "理"]
    assert [c["pinyin"] for c in row["data"]["characters"]] == ["tuī", "lǐ"]
    assert row["data"]["characters"][0]["words"] == [{"zh": "推示例", "en": "Sample word"}]
    assert row["data"]["note"].startswith("Sample note")
    # PROV-01: the answer is tied to the run that made it, and the run names the prompt version.
    assert row["run_id"] == out["run_id"]
    made = runs(glossary_chars.STAGE)
    assert [r["prompt_id"] for r in made] == ["glossary_chars@1"] and made[0]["outcome"] == "ok"
    assert made[0]["input_artifact_ids"] == [entry_id]
    # the shape GET /api/glossary/{id} serves
    served = lookup.characters(entry_id)
    assert served is not None and served["made_by"].startswith("fake/")
    assert [c["char"] for c in served["characters"]] == ["推", "理"]


def test_more_than_two_example_words_are_trimmed_to_two(fake):
    entry_id = add_entry("推理", "tuīlǐ")
    answer = chars_output([("推", "tuī"), ("理", "lǐ")])
    answer["characters"][0]["words"] = [{"zh": f"推示例{i}", "en": f"Sample {i}"} for i in range(3)]
    fake.script["GlossaryCharsOutput"] = [answer]

    glossary_chars.handle(chars_job(entry_id))

    assert len(extras(entry_id)["data"]["characters"][0]["words"]) == 2


def test_breakdown_is_refused_when_a_reading_is_not_this_word(fake):
    """The pinyin is the reader's only way in: a wrong syllable means no breakdown, not a wrong one."""
    entry_id = add_entry("推理", "tuīlǐ")
    fake.script["GlossaryCharsOutput"] = [chars_output([("推", "tuī"), ("理", "shì")])]

    out = glossary_chars.handle(chars_job(entry_id))

    assert out["stored"] is False and out["reason"] == "pinyin_mismatch"
    assert extras(entry_id) is None
    assert len(runs(glossary_chars.STAGE)) == 1  # the attempt is still recorded


def test_breakdown_is_refused_when_the_characters_do_not_spell_the_entry(fake):
    entry_id = add_entry("推理", "tuīlǐ")
    fake.script["GlossaryCharsOutput"] = [chars_output([("理", "lǐ"), ("推", "tuī")])]

    out = glossary_chars.handle(chars_job(entry_id))

    assert out["stored"] is False and out["reason"] == "chars_mismatch"
    assert extras(entry_id) is None


def test_single_character_entry_is_never_asked(fake):
    entry_id = add_entry("卷", "juǎn", category="culture")
    fake.script["GlossaryCharsOutput"] = [chars_output([("卷", "juǎn")])]

    out = glossary_chars.handle(chars_job(entry_id))

    assert out["skipped"] == "not_a_candidate"
    assert len(fake.script["GlossaryCharsOutput"]) == 1  # no model call at all
    assert runs(glossary_chars.STAGE) == []


@pytest.mark.parametrize("status", ["candidate", "retired"])
def test_only_approved_entries_are_broken_down(fake, status):
    entry_id = add_entry("推理", "tuīlǐ", status=status)

    out = glossary_chars.handle(chars_job(entry_id))

    assert "skipped" in out and extras(entry_id) is None and runs(glossary_chars.STAGE) == []


def test_a_job_without_an_entry_id_is_permanent():
    with pytest.raises(PermanentError):
        glossary_chars.handle(stage_job(glossary_chars.STAGE, {}))


# ─────────────────────────── glossary_chars: which words, and when ───────────────────────────


@pytest.mark.parametrize("entry_pinyin, readings, want", [
    ("tuīlǐ", ["tuī", "lǐ"], True),
    ("dà móxíng", ["dà", "mó", "xíng"], True),  # word-grouped pinyin: finer answers are fine
    ("qiǎ bózi", ["qiǎ", "bó", "zi"], True),
    ("lǜyuē", ["lǜ", "yuē"], True),  # ü is compared the same way on both sides
    ("nèijuǎn", ["nèi", "juàn"], True),  # tone-insensitive: only the letters have to be right
    ("tuīlǐ", ["tuī", "shì"], False),
    ("tuīlǐ", ["lǐ", "tuī"], False),
    ("mó xīng", ["móx", "īng"], False),  # right letters, run over a syllable boundary
    ("dà móxíng", ["dà mó", "xíng"], False),  # one character, one syllable
    ("tuīlǐ", ["tuī", ""], False),
    ("", ["tuī", "lǐ"], False),
])
def test_pinyin_matches(entry_pinyin, readings, want):
    assert glossary_chars.pinyin_matches(entry_pinyin, readings) is want


@pytest.mark.parametrize("simplified, want", [
    ("推理", True), ("大语言模型", True), ("卷", False), ("996", False), ("35岁危机", False), ("", False),
])
def test_breakdown_candidate(simplified, want):
    assert glossary_chars.breakdown_candidate(simplified) is want


def test_enqueue_if_missing_is_idempotent_and_polite(fake):
    entry_id = add_entry("推理", "tuīlǐ")
    assert jobs(glossary_chars.STAGE) == []

    job_id = glossary_chars.enqueue_if_missing(entry_id)
    assert job_id is not None and glossary_chars.enqueue_if_missing(entry_id) is None
    queued = jobs(glossary_chars.STAGE)
    assert len(queued) == 1 and queued[0]["payload"] == {"entry_id": entry_id}
    assert queued[0]["resource"] == "model:flash" and queued[0]["state"] == "queued"

    assert glossary_chars.enqueue_if_missing(add_entry("卷", "juǎn")) is None  # one character
    assert glossary_chars.enqueue_if_missing(add_entry("996", "996")) is None  # no pinyin to check
    assert glossary_chars.enqueue_if_missing(add_entry("显存", "xiǎncún", status="candidate")) is None
    assert glossary_chars.enqueue_if_missing("gls_gone") is None

    fake.script["GlossaryCharsOutput"] = [chars_output([("推", "tuī"), ("理", "lǐ")])]
    glossary_chars.handle(chars_job(entry_id))
    assert glossary_chars.enqueue_if_missing(entry_id) is None  # stored: never asked again


def test_enqueue_missing_covers_only_the_gaps():
    wanted = add_entry("推理", "tuīlǐ")
    stored = add_entry("显存", "xiǎncún")
    with db.conn() as c:  # an entry that already has its breakdown
        c.execute("INSERT INTO glossary_extras (entry_id, kind, data) VALUES (%s, %s, %s)",
                  (stored, glossary_chars.KIND, Jsonb({"characters": []})))
    single = add_entry("卷", "juǎn")
    latin = add_entry("996", "996")

    enqueued = {q["entry_id"]: q for q in glossary_chars.enqueue_missing()}

    assert wanted in enqueued and enqueued[wanted]["job_id"] is not None
    assert stored not in enqueued and single not in enqueued and latin not in enqueued
    assert len(glossary_chars.enqueue_missing(limit=1)) == 1
    assert len(jobs(glossary_chars.STAGE)) == 1  # the second sweep hits the same idempotency keys


# ─────────────────────────── the CLI ───────────────────────────


def test_cli_chars_missing_queues_the_gaps():
    entry_id = add_entry("推理", "tuīlǐ")
    add_entry("卷", "juǎn")

    result = CliRunner().invoke(cli.app, ["glossary", "chars", "--missing", "--limit", "5", "--json"])

    assert result.exit_code == 0, out(result)
    body = cli_json(result)
    assert [q["entry_id"] for q in body["queued"]] == [entry_id]
    assert len(jobs(glossary_chars.STAGE)) == 1


def test_cli_chars_one_entry_and_honest_failures():
    entry_id = add_entry("推理", "tuīlǐ")
    single = add_entry("卷", "juǎn")

    ok = CliRunner().invoke(cli.app, ["glossary", "chars", entry_id, "--json"])
    assert ok.exit_code == 0, out(ok)
    assert cli_json(ok)["entry_id"] == entry_id and len(jobs(glossary_chars.STAGE)) == 1

    nothing = CliRunner().invoke(cli.app, ["glossary", "chars", single])
    assert nothing.exit_code != 0 and "nothing to queue" in nothing.output  # errors go to stderr
    assert CliRunner().invoke(cli.app, ["glossary", "chars"]).exit_code != 0


# ─────────────────────────── the day's word gets one too ───────────────────────────


def test_featured_word_enqueues_the_breakdown_for_the_day():
    entry_id = add_entry("推理", "tuīlǐ")

    result = featured_job.handle(stage_job("featured_word", {}))

    assert result["entry_id"] == entry_id
    assert [q["payload"]["entry_id"] for q in jobs(glossary_chars.STAGE)] == [entry_id]

    featured_job.handle(stage_job("featured_word", {}))  # the same day picks the same word
    assert len(jobs(glossary_chars.STAGE)) == 1


def test_featured_word_does_not_re_ask_an_entry_that_has_one():
    entry_id = add_entry("推理", "tuīlǐ")
    with db.conn() as c:
        c.execute("INSERT INTO glossary_extras (entry_id, kind, data) VALUES (%s, %s, %s)",
                  (entry_id, glossary_chars.KIND, Jsonb({"characters": []})))

    featured_job.handle(stage_job("featured_word", {}))

    assert jobs(glossary_chars.STAGE) == []


# ─────────────────────────── recategorise ───────────────────────────


def test_needs_category():
    assert recategorise.needs_category("vocab") and recategorise.needs_category("idiom")
    assert recategorise.needs_category(None)
    for category in recategorise.TARGET_CATEGORIES:
        assert not recategorise.needs_category(category)


def test_recategorise_moves_pending_entries_and_keeps_the_old_shelf(fake):
    cultural = add_entry("内卷", "nèijuǎn", category="cultural")
    vocab = add_entry("推理", "tuīlǐ", category="vocab")
    legacy_before = add_entry("躺平", "tǎngpíng", category="idiom")
    already = add_entry("大模型", "dà móxíng", category="culture")
    with db.conn() as c:  # moved once before: the first old value is the one worth keeping
        c.execute("UPDATE glossary_entries SET category_legacy = 'cultural' WHERE id = %s", (legacy_before,))
    fake.script["GlossaryCategoryOutput"] = answers("industry", "policy", "culture")

    data = recategorise.recategorise()

    assert data["dry_run"] is False and data["changed"] == 3 and data["failures"] == [] and "stopped" not in data
    assert {(i["simplified"], i["before"], i["after"]) for i in data["items"]} == {
        ("内卷", "cultural", "industry"), ("推理", "vocab", "policy"), ("躺平", "idiom", "culture")}
    assert (entry_row(cultural)["category"], entry_row(cultural)["category_legacy"]) == ("industry", "cultural")
    assert (entry_row(vocab)["category"], entry_row(vocab)["category_legacy"]) == ("policy", "vocab")
    assert entry_row(legacy_before)["category_legacy"] == "cultural"  # the first move wins
    assert entry_row(already)["category"] == "culture" and entry_row(already)["category_legacy"] is None
    assert fake.script["GlossaryCategoryOutput"] == []  # exactly one call per pending entry, none for 大模型
    made = runs(recategorise.STAGE)
    assert len(made) == 3 and {r["initiator"] for r in made} == {"cli"}
    assert made[0]["prompt_id"] == "glossary_category@1"
    assert recategorise.pending() == []  # resumable: nothing is left pending
    # a recategorised word still gets the underline kind it had before
    assert annotator._term_kind(None, {"category": "culture"}) == "cultural"
    assert annotator._term_kind(None, {"category": "industry"}) == "term"


def test_recategorise_dry_run_writes_nothing_but_asks(fake):
    entry_id = add_entry("内卷", "nèijuǎn", category="cultural")
    fake.script["GlossaryCategoryOutput"] = answers("culture")

    data = recategorise.recategorise(dry_run=True)

    assert data["dry_run"] is True and data["changed"] == 0 and data["checked"] == 1
    assert data["items"][0]["simplified"] == "内卷" and data["items"][0]["after"] == "culture"
    assert data["items"][0]["legacy"] == "cultural"
    row = entry_row(entry_id)
    assert row["category"] == "cultural" and row["category_legacy"] is None and row["version"] == 1
    assert len(runs(recategorise.STAGE)) == 1  # the ask is recorded; the decision is not applied


def test_recategorise_stops_honestly_on_a_budget_pause(fake, monkeypatch):
    entry_id = add_entry("内卷", "nèijuǎn", category="vocab")

    def pause(row: dict[str, Any]) -> tuple[str, str, str]:
        raise BudgetPaused("daily token budget reached")

    monkeypatch.setattr(recategorise, "classify", pause)
    data = recategorise.recategorise()

    assert data["changed"] == 0 and data["stopped"] == "BudgetPaused" and data["remaining"] == 1
    assert entry_row(entry_id)["category"] == "vocab"

    fake.script["GlossaryCategoryOutput"] = answers("culture")
    monkeypatch.undo()
    assert recategorise.recategorise()["changed"] == 1
    assert entry_row(entry_id)["category"] == "culture"


def test_cli_recategorise_prints_before_and_after(fake):
    entry_id = add_entry("内卷", "nèijuǎn", category="cultural")
    fake.script["GlossaryCategoryOutput"] = answers("culture")

    dry = CliRunner().invoke(cli.app, ["glossary", "recategorise", "--dry-run", "--json"])

    assert dry.exit_code == 0, out(dry)
    assert cli_json(dry)["dry_run"] is True
    assert entry_row(entry_id)["category"] == "cultural"

    fake.script["GlossaryCategoryOutput"] = answers("culture")
    real = CliRunner().invoke(cli.app, ["glossary", "recategorise"])

    assert real.exit_code == 0, out(real)
    assert "内卷" in out(real) and "cultural" in out(real) and "culture" in out(real)
    assert "moved 1 entry(ies)" in out(real)
    assert (entry_row(entry_id)["category"], entry_row(entry_id)["category_legacy"]) == ("culture", "cultural")


# ─────────────────────────── the four values are accepted, the old ones still read ───────────────────────────


def test_seed_accepts_the_four_new_categories(tmp_path):
    seed_yaml = tmp_path / "glossary.yaml"
    seed_yaml.write_text(yaml.safe_dump({"entries": [
        {"simplified": "测试词", "pinyin": "cèshìcí", "category": "policy",
         "senses": [{"english": "Sample entry for the policy shelf."}]},
        {"simplified": "示例词", "pinyin": "shìlìcí", "category": "industry", "traditional": "示例詞",
         "senses": [{"english": "Sample entry for the industry shelf."}]},
        {"simplified": "舊詞", "pinyin": "jiùcí", "category": "vocab",
         "senses": [{"english": "Sample entry still on an old shelf."}]},
    ]}, allow_unicode=True), encoding="utf-8")

    assert seed.load_seed(seed_yaml) == {"inserted": 3, "updated": 0, "unchanged": 0}

    items, _ = lookup.search("")
    assert {i["simplified"]: i["category"] for i in items} == {"测试词": "policy", "示例词": "industry",
                                                               "舊詞": "vocab"}
    assert [i["simplified"] for i in lookup.search("", category="industry")[0]] == ["示例词"]


def test_editor_path_accepts_the_four_new_categories():
    from cain.admin import service

    made = service.update_glossary(entry_id=None, simplified="示例词", pinyin="shìlìcí", category="culture",
                                   senses=[{"english": "Sample entry for the culture shelf."}],
                                   actor="test", reason="D-033 reader categories")
    assert entry_row(made["entry_id"])["category"] == "culture"

    moved = service.update_glossary(entry_id=made["entry_id"], simplified=None, pinyin=None, category="policy",
                                    senses=None, actor="test", reason="D-033 reader categories")
    assert entry_row(moved["entry_id"])["category"] == "policy"
    assert lookup.exact_match("示例词")["category"] == "policy"  # still findable by its readers


def test_reseeding_keeps_a_recategorised_category(fake, tmp_path):
    """Every deploy re-runs the glossary seed; it must not put the legacy category back (D-033)."""
    seed_file = tmp_path / "glossary.yaml"
    seed_file.write_text(yaml.safe_dump({"entries": [
        {"simplified": "示例词", "pinyin": "shìlì cí", "category": "vocab", "senses": [{"english": "sample word"}]},
    ]}, allow_unicode=True), encoding="utf-8")
    seed.load_seed(seed_file)
    with db.conn() as c:
        c.execute("UPDATE glossary_entries SET category = 'industry', category_legacy = 'vocab' "
                  "WHERE simplified = '示例词'")
    seed.load_seed(seed_file)
    with db.conn() as c:
        row = c.execute("SELECT category, category_legacy FROM glossary_entries WHERE simplified = '示例词'").fetchone()
    assert (row["category"], row["category_legacy"]) == ("industry", "vocab")
