"""is_safe_url: the one check every external URL goes through before it is queued, stored or requested.

Layer 1 (common). Used where a URL enters the system (Gateway), by whoever receives one directly (Barrel, Downloader's
fetch) and to filter the links found in pages.
"""

from urllib.parse import urlsplit

#: Longest URL accepted when the caller does not give a limit, in characters (``MAX_URL_LENGTH`` in googol.properties).
MAX_URL_LENGTH = 2048


def is_safe_url(url, max_length=MAX_URL_LENGTH):
    """Tell whether a URL is a plain http(s) URL that is safe to queue, store and request.

    Rejected: a URL that is not a string, is too long (``max_length``), has a space, a line break or any other
    control character (CRLF would let it inject headers or lines into a request, a log or a protocol), a scheme
    other than http/https (file:, javascript:, gopher:...), no host, a user:password@ part (it hides the real host
    in links) or an invalid port. Characters outside ASCII are fine: the Downloader percent-encodes them.

    Args:
        url (str): The URL, as received.
        max_length (int): Longest URL accepted, in characters.

    Returns:
        bool: True if it passes every check.
    """
    if not isinstance(url, str) or len(url) > max_length:
        return False
    for character in url:
        if character.isspace() or not character.isprintable():
            return False
    try:
        parts = urlsplit(url)
        port = parts.port  # reading it raises ValueError when it is not a number in range
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    if not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return port is None or port > 0
