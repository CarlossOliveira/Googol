"""clean_page: make a page received from another process safe to store.

Layer 2 (barrel component). A barrel is reachable by anyone on the network, so it cleans what it stores whoever sent
it: the Downloaders' IndexPage and the other Barrels' GetPages (PeerSync) both go through here.
"""

from services.barrel.types.page_data import PageData
from services.common.text.clean_text import clean_text
from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url
from stubs.proto import googol_pb2

#: Most characters stored of a page's title and of its snippet, when the caller does not say (``MAX_TEXT``).
MAX_TEXT = 300


def clean_page(
    page: googol_pb2.Page, max_text: int = MAX_TEXT, max_url_length: int = MAX_URL_LENGTH
) -> PageData | None:
    """Return a page with a safe URL, cleaned title and snippet, and only the safe links.

    Args:
        max_text (int): Most characters stored of the title and of the snippet.

    Returns:
        dict | None: {url, title, snippet, words, links}, or None if the page's own URL is not safe (it must be
        dropped).
    """
    if not is_safe_url(page.url, max_url_length):
        return None
    links: list[str] = []
    for link in page.links:
        if is_safe_url(link, max_url_length):
            links.append(link)
    return {
        "url": page.url,
        "title": clean_text(page.title, max_text),
        "snippet": clean_text(page.snippet, max_text),
        "words": list(page.words),
        "links": links,
    }
