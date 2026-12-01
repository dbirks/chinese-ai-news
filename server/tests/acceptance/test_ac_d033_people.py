"""D-033 (owner, 2026-12-01): the byline gets a sourced intro too, and a profiled person can carry a photo.

Two contracts, with synthetic content only ("示例…", "Sample Founder", "Example Lab" — nobody here exists):

* ``profile_entities`` now profiles the role-``author`` mention, telling the model that this person *wrote*
  the article for which source, so the published document can show an author card (``author_profile``).
  A name is still never attached by name alone.
* ``cain.entities.photos`` stores a portrait only when the Wikipedia infobox image's Commons file page
  states a reusable licence (CC0, public domain, CC BY, CC BY-SA) in its machine-readable markup, robots.txt
  permits each read, and the ≤ 330px image really is an image. ``/api/people/<id>/photo`` serves our bytes.

Wikipedia, Commons and the image host are all the local fixture server; the fake provider answers the model.
"""
from __future__ import annotations

import json
import struct
import zlib
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import pytest

from cain import config, db, ids
from cain.db import Jsonb
from cain.entities import photos, wikipedia

from .conftest import rfc822, rows, scalar
from .test_ac_annotations import doc_for, script_summary_entities

AUTHOR = "示例作者乙"
SUBJECT = "示例研究员丙"
AUTHOR_EN = "Sample Founder"
FILE_NAME = "Sample_Founder.jpg"
THUMB_DIR = "/upload/wikipedia/commons/thumb/a/ab"
SHOWN = f"{THUMB_DIR}/{FILE_NAME}/640px-{FILE_NAME}"   # the size the file page displays
STORED = f"{THUMB_DIR}/{FILE_NAME}/330px-{FILE_NAME}"  # the largest we are allowed to fetch
FILE_PAGE = f"/commons/wiki/File:{FILE_NAME}"
TITLE = "示例专栏：示例作者乙谈示例研究员丙的新模型"
PARAS = [f"{SUBJECT}发布了示例模型，{AUTHOR}整理了这些数据并写下这篇示例文章，示例内容均为虚构。",
         "这是一个合成的示例页面，用于自动化测试，不存在真实人物或真实机构。"]
AUTHOR_BG = ("Sample Founder writes this column for Example Lab, a fictional sample outlet. This person "
             "exists only in this project's synthetic test data.")
SUBJECT_BG = ("Sample Researcher runs a fictional sample lab and appears only in this project's synthetic "
              "test data.")
BIO = ("示例内容，仅作测试：这是一位虚构的示例人物，从未真实存在，本页文字全部为合成数据，" 
       "用于验证流水线，不构成任何真实人物的介绍。")
CREDIT = "Photo by Example Lab (synthetic portrait)"


