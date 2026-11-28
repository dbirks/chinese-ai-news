"""Source connectors: pick one by `sources.adapter` and call `discover()` (SRC-03/SRC-04).

`version` is bumped by the person who changes an adapter so polls stay interpretable (SRC-02).
"""
from cain.sources.adapters.base import FeedItem, PollResult, SourceAdapter
from cain.sources.adapters.html_list import DEFAULT_MAX_ITEMS, HtmlListAdapter
from cain.sources.adapters.rss import RssAdapter

ADAPTERS: dict[str, SourceAdapter] = {
    "rss": RssAdapter(),
    "html_list": HtmlListAdapter(),
}

__all__ = ["ADAPTERS", "DEFAULT_MAX_ITEMS", "FeedItem", "HtmlListAdapter", "PollResult", "RssAdapter", "SourceAdapter"]
