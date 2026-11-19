"""SearchHit: one result of ``Index.search``.

Layer 2 (barrel types).
"""

from typing import TypedDict


class SearchHit(TypedDict):
    """The url, title and snippet of a page that matched a search."""

    url: str
    title: str
    snippet: str