def png(width: int = 400, height: int = 300) -> bytes:
    """A real PNG, so the stored bytes are a decodable image rather than text pretending to be one."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xcc\xdd\xee" * width
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(row for _ in range(height)), 0)) + chunk(b"IEND", b""))


def wiki_html(title: str, body: str, *, file_link: str | None = None, canonical: str | None = None) -> bytes:
    """A Wikipedia article page as our parser meets it, infobox image included when there is one.

    Without a ``canonical`` link the pipeline records the page under the URL it actually asked for — the
    fixture origin — which is what the photo walk then reads back.
    """
    infobox = ""
    if file_link:
        infobox = (f'<table class="infobox"><tbody><tr><td class="infobox-image">'
                   f'<figure class="mw-default-size" typeof="mw:File/Infobox">'
                   f'<a href="{file_link}" class="mw-file-description">'
                   f'<img alt="{title}" src="/wikipedia/commons/thumb/a/ab/{FILE_NAME}/300px-{FILE_NAME}"'
                   f' width="300"></a>'
                   f"<figcaption>{title} in a synthetic year (sample image)</figcaption></figure>"
                   f"</td></tr></tbody></table>")
    link = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    return (f'<html><head>{link}'
            f'<script>RLCONF={{"wgCategories":[]}};</script></head><body>'
            f'<h1 id="firstHeading">{title}</h1>'
            f'<div class="mw-parser-output">{infobox}<p>{body}</p></div></body></html>').encode()


def commons_html(*, short: str | None = "CC BY-SA 4.0",
                 long: str = "Creative Commons Attribution-Share Alike 4.0 International",
                 attr: str | None = CREDIT, img: str | None = SHOWN,
                 licensing: str | None = None) -> bytes:
    """A Commons file page: its machine-readable licence block, credit line and displayed image."""
    template = ""
    if short is not None:
        template = (f'<div class="licensetpl" style="display:none"><span class="licensetpl_short">{short}</span>'
                    + (f'<span class="licensetpl_long">{long}</span>' if long else "")
                    + (f'<span class="licensetpl_attr">{attr}</span>' if attr else "") + "</div>")
    return ("<html><body><div id='mw-content-text'><div class='mw-parser-output'>"
            + (f'<div class="fullImageLink image file"><a href="{img}">'
               f'<img alt="{FILE_NAME}" src="{img}" width="640" height="480"></a></div>' if img else "")
            + template
            + (f"<h2>Licensing</h2><div>{licensing}</div>" if licensing else "")
            + "</div></div></body></html>").encode()


@pytest.fixture
def people(web, monkeypatch):
    """The local fixture web, with Wikipedia, Commons and the image host all pointed at it."""
    from types import SimpleNamespace

    monkeypatch.setattr(config.settings(), "entity_profiles", True)
    monkeypatch.setattr(wikipedia, "_base", lambda lang: web.url(f"/{lang}"))
    monkeypatch.setattr(photos, "_cfg", lambda: {
        "wikipedia_base": {"zh": web.url("/zh"), "en": web.url("/en")},
        "commons_base": web.url("/commons"),
    })

    def wiki(name: str, html: bytes, *, lang: str = "zh") -> str:
        path = f"/{lang}/wiki/{quote(name, safe='')}"
        web.raw(path, html)
        return path

    def commons(html: bytes, *, base: str = "/commons") -> str:
        path = f"{base}/wiki/File:{FILE_NAME}"
        web.raw(path, html)
        return path

    def image(body: bytes = b"", *, path: str = STORED, ctype: str = "image/png") -> str:
        web.raw(path, body or png(), ctype)
        return path

    def bases(*, wiki: str = "/zh", commons: str = "/commons") -> None:
        """Point the two origins somewhere on this server (``/private/…`` is disallowed by its robots.txt)."""
        monkeypatch.setattr(photos, "_cfg", lambda: {
            "wikipedia_base": {"zh": web.url(wiki), "en": web.url(wiki)}, "commons_base": web.url(commons)})

    bases()
    return SimpleNamespace(web=web, wiki=wiki, commons=commons, image=image, bases=bases)


def insert_person(background: dict, *, entity_id: str | None = None, kind: str = "person",
                  status: str = "auto") -> str:
    """An entity with a stored background, without running the pipeline up to it."""
    entity_id = entity_id or ids.new_id("ent")
    with db.conn() as c:
        c.execute("INSERT INTO entities (id, kind, name_zh, name_en, profile, status) "
                  "VALUES (%s, %s, %s, %s, %s, %s)",
                  (entity_id, kind, AUTHOR, AUTHOR_EN, Jsonb({"background": background}), status))
    return entity_id


def person_from_wikipedia(people, *, source_url: str | None = None) -> str:
    """An auto person whose intro came from a Wikipedia page (the photo flow's starting point)."""
    return insert_person({
        "text_en": AUTHOR_BG, "source_title": f"Wikipedia: {AUTHOR}",
        "source_url": source_url or people.web.url(f"/zh/wiki/{quote(AUTHOR, safe='')}"),
        "source_lang": "zh", "sources": [], "retrieved_at": "2026-12-01T00:00:00+00:00",
        "summarized_by": "fake/test", "run_id": None})


def publish_with_byline(pipe, fake, slug: str, title: str, *, answers: list[dict]) -> list[str]:
    """Publish one synthetic article bylined ``AUTHOR`` and quote ``SUBJECT``; each entity_profile prompt back."""
    script_summary_entities(fake, title, [{"surface": SUBJECT, "kind": "person", "role": "quoted",
                                          "name_en": "Sample Researcher"}])
    prompts: list[str] = []

    def gen(user, rng):
        prompts.append(user)
        return answers[min(len(prompts) - 1, len(answers) - 1)]

    fake.generators["EntityProfileOutput"] = gen
    pipe.source(f"d33_{slug}", rights_mode="full", rights_basis="owned_fixture",
                items=[{"slug": slug, "title": title, "paragraphs": PARAS, "author": AUTHOR,
                        "date": rfc822(datetime.now(UTC) - timedelta(hours=2))}])
    pipe.drain()
    return prompts


def entity_named(name_zh: str) -> dict | None:
    return next(iter(rows("SELECT id, kind, name_en, status, profile FROM entities WHERE name_zh = %s", name_zh)),
                 None)


# ─────────────── author intros (D-033) ───────────────


def test_the_byline_is_profiled_as_the_writer_and_shown_as_the_author_card(people, pipe, client, fake):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO))
    prompts = publish_with_byline(pipe, fake, "intro", TITLE, answers=[
        {"same_entity": "yes", "summary_en": AUTHOR_BG, "name_en": AUTHOR_EN, "familiarity": "niche",
         "source_ids": ["w"]}])

    assert prompts, "the byline was profiled"
    assert "WROTE this article" in prompts[0], "the model is told this person wrote the piece"
    assert "d33_intro (sample)" in prompts[0], "…and for which source, so a namesake must not attach"
    assert AUTHOR in prompts[0] and TITLE in prompts[0]

    author = entity_named(AUTHOR)
    assert author and author["kind"] == "person" and author["status"] == "auto"
    assert scalar("SELECT entity_id IS NOT NULL FROM article_entities WHERE role = 'author'") is True
    card = doc_for(client, TITLE)["author_profile"]
    assert card["id"] == author["id"] and card["name_zh"] == AUTHOR and card["kind"] == "person"
    assert card["background"]["text_en"] == AUTHOR_BG
    assert card["background"]["source_lang"] == "zh"
    assert card["background"]["source_url"] == people.web.url(f"/zh/wiki/{quote(AUTHOR, safe='')}")
    assert card["background"]["summarized_by"]


