"""ParsedPage: a page as ``web.parse`` returns it and the Outbox delivers it.

Layer 2 (downloader types). Same fields as the gRPC ``Page`` message, so ``googol_pb2.Page(**page)`` builds one.
"""

from typing import TypedDict


class ParsedPage(TypedDict):
    """The url, title, snippet, words (in order, repeated) and links of a downloaded page."""

    url: str
    title: str
    snippet: str
    words: list[str]
    links: list[str]
