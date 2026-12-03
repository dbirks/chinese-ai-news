"""Shared test helper for the publication completeness policy (ADR 0005, D-038).

The remaining flag lives in ``config/pipeline.toml`` under ``[publication]`` and every reader gets
it through :func:`cain.publish.gate.publication_config`, so one monkeypatch of that function pins
the policy for the gate, the routing in ``screen``/``review_summary`` and the publisher at once — no
temp TOML files, no dependence on what the operator happens to have tuned today.

Since D-038 the full-translation requirement is **not** a flag: a publishable decision always has
mode ``full``, so an article without a complete, reviewed translation never publishes and there is
no summary/excerpt/link card to fall back to. ``require_summary`` stays a switch (a complete
translation may ship without a TL;DR when it is off), and so does the ``max_chars`` throughput guard.

Usage in a test module that wants the shipped policy explicitly::

    from publication_policy import full_only_publication  # noqa: F401  (fixture)

    pytestmark = pytest.mark.usefixtures("full_only_publication")
"""
from __future__ import annotations

from typing import Any

import pytest

from cain.publish import gate

#: the released policy: an approved summary is required, and the queue keeps its length guard
FULL_ONLY: dict[str, Any] = {"require_summary": True, "max_chars": 20000}
#: everything off: publish a complete translation as soon as it is reviewed, however long it is
LOOSE: dict[str, Any] = {"require_summary": False, "max_chars": 0}


def set_publication(monkeypatch: pytest.MonkeyPatch, **flags: Any) -> dict[str, Any]:
    """Pin ``[publication]`` for this test; keys not given fall back to the loose policy."""
    publication = {**LOOSE, **flags}
    monkeypatch.setattr(gate, "publication_config", lambda: publication)
    return publication


@pytest.fixture
def legacy_publication(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Keep the name some suites import: completeness beyond the gate's own full-translation rule
    is off, so these tests exercise the projection with the minimum the gate asks for."""
    return set_publication(monkeypatch, **LOOSE)


@pytest.fixture
def full_only_publication(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The shipped policy: nothing publishes until its translation *and* its summary are done."""
    return set_publication(monkeypatch, **FULL_ONLY)