def test_the_author_is_profiled_before_other_names_and_a_name_alone_is_never_enough(people, pipe, client, fake):
    for name in (AUTHOR, SUBJECT):
        people.wiki(name, wiki_html(name, BIO))
    prompts = publish_with_byline(pipe, fake, "order", TITLE, answers=[
        {"same_entity": "no", "summary_en": "", "name_en": None, "familiarity": "niche", "source_ids": []},
        {"same_entity": "yes", "summary_en": SUBJECT_BG, "name_en": "Sample Researcher",
         "familiarity": "niche", "source_ids": ["w"]}])

    assert len(prompts) == 2, "one call per name with a source, the writer first"
    assert AUTHOR in prompts[0] and "WROTE this article" in prompts[0]
    assert SUBJECT in prompts[1]
    doc = doc_for(client, TITLE)
    assert doc["author_profile"] is None, "the writer is not attached when the sources are not about them"
    assert entity_named(AUTHOR) is None
    assert entity_named(SUBJECT), "the voice the model did confirm keeps its intro"


def test_a_household_byline_is_marked_well_known_and_has_no_card(people, pipe, client, fake):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO))
    publish_with_byline(pipe, fake, "house", TITLE, answers=[
        {"same_entity": "yes", "summary_en": "", "name_en": AUTHOR_EN, "familiarity": "household",
         "source_ids": []}])
    assert doc_for(client, TITLE)["author_profile"] is None
    assert scalar("SELECT well_known FROM article_entities WHERE role = 'author'") is True


