"""SearchPage: one page of search results, as the JSON API answers it.

Layer 2 (type).
"""

from typing import TypedDict


class Result(TypedDict):
    """One page found: its address, its title and a short quote of its text (all plain text, never HTML)."""

    url: str
    title: str
    snippet: str


class SearchResults(TypedDict):
    """The body of ``GET /api/search``: one page of results. Where the other pages are is in the ``Link`` header."""

    query: str
    page: int
    page_size: int
    results: list[Result]


class SearchPage(TypedDict):
    """The results of one page of a search (``page_size`` at most) and where the neighbouring pages are."""

    query: str
    page: int
    page_size: int
    results: list[Result]
    has_previous: bool
    has_next: bool
