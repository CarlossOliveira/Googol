"""PageData: a whole page as the Barrel handles it, after cleaning.

Layer 2 (barrel types). The shape ``clean_page`` returns and ``Index.add`` and ``Index.pages`` take and give.
"""

from typing import TypedDict


class PageData(TypedDict):
    """The url, title, snippet, words (in order, repeated) and links of a page."""

    url: str
    title: str
    snippet: str
    words: list[str]
    links: list[str]