# ─────────────── photos (D-033) ───────────────


def test_a_free_commons_file_is_stored_and_served_by_our_own_api(people, pipe, client, fake):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"https://commons.wikimedia.org/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(img=people.web.url(SHOWN)))
    people.image(png())
    publish_with_byline(pipe, fake, "photo", TITLE, answers=[
        {"same_entity": "yes", "summary_en": AUTHOR_BG, "name_en": AUTHOR_EN, "familiarity": "niche",
         "source_ids": ["w"]}])

    author = entity_named(AUTHOR)
    assert author, "the byline was profiled from its Wikipedia page"
    row = rows("SELECT license, credit, file_page_url, mime, width, height FROM entity_photos "
               "WHERE entity_id = %s", author["id"])[0]
    assert row["license"] == "CC BY-SA 4.0"
    assert row["credit"] == CREDIT
    assert row["file_page_url"] == people.web.url(FILE_PAGE)
    assert (row["mime"], row["width"], row["height"]) == ("image/png", 400, 300)
    assert people.web.hits(STORED) == 1, "fetched once, at ≤ 330px"
    assert people.web.hits(SHOWN) == 0, "never the bigger image the file page displays"

    response = client.get(f"/api/people/{author['id']}/photo")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/png")
    assert response.content == png()
    photo = client.get(f"/api/people/{author['id']}").json()["photo"]
    assert photo == {"url": f"/api/people/{author['id']}/photo", "license": "CC BY-SA 4.0", "credit": CREDIT,
                     "file_page_url": people.web.url(FILE_PAGE)}


def test_profile_entities_stores_no_photo_and_its_job_still_finishes_when_commons_is_unreachable(people, pipe,
                                                                                                client, fake):
    """The infobox image has no file page: the intro survives, the placeholder stays."""
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    publish_with_byline(pipe, fake, "nofile", TITLE, answers=[
        {"same_entity": "yes", "summary_en": AUTHOR_BG, "name_en": AUTHOR_EN, "familiarity": "niche",
         "source_ids": ["w"]}])
    assert doc_for(client, TITLE)["author_profile"]["background"]["text_en"] == AUTHOR_BG
    assert scalar("SELECT count(*) FROM entity_photos") == 0


@pytest.mark.parametrize("stated", ["CC BY-NC 4.0", "CC BY-ND 2.5", "Fair use of a sample album cover",
                                   "All rights reserved", "GNU Free Documentation License", "Maybe"])
def test_a_licence_we_may_not_reuse_leaves_no_photo_and_no_download(people, stated):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(short=stated, long=None, img=people.web.url(SHOWN)))
    people.image(png())
    entity_id = person_from_wikipedia(people)

    decision = photos.fetch_photo(entity_id)

    assert decision["decision"] == "license_or_thumb_rejected"
    assert scalar("SELECT count(*) FROM entity_photos") == 0
    assert people.web.hits(STORED) == 0, "the licence is checked before anything is fetched"


def test_a_dual_licensed_file_is_used_under_the_licence_we_can_honour(people):
    """Commons offers CC BY-SA and GFDL side by side: the free one we accept is what we record."""
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(short="CC BY-SA 4.0", long="GNU Free Documentation License",
                                img=people.web.url(SHOWN)))
    people.image(png())
    assert photos.fetch_photo(person_from_wikipedia(people))["decision"] == "stored"
    assert scalar("SELECT license FROM entity_photos") == "CC BY-SA 4.0"


def test_a_file_page_that_states_no_licence_gets_no_photo(people):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(short=None, long=None, img=people.web.url(SHOWN)))
    people.image(png())
    assert photos.fetch_photo(person_from_wikipedia(people))["decision"] == "license_or_thumb_rejected"
    assert scalar("SELECT count(*) FROM entity_photos") == 0


