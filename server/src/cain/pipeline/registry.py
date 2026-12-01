"""Import every stage module so its ``@register`` decorator runs (ARCHITECTURE §4).

``load_all`` is the worker's (and every test's) entry point for "make the implemented stages
claimable". Stages are written by different people at different times, so the module list is
append-only and a module that cannot be imported is skipped: an unclaimed job kind is simply never
picked up by ``runner.run_one`` (which claims registered kinds only) — exactly the behaviour wanted
while a stage is still in progress.

Because ``runner.HANDLERS`` is a process-global that tests may reset, re-loading has to *re-register*,
not merely re-import: modules already in ``sys.modules`` are re-executed.

    cain worker → load_all() → runner.run_forever(...)
"""
from __future__ import annotations

import importlib
import logging
import sys

logger = logging.getLogger("cain.pipeline.registry")

__all__ = ["STAGE_MODULES", "load_all"]

#: job kinds in pipeline order — append new stages here (module name = file under cain/pipeline)
STAGE_MODULES: tuple[str, ...] = (
    "poll_source",
    "extract",
    "screen",
    "summarize",
    "review_summary",
    "translate",
    "review_translation",
    "annotate",
    "profile_entities",
    "publish",
    "title_gloss",  # D-033 extras: both run after a publication, never before
    "voice_quote",
    "glossary_chars",  # D-033: per glossary entry, no article of its own
    "trends_job",
    "featured_job",
    "reconcile",
    "dead_hooks",
)


def load_all(*, refresh: bool = True) -> list[str]:
    """Import (and by default re-execute) the implemented stage modules.

    Returns the module names whose import succeeded; failures are logged and skipped so one broken
    stage cannot stop the worker from serving the others.
    """
    loaded: list[str] = []
    for name in STAGE_MODULES:
        module_name = f"cain.pipeline.{name}"
        try:
            module = sys.modules.get(module_name)
            if module is not None and refresh:
                importlib.reload(module)  # re-run the @register decorators
            else:
                importlib.import_module(module_name)
        except ImportError as exc:
            logger.debug("stage %s is not available yet: %s", name, exc)
            continue
        except Exception:
            logger.exception("stage %s failed to import", name)
            continue
        loaded.append(name)
    return loaded
