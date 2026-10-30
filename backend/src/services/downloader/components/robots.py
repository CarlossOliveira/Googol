"""Robots: which URLs a site's robots.txt lets the Downloader crawl.

Layer 2 (downloader component). Sits next to web: the worker asks it before calling web.fetch. The parsing of the
rules is the standard library's ``urllib.robotparser``; this class only downloads the file (with a timeout and the
Downloader's User-Agent) and keeps what it read for a while, one entry per site.
"""

import logging
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)

#: Seconds a site's rules are kept before robots.txt is downloaded again (``ROBOTS_TTL`` in googol.properties).
ROBOTS_TTL = 3600
#: Most bytes read from a robots.txt (the standard asks crawlers for at least 500 KiB).
#: Not a setting: it is the size the standard gives.
MAX_ROBOTS_BYTES = 500 * 1024


class Robots:
    """Answers "may I download this URL?" from the robots.txt of its site.

    Thread-safe: the workers of a Downloader share one. Two workers that meet a new site at the same time may both
    download its robots.txt; the answer is the same, so only the lock around the cache matters.

    Attributes:
        timeout (float): Seconds a site may take to send its robots.txt.
        user_agent (str): The User-Agent sent to the sites and matched against the rules.
        ttl (float): Seconds the rules of a site are kept.
        rules (dict[str, tuple[RobotFileParser, float]]): For each site (``scheme://host:port``), its rules and the
            ``time.monotonic()`` instant they expire.
        lock (threading.Lock): Protects ``rules``.
    """

    def __init__(self, timeout, user_agent, ttl=ROBOTS_TTL):
        """Start with no rules; each site is downloaded the first time one of its URLs is asked about.

        Args:
            timeout (float): Seconds a site may take to send its robots.txt.
            user_agent (str): The User-Agent sent to the sites and matched against the rules.
            ttl (float): Seconds the rules of a site are kept.
        """
        self.timeout = timeout
        self.user_agent = user_agent
        self.ttl = ttl
        # ponytail: one entry per site, never evicted (a few hundred bytes each); a size-limited cache if a crawl
        # reaches millions of sites. Crawl-delay is not obeyed either: the politeness here is robots.txt rules only.
        self.rules = {}
        self.lock = threading.Lock()

    def allowed(self, url):
        """Tell whether the site's robots.txt lets the Downloader crawl a URL.

        A site whose robots.txt cannot be read (server error, timeout, no connection) or is forbidden (401, 403) is
        treated as closed to us. One that has none (404 and other client errors) is open. A failure to read the file
        is not kept, so it is asked for again with the next URL of that site.

        Args:
            url (str): An http(s) URL that passed is_safe_url.

        Returns:
            bool: True if the URL may be downloaded.
        """
        parts = urlsplit(url)
        site = parts.scheme + "://" + parts.netloc
        now = time.monotonic()
        with self.lock:
            cached = self.rules.get(site)
        if cached is not None and cached[1] > now:
            return cached[0].can_fetch(self.user_agent, url)
        rules, keep = self._download(site)
        if keep:
            with self.lock:
                self.rules[site] = (rules, now + self.ttl)
        return rules.can_fetch(self.user_agent, url)

    def _download(self, site):
        """Download and parse the robots.txt of a site.

        Args:
            site (str): ``scheme://host:port`` of the site.

        Returns:
            tuple[RobotFileParser, bool]: The rules, and whether they are worth keeping (False when the answer was a
            failure to read the file rather than the site's own word).
        """
        rules = RobotFileParser()
        request = Request(site + "/robots.txt", headers={"User-Agent": self.user_agent})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                text = response.read(MAX_ROBOTS_BYTES).decode("utf-8", "replace")
        except HTTPError as e:
            if e.code in (401, 403):
                rules.disallow_all = True
                return rules, True
            if 400 <= e.code < 500:
                rules.allow_all = True
                return rules, True
            log.warning("robots.txt unavailable", extra={"site": site, "error": repr(e)})
            rules.disallow_all = True
            return rules, False
        except (OSError, ValueError) as e:  # URLError and timeouts are OSErrors
            log.warning("robots.txt unavailable", extra={"site": site, "error": repr(e)})
            rules.disallow_all = True
            return rules, False
        rules.parse(text.splitlines())
        rules.modified()  # can_fetch refuses everything until the rules have a time
        return rules, True
