"""Robots: the robots.txt files of the sites, kept for all the Downloaders.

Layer 2 (gateway component). The Gateway downloads nothing and reads none of the rules: the workers of the Downloaders
download a site's robots.txt and publish it here (RPC PublishRobots), and every worker of every Downloader fetches it
from here (RPC GetRobots) and applies the rules itself, for its own User-Agent. So a site's robots.txt is downloaded once,
not once per Downloader.
"""

import threading
import time

from services.common.url.site_of import site_of

#: Seconds a site's robots.txt is kept before a worker has to publish it again (``ROBOTS_TTL`` in googol.properties).
ROBOTS_TTL = 3600
#: Most bytes of a robots.txt that are kept (the standard asks crawlers for at least 500 KiB). Not a setting: it is the
#: size the standard gives, and the same one the workers read.
MAX_ROBOTS_BYTES = 500 * 1024

#: Most sites kept when the caller does not say (``ROBOTS_MAX_SITES`` in googol.properties).
MAX_SITES = 10000


class Robots:
    """The robots.txt that the workers published, by site.

    Thread-safe: every call of the Gateway shares one.
    """

    def __init__(self, ttl: float = ROBOTS_TTL, max_sites: int = MAX_SITES) -> None:
        """Start with nothing; the workers fill it in as they meet new sites.

        Args:
            ttl (float): Seconds a site's robots.txt is kept.
            max_sites (int): Most sites kept; past it the one published longest ago is dropped (anyone who can call
                PublishRobots could otherwise fill the Gateway's memory with sites).
        """
        self.ttl = ttl
        self.max_sites = max_sites
        self.files: dict[str, tuple[int, str, float]] = {}
        self.lock = threading.Lock()

    def get(self, url: str) -> tuple[int, str] | None:
        """Return the robots.txt published for the URL's site.

        Returns:
            tuple[int, str] | None: The HTTP status of the site's /robots.txt and its body, or None if nothing is
            published for the site (never, or expired): the asking worker must then publish it.
        """
        with self.lock:
            entry = self.files.get(site_of(url))
        if entry is None or entry[2] <= time.monotonic():
            return None
        return entry[0], entry[1]

    def store(self, site: str, status: int, text: str) -> bool:
        """Keep what a site's robots.txt answered.

        A 2xx answer has the rules in ``text``; a 4xx one (404 means the site has none, 401 and 403 close it) is kept
        with an empty body. Anything else says nothing about the site and is not kept.

        Returns:
            bool: True if it was kept, False for a status that is not kept (5xx and the rest).
        """
        if 200 <= status < 300:
            body = text
        elif 400 <= status < 500:
            body = ""
        else:
            return False
        with self.lock:
            self.files.pop(site, None)  # a dict keeps insertion order: the oldest publication is the first key
            self.files[site] = (status, body, time.monotonic() + self.ttl)
            while len(self.files) > self.max_sites:
                del self.files[next(iter(self.files))]
        return True
