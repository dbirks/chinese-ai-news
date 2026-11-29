"""Shared test helper for the publication completeness policy (ADR 0005).

The flags live in ``config/pipeline.toml`` under ``[publication]`` and every stage reads them
through :func:`cain.publish.gate.publication_config`, so one monkeypatch of that function pins the
policy for the gate, the routing in ``screen``/``review_summary`` and the publisher at once — no
temp TOML files, no dependence on what the operator happens to have tuned today.

Usage in a test module whose expectations predate ADR 0005::

    from publication_policy import legacy_publication  # noqa: F401  (fixture)

    pytestmark = pytest.mark.usefixtures("legacy_publication")
"""
from __future__ import annotations

from typing import Any

import pytest

from cain.publish import gate

#: ADR 0004 behaviour: publish whatever the rights and reviews allow, summary/link cards included
LEGACY: dict[str, Any] = {"require_full_translation": False, "require_summary": False, "max_chars": 0}
#: ADR 0005 behaviour (what config/pipeline.toml ships): complete articles only
FULL_ONLY: dict[str, Any] = {"require_full_translation": True, "require_summary": True,
                             "max_chars": 20000}


def set_publication(monkeypatch: pytest.MonkeyPatch, **flags: Any) -> dict[str, Any]:
    """Pin ``[publication]`` for this test; keys not given fall back to the legacy policy."""
    publication = {**LEGACY, **flags}
    monkeypatch.setattr(gate, "publication_config", lambda: publication)
    return publication


@pytest.fixture
def legacy_publication(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Today's behaviour, explicitly: cards with whatever the article has may still publish."""
    return set_publication(monkeypatch, **LEGACY)


@pytest.fixture
def full_only_publication(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The ADR 0005 policy: nothing publishes until its translation and summary are done."""
    return set_publication(monkeypatch, **FULL_ONLY)
