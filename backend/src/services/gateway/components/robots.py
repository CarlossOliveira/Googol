"""Robots: the robots.txt rules of the sites, kept for all the Downloaders.

Layer 2 (gateway component). The Gateway downloads nothing: the workers of the Downloaders download a site's robots.txt
and publish it here (RPC PublishRobots), and every worker of every Downloader asks here (RPC CanFetch). So a site's
robots.txt is downloaded once, not once per Downloader. The parsing of the rules is the standard library's
``urllib.robotparser``, which does no network access when it is given the text.
"""

import threading
import time
from urllib.robotparser import RobotFileParser

from services.common.url.site_of import site_of

#: Seconds a site's rules are kept before a worker has to publish them again (``ROBOTS_TTL`` in googol.properties).
ROBOTS_TTL = 3600
#: User-Agent the rules are read for when the caller does not say (``USER_AGENT`` in googol.properties, the one the
#: workers send). It is only used to pick the rules that apply to the crawler; nothing is sent with it.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
#: Most bytes of a robots.txt that are kept (the standard asks crawlers for at least 500 KiB). Not a setting: it is the
#: size the standard gives, and the same one the workers read.
MAX_ROBOTS_BYTES = 500 * 1024


class Robots:
    """What each site's robots.txt allows, as published by the workers.

    Thread-safe: every call of the Gateway shares one.

    Attributes:
        user_agent (str): The User-Agent the rules are read for.
        ttl (float): Seconds the rules of a site are kept.
        rules (dict[str, tuple[RobotFileParser, float]]): For each site (``scheme://host:port``), its rules and the
            ``time.monotonic()`` instant they expire.
        lock (threading.Lock): Protects ``rules``.
    """

    def __init__(self, user_agent=USER_AGENT, ttl=ROBOTS_TTL):
        """Start with no rules; the workers fill them in as they meet new sites.

        Args:
            user_agent (str): The User-Agent the rules are read for.
            ttl (float): Seconds the rules of a site are kept.
        """
        self.user_agent = user_agent
        self.ttl = ttl
        # ponytail: one entry per site, never evicted (a few hundred bytes each); a size-limited cache if a crawl
        # reaches millions of sites. Crawl-delay is not obeyed either: the politeness here is robots.txt rules only.
        self.rules = {}
        self.lock = threading.Lock()

    def check(self, url):
        """Tell whether the rules published for the URL's site allow it.

        Args:
            url (str): An http(s) URL that passed is_safe_url.

        Returns:
            bool | None: True if it may be downloaded, False if not, None if there are no rules for the site (never
            published, or expired): the asking worker must then publish them.
        """
        with self.lock:
            entry = self.rules.get(site_of(url))
        if entry is None or entry[1] <= time.monotonic():
            return None
        return entry[0].can_fetch(self.user_agent, url)

    def store(self, site, status, text):
        """Keep what a site's robots.txt answered.

        A 2xx answer gives the rules in ``text``. 401 and 403 close the whole site. Any other client error (404...) means
        the site has no rules: everything is open. A server error says nothing about the site, so it is not kept.

        Args:
            site (str): ``scheme://host:port`` of the site.
            status (int): HTTP status of the site's /robots.txt.
            text (str): Its body.

        Returns:
            bool: True if the rules were kept, False for a status that is not kept (5xx and the rest).
        """
        rules = RobotFileParser()
        if 200 <= status < 300:
            rules.parse(text.splitlines())
            rules.modified()  # can_fetch refuses everything until the rules have a time
        elif status in (401, 403):
            rules.disallow_all = True
        elif 400 <= status < 500:
            rules.allow_all = True
        else:
            return False
        with self.lock:
            self.rules[site] = (rules, time.monotonic() + self.ttl)
        return True
