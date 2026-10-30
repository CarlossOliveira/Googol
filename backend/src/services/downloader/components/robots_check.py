"""RobotsCheck: may this worker download a URL? It reads the site's robots.txt from the Gateway, or publishes it.

Layer 2 (downloader component). Two caches keep the robots.txt of a site from being downloaded or asked for again:

- the Gateway's, one for every Downloader: it holds the robots.txt that any worker published (GetRobots) but downloads
  nothing and reads none of the rules;
- the Downloader's own, for ``local_ttl`` seconds: the rules, already parsed, so a site met recently costs no call at
  all, not even to the Gateway. One RobotsCheck is shared by every worker of a Downloader, so the cache is too.

A site that neither cache knows is downloaded (web.fetch_robots) and published (PublishRobots), so the next
Downloader gets it from the Gateway. Workers that meet the same new site at the same time wait for the first one, and
find the rules in the cache: the site costs one Gateway call and one download, not one per worker.
"""

import logging
import threading
import time
from urllib.robotparser import RobotFileParser

from services.common.url.site_of import site_of
from services.downloader.components.web import USER_AGENT, fetch_robots
from stubs.proto import googol_pb2

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)
#: Seconds a worker keeps the rules of a site before asking the Gateway again, when the caller does not say
#: (``ROBOTS_LOCAL_TTL`` in googol.properties).
ROBOTS_LOCAL_TTL = 300


class RobotsCheck:
    """The Downloader's side of the robots.txt caches. Thread-safe: one per Downloader, shared by its workers.

    Attributes:
        fetch_timeout (float): Seconds a web server may take to send its robots.txt.
        rpc_timeout (float): Seconds for a Gateway call.
        user_agent (str): The User-Agent sent to the web servers, which the rules are read for.
        local_ttl (float): Seconds the Downloader keeps the rules of a site.
        lock (threading.Lock): Guards rules and site_locks. Never held while calling the Gateway or a web server.
        rules (dict[str, tuple[RobotFileParser, float]]): For each site (``scheme://host:port``), its rules and the
            ``time.monotonic()`` instant they expire.
        site_locks (dict[str, threading.Lock]): For each site, the lock held while its rules are being loaded, so
            only one worker loads them.
    """

    def __init__(self, fetch_timeout, rpc_timeout, user_agent=USER_AGENT, local_ttl=ROBOTS_LOCAL_TTL):
        """Start with no rules.

        Args:
            fetch_timeout (float): Seconds a web server may take to send its robots.txt.
            rpc_timeout (float): Seconds for a Gateway call.
            user_agent (str): The User-Agent sent to the web servers.
            local_ttl (float): Seconds the Downloader keeps the rules of a site.
        """
        self.fetch_timeout = fetch_timeout
        self.rpc_timeout = rpc_timeout
        self.user_agent = user_agent
        self.local_ttl = local_ttl
        self.lock = threading.Lock()
        # ponytail: one entry per site, never evicted (rules are small); a size-limited cache for millions of sites
        self.rules = {}
        self.site_locks = {}

    def allowed(self, stub, url):
        """Tell whether the site's robots.txt lets the Downloader download a URL.

        A site whose robots.txt cannot be read (server error, timeout, no connection) counts as closed for this URL,
        and nothing is published or kept, so the next URL of that site tries again.

        Args:
            stub (googol_pb2_grpc.GatewayStub): The Gateway the URL came from, whose cache is used.
            url (str): An http(s) URL.

        Returns:
            bool: True if it may be downloaded.

        Raises:
            grpc.RpcError: The Gateway did not answer (the worker skips the URL).
        """
        site = site_of(url)
        rules = self._cached(site)
        if rules is None:
            with self._site_lock(site):
                rules = self._cached(site)  # a worker that held the lock may have loaded them meanwhile
                if rules is None:
                    rules = self._load(stub, site, url)
                if rules is None:
                    return False
        return rules.can_fetch(self.user_agent, url)

    def _cached(self, site):
        """Return the rules kept for a site, if they have not expired.

        Args:
            site (str): ``scheme://host:port``.

        Returns:
            RobotFileParser | None: The rules, or None if the Downloader does not have them (or they expired).
        """
        with self.lock:
            cached = self.rules.get(site)
        if cached is not None and cached[1] > time.monotonic():
            return cached[0]
        return None

    def _site_lock(self, site):
        """Return the lock that serialises the loading of a site's rules, creating it the first time.

        Args:
            site (str): ``scheme://host:port``.

        Returns:
            threading.Lock: The site's lock.
        """
        with self.lock:
            if site not in self.site_locks:
                # ponytail: one lock per site, never evicted, like the rules
                self.site_locks[site] = threading.Lock()
            return self.site_locks[site]

    def _load(self, stub, site, url):
        """Get a site's rules from the Gateway, or download and publish its robots.txt, and keep them.

        Args:
            stub (googol_pb2_grpc.GatewayStub): The Gateway the URL came from.
            site (str): ``scheme://host:port``.
            url (str): The URL being checked (the Gateway looks its site up).

        Returns:
            RobotFileParser | None: The rules; None if the robots.txt cannot be read (nothing is kept or published).

        Raises:
            grpc.RpcError: The Gateway did not answer.
        """
        answer = stub.GetRobots(googol_pb2.UrlRequest(url=url), timeout=self.rpc_timeout)
        if answer.known:
            status = answer.status
            text = answer.text
        else:
            try:
                status, text = fetch_robots(site, self.fetch_timeout, self.user_agent)
            except (OSError, ValueError) as e:  # URLError and timeouts are OSErrors
                log.warning("robots.txt unavailable", extra={"site": site, "error": repr(e)})
                return None
            if status >= 500:
                log.warning("robots.txt unavailable", extra={"site": site, "status": status})
                return None
            stub.PublishRobots(googol_pb2.RobotsRequest(site=site, status=status, text=text), timeout=self.rpc_timeout)
        rules = self._rules_from(status, text)
        with self.lock:
            self.rules[site] = (rules, time.monotonic() + self.local_ttl)
        return rules

    def _rules_from(self, status, text):
        """Read what a site's robots.txt answered.

        Args:
            status (int): HTTP status of the site's /robots.txt.
            text (str): Its body.

        Returns:
            RobotFileParser: The rules: 2xx gives those in ``text``, 401 and 403 close the site, any other client
            error (404...) leaves it open, and anything else is treated as closed.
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
            rules.disallow_all = True
        return rules