def test_the_licensing_section_is_read_when_the_machine_readable_block_is_absent(people):
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(short=None, long=None, img=people.web.url(SHOWN),
                                licensing="This sample image is released under CC0 1.0 Universal. "
                                          "Example Lab made it for testing."))
    people.image(png())
    entity_id = person_from_wikipedia(people)

    assert photos.fetch_photo(entity_id)["decision"] == "stored"
    assert scalar("SELECT license FROM entity_photos") == "CC0"
    assert scalar("SELECT credit FROM entity_photos") == photos._CREDIT_FALLBACK, "nothing to credit, said plainly"


def test_the_image_must_really_be_an_image(people):
    """A file page whose "photo" is served as text stores nothing (the header must match the bytes)."""
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(img=people.web.url(SHOWN)))
    people.image(b"not an image at all", path=STORED, ctype="text/plain")
    assert photos.fetch_photo(person_from_wikipedia(people))["decision"] == "download_failed"
    assert scalar("SELECT count(*) FROM entity_photos") == 0


def test_every_read_checks_robots_txt_first(people):
    """The harness's robots.txt says Disallow: /private — so nothing below it is ever asked for.

    Each part of the walk (article page, file page, image) is blocked on its own, in turn.
    """
    blocked = f"/private/zh/wiki/{quote(AUTHOR)}"
    people.bases(wiki="/private/zh")
    assert photos.fetch_photo(person_from_wikipedia(people, source_url=people.web.url(blocked)))[
        "decision"] == "page_unreadable"
    assert people.web.hits(blocked) == 0

    people.bases(commons="/private")
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    entity = person_from_wikipedia(people)
    assert photos.fetch_photo(entity)["decision"] == "license_or_thumb_rejected"
    assert people.web.hits(f"/private/wiki/File:{FILE_NAME}") == 0

    people.bases()
    people.commons(commons_html(img=people.web.url(f"/private{SHOWN}")))
    assert photos.fetch_photo(entity)["decision"] == "download_failed"
    assert people.web.hits(f"/private{STORED}") == 0
    assert scalar("SELECT count(*) FROM entity_photos") == 0


def test_a_person_without_a_wikipedia_intro_is_never_asked_about(people):
    """A web-sourced bio, or an organization with the same page: no Commons reads at all (D-030 identity rules)."""
    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(img=people.web.url(SHOWN)))
    people.image(png())
    web_sourced = insert_person({"text_en": AUTHOR_BG, "source_title": "Example Lab blog",
                                 "source_url": people.web.url("/blog/post"), "source_lang": "web",
                                 "sources": [], "retrieved_at": "2026-12-01T00:00:00+00:00",
                                 "summarized_by": "fake/test", "run_id": None})
    assert photos.fetch_photo(web_sourced)["decision"] == "ineligible"
    organization = insert_person({"text_en": AUTHOR_BG, "source_title": f"Wikipedia: {AUTHOR}",
                                  "source_url": people.web.url(f"/zh/wiki/{quote(AUTHOR, safe='')}"),
                                  "source_lang": "zh", "sources": [], "retrieved_at": "2026-12-01T00:00:00+00:00",
                                  "summarized_by": "fake/test", "run_id": None}, kind="organization")
    assert photos.fetch_photo(organization)["decision"] == "ineligible"
    assert scalar("SELECT count(*) FROM entity_photos") == 0
    assert people.web.hits(FILE_PAGE) == 0


