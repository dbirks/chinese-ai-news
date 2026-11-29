"""Acceptance coverage for SSRF, rights projection, and admin authorization."""
import json
import re
import socket
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from fastapi.routing import APIRoute

from cain import config
from cain.api.app import create_app
from cain.api.schemas import StoryCard
from cain.fetch.safe import FetchError, fetch
from cain.jobs import runner, scheduler

from .conftest import admin, rfc822, rows, scalar


def test_private_article_url_is_rejected(pipe, web, monkeypatch):
    """AC-22: an extracted feed item cannot reach a private address."""
    pipe.source("ssrf", items=[{"slug": "unused", "title": "示例：私有地址", "paragraphs": None}])
    web.feed("/ssrf/feed.xml", [{"title": "示例：私有地址", "link": web.url("/x")}])
    scheduler.tick()
    while not scalar("SELECT count(*) FROM jobs WHERE kind = 'extract'"):
        assert runner.run_one("acc-worker", limits={}, lease_s=600)
    monkeypatch.setattr(config.settings(), "fetch_allow_private", False)
    pipe.drain(tick=False)
    assert web.hits("/x") == 0
    assert scalar("SELECT count(*) FROM articles WHERE status = 'published'") == 0
    job = rows("SELECT state, error_class FROM jobs WHERE kind = 'extract'")[0]
    assert job == {"state": "dead", "error_class": "permanent"}


@respx.mock
def test_redirect_to_private_address_is_rejected(monkeypatch):
    """AC-22: every redirect destination is independently checked for SSRF."""
    monkeypatch.setattr(config.settings(), "fetch_allow_private", False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
    ])
    route = respx.get("http://93.184.216.34/").mock(
        return_value=httpx.Response(302, headers={"Location": "http://10.0.0.1/"})
    )
    with pytest.raises(FetchError) as exc:
        fetch("http://example.org/")
    assert route.called
    assert exc.value.error_class == "permanent"
    assert "10.0.0.1" in str(exc.value)


def test_related_cards_do_not_expose_summary_only_source_text(pipe, client):
    """AC-20: related lists contain only allowlisted cards for summary-only stories."""
    paragraphs = [
        ["示例开源工具使用不同的缓存机制来处理长文本请求。" * 4,
         "示例团队记录了缓存失效时的测量结果和限制条件。" * 4],
        ["示例开源社区讨论如何为开发者提供更易懂的接口文档。" * 4,
         "示例维护者描述了文档版本和协作流程中的具体问题。" * 4],
    ]
    now = datetime.now(UTC)
    for i, text in enumerate(paragraphs):
        pipe.source(f"related_{i}", items=[{"slug": "story", "title": f"示例：开源故事{i}",
                    "paragraphs": text, "date": rfc822(now - timedelta(hours=i + 1))}])
        pipe.drain()
    ids = [row["id"] for row in rows("SELECT id FROM articles ORDER BY created_at")]
    assert len(ids) == 2
    response = client.get(f"/api/articles/{ids[1]}")
    assert response.status_code == 200
    related = response.json()["related"]
    card = next(card for card in related if card["id"] == str(ids[0]))
    assert card["mode"] == "summary_only"
    assert set(card) == set(StoryCard.model_fields)
    StoryCard.model_validate(card)
    encoded = json.dumps(related, ensure_ascii=False)
    for paragraph in (paragraph for group in paragraphs for paragraph in group):
        assert paragraph not in encoded
    assert all("reading" not in item and "tldr" not in item for item in related)


def _admin_routes(routes):
    for route in routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/admin/"):
            yield route
        yield from _admin_routes(getattr(route, "routes", []))
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _admin_routes(original.routes)


def _endpoints():
    routes = [r for r in _admin_routes(create_app().routes) if r.path != "/api/admin/login"]
    assert routes
    for route in routes:
        for method in route.methods:
            path = re.sub(r"\{[^}]+\}", "x", route.path)
            marks = []
            yield pytest.param(method, path, marks=marks, id=f"{method} {path}")


@pytest.mark.parametrize(("method", "path"), list(_endpoints()))
def test_admin_requires_session(client, method, path):
    """AC-26: every admin endpoint rejects unauthenticated requests without data leaks."""
    response = client.request(method, path)
    assert response.status_code == 401, response.text
    assert set(response.json()) == {"error"}
    assert set(response.json()["error"]) == {"code", "message", "request_id"}


@pytest.mark.parametrize(("method", "path"), [p for p in _endpoints() if p.values[0] in {"POST", "PATCH", "DELETE"}])
def test_admin_unsafe_methods_require_csrf(client, method, path):
    """AC-26: authenticated unsafe admin requests require the CSRF header."""
    admin(client)
    client.headers.pop("X-CSRF")
    response = client.request(method, path)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "csrf"
