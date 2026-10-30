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


class Robots:
    """The robots.txt that the workers published, by site.

    Thread-safe: every call of the Gateway shares one.

    Attributes:
        ttl (float): Seconds a published robots.txt is kept.
        files (dict[str, tuple[int, str, float]]): For each site (``scheme://host:port``), the HTTP status of its
            /robots.txt, its body and the ``time.monotonic()`` instant they expire.
        lock (threading.Lock): Protects ``files``.
    """

    def __init__(self, ttl=ROBOTS_TTL):
        """Start with nothing; the workers fill it in as they meet new sites.

        Args:
            ttl (float): Seconds a published robots.txt is kept.
        """
        self.ttl = ttl
        # ponytail: one entry per site, never evicted (the body is at most 500 KiB, usually a few hundred bytes); a
        # size-limited cache if a crawl reaches millions of sites
        self.files = {}
        self.lock = threading.Lock()

    def get(self, url):
        """Return the robots.txt published for the URL's site.

        Args:
            url (str): An http(s) URL that passed is_safe_url.

        Returns:
            tuple[int, str] | None: The HTTP status of the site's /robots.txt and its body, or None if nothing is
            published for the site (never, or expired): the asking worker must then publish it.
        """
        with self.lock:
            entry = self.files.get(site_of(url))
        if entry is None or entry[2] <= time.monotonic():
            return None
        return entry[0], entry[1]

    def store(self, site, status, text):
        """Keep what a site's robots.txt answered.

        A 2xx answer has the rules in ``text``; a 4xx one (404 means the site has none, 401 and 403 close it) is kept
        with an empty body. Anything else says nothing about the site and is not kept.

        Args:
            site (str): ``scheme://host:port`` of the site.
            status (int): HTTP status of the site's /robots.txt.
            text (str): Its body.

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
            self.files[site] = (status, body, time.monotonic() + self.ttl)
        return True