def test_the_photos_command_walks_the_people_without_one(people):
    from typer.testing import CliRunner

    from cain.cli import app

    people.wiki(AUTHOR, wiki_html(AUTHOR, BIO, file_link=f"/wiki/File:{FILE_NAME}"))
    people.commons(commons_html(img=people.web.url(SHOWN)))
    people.image(png())
    insert_person({"text_en": "A fictional sample person used only to test this list, with a long-enough bio.",
                   "source_title": "Example Lab blog", "source_url": people.web.url("/blog/post"),
                   "source_lang": "web", "sources": [], "retrieved_at": "2026-12-01T00:00:00+00:00",
                   "summarized_by": "fake/test", "run_id": None})
    entity_id = person_from_wikipedia(people)

    assert photos.missing_ids(10) == [entity_id], "only the person with a Wikipedia-sourced intro is missing one"

    result = CliRunner().invoke(app, ["entities", "photos", "--missing", "--limit", "5", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"tried": 1, "stored": 1, "results": [
        {"entity_id": entity_id, "decision": "stored", "license": "CC BY-SA 4.0", "mime": "image/png",
         "bytes": len(png()), "file_page_url": people.web.url(FILE_PAGE), "credit": CREDIT}]}
    assert scalar("SELECT count(*) FROM entity_photos") == 1

    again = CliRunner().invoke(app, ["entities", "photos", entity_id, "--json"])
    assert json.loads(again.stdout)["results"][0]["decision"] == "already_stored"
    assert CliRunner().invoke(app, ["entities", "photos", "--json"]).exit_code != 0, "an id or --missing, please"


# ─────────────── licence wording ───────────────


@pytest.mark.parametrize(("stated", "expected"), [
    ("CC0", "CC0"), ("CC0 1.0", "CC0"), ("CC0 1.0 Universal", "CC0"),
    ("Public domain", "Public domain"), ("PD-shelf", "Public domain"),
    ("CC BY 2.0", "CC BY 2.0"), ("CC BY-SA 4.0", "CC BY-SA 4.0"), ("CC BY-SA 3.0", "CC BY-SA 3.0"),
    ("CC BY SA 4.0", "CC BY-SA 4.0"), ("CC-BY-SA 2.5", "CC BY-SA 2.5"),
    ("Attribution-Share Alike 4.0 International", "CC BY-SA 4.0"),
    ("Creative Commons Attribution 4.0 International", "CC BY 4.0"),
    ("cc-by-sa 4.0", "CC BY-SA 4.0"),
    ("CC BY-NC 4.0", None), ("CC BY-NC-SA 3.0", None), ("CC BY-ND 4.0", None),
    ("GNU Free Documentation License", None), ("CC BY-SA", None), ("CC BY 4.0 or later (also NC)", None),
    ("Maybe", None), ("Fair use of a synthetic cover", None), ("", None), (None, None),
])
def test_only_the_four_reusable_licences_pass(stated, expected):
    assert photos.license_ok(stated) == expected


def test_current_commons_markup_parses():
    """Commons (late 2026) previews from thumb.wikimedia.org with tracking queries, entity-encodes the licence
    template's class names, and puts the author's name in the cell beside the "Author" label."""
    name = "Sample_Person_2026_(cropped).jpg"
    enc = "Sample_Person_2026_%28cropped%29.jpg"
    html = (
        '<div id="file"><a href="#"><img src="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/af/'
        f'{enc}/500px-{enc}?utm_source=commons.wikimedia.org&amp;utm_content=thumbnail"></a></div>'
        '<table><tr><td id="fileinfotpl_aut" class="fileinfo-paramfield">Author</td>'
        '<td>Example Office (sample)</td></tr></table>'
        '<span class="licensetpl&#95;short" style="display:none;">CC BY 4.0 </span>'
        '<span class="licensetpl&#95;long" style="display:none;">Creative Commons Attribution 4.0 </span>'
    )
    page = photos.parse_commons_page(html, file_name=name, page_url=f"https://commons.wikimedia.org/wiki/File:{name}")
    assert page is not None
    assert page.license == "CC BY 4.0"
    assert page.credit == "Example Office (sample)"
    assert page.thumb_url == (f"https://upload.wikimedia.org/wikipedia/commons/thumb/a/af/{enc}/330px-{enc}")
