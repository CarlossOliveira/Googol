"""site_of: the site (scheme, host and port) a URL belongs to, which is what a robots.txt is about.

Layer 1 (common). The Gateway keys its robots.txt rules by it and the Downloader's workers publish them under it, so
both must compute it the same way.
"""

from urllib.parse import urlsplit

#: The port each scheme uses when the URL has none, left out of the site so ``http://a.test:80`` and ``http://a.test``
#: are one site. Not a setting: it is how http and https are defined.
DEFAULT_PORTS = {"http": 80, "https": 443}


def site_of(url: str) -> str:
    """Return the site of a URL.

    Returns:
        str: ``scheme://host[:port]`` in lower case (host names are not case sensitive, so ``Example.com`` and
        ``example.com`` are one site), without path, query, fragment or the scheme's default port.

    Raises:
        ValueError: The port is not a number from 0 to 65535 (``is_safe_url`` refuses such a URL first).
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = "[" + host + "]"  # an IPv6 address
    port = parts.port
    if port is None or port == DEFAULT_PORTS.get(parts.scheme):
        return parts.scheme + "://" + host
    return parts.scheme + "://" + host + ":" + str(port)
