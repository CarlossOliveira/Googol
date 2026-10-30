"""site_of: the site (scheme, host and port) a URL belongs to, which is what a robots.txt is about.

Layer 1 (common). The Gateway keys its robots.txt rules by it and the Downloader's workers publish them under it, so
both must compute it the same way.
"""

from urllib.parse import urlsplit


def site_of(url):
    """Return the site of a URL.

    Args:
        url (str): An http(s) URL that passed is_safe_url.

    Returns:
        str: ``scheme://host:port`` as written in the URL (``http://localhost:8000``), without path, query or
        fragment. Host names are not lower-cased, so ``Example.com`` and ``example.com`` are two sites.
    """
    parts = urlsplit(url)
    return parts.scheme + "://" + parts.netloc
