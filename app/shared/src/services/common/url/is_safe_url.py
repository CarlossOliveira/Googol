"""is_safe_url: the one check every external URL goes through before it is queued, stored or requested.

Layer 1 (common). Used where a URL enters the system (Gateway), by whoever receives one directly (Barrel, Downloader's
fetch) and to filter the links found in pages.
"""

import ipaddress
from urllib.parse import urlsplit

#: Longest URL accepted when the caller does not give a limit, in characters (``MAX_URL_LENGTH`` in googol.properties).
MAX_URL_LENGTH = 2048


#: Longest host name (253) and longest label of it (63), as DNS defines them. Not settings.
MAX_HOST_LENGTH = 253
MAX_LABEL_LENGTH = 63

#: Characters that never belong to a host name: they only appear in tricks (percent escapes, backslash as a slash...).
FORBIDDEN_HOST_CHARACTERS = '%\\<>"^`|{}'


def is_valid_host(host: str) -> bool:
    """Tell whether a host is an IP address or a well formed name: no empty or too long label, no odd characters."""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    for character in host:
        if character in FORBIDDEN_HOST_CHARACTERS:
            return False
    name = host.removesuffix(".")  # "example.com." (the root dot) is a valid name
    if name == "" or len(name) > MAX_HOST_LENGTH:
        return False
    for label in name.split("."):
        if label == "" or len(label) > MAX_LABEL_LENGTH:
            return False
    return True


def is_safe_url(url: object, max_length: int = MAX_URL_LENGTH) -> bool:
    """Tell whether a URL is a plain http(s) URL that is safe to queue, store and request.

    Rejected: a URL that is not a string, is too long (``max_length``), has a space, a line break or any other
    control character (CRLF would let it inject headers or lines into a request, a log or a protocol), a scheme
    other than http/https (file:, javascript:, gopher:...), no host, a user:password@ part (it hides the real host
    in links) a host that is not a valid name or IP address (empty or too long labels, a percent sign, a backslash...) or an invalid port. Characters outside ASCII are fine: the Downloader percent-encodes them.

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
    if not parts.hostname or not is_valid_host(parts.hostname):
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return port is None or port > 0
