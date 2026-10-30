"""RobotsCheck: ask a Gateway whether a URL may be downloaded, publishing the site's robots.txt when it is new.

Layer 2 (downloader component). The Gateway keeps one cache of robots.txt rules for every Downloader but downloads
nothing itself. So the worker asks it (CanFetch); if the Gateway has no rules for the site, the worker downloads the
site's robots.txt (web.fetch_robots), publishes it (PublishRobots) and asks again. The next worker to meet that site,
of this Downloader or any other, gets the answer at once.
"""

import logging

from services.common.url.site_of import site_of
from services.downloader.components.web import USER_AGENT, fetch_robots
from stubs.proto import googol_pb2

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class RobotsCheck:
    """The worker's side of the robots.txt cache. Holds no state: one per worker, or shared, either works.

    Attributes:
        fetch_timeout (float): Seconds a web server may take to send its robots.txt.
        rpc_timeout (float): Seconds for a Gateway call.
        user_agent (str): The User-Agent sent to the web servers.
    """

    def __init__(self, fetch_timeout, rpc_timeout, user_agent=USER_AGENT):
        """Remember the timeouts and the User-Agent.

        Args:
            fetch_timeout (float): Seconds a web server may take to send its robots.txt.
            rpc_timeout (float): Seconds for a Gateway call.
            user_agent (str): The User-Agent sent to the web servers.
        """
        self.fetch_timeout = fetch_timeout
        self.rpc_timeout = rpc_timeout
        self.user_agent = user_agent

    def allowed(self, stub, url):
        """Tell whether the site's robots.txt lets the Downloader download a URL.

        A site whose robots.txt cannot be read (server error, timeout, no connection) counts as closed for this URL,
        and nothing is published, so the next URL of that site tries again.

        Args:
            stub (googol_pb2_grpc.GatewayStub): The Gateway the URL came from, whose cache is used.
            url (str): An http(s) URL.

        Returns:
            bool: True if it may be downloaded.

        Raises:
            grpc.RpcError: The Gateway did not answer (the worker skips the URL).
        """
        request = googol_pb2.UrlRequest(url=url)
        answer = stub.CanFetch(request, timeout=self.rpc_timeout)
        if answer.known:
            return answer.allowed
        site = site_of(url)
        try:
            status, text = fetch_robots(site, self.fetch_timeout, self.user_agent)
        except (OSError, ValueError) as e:  # URLError and timeouts are OSErrors
            log.warning("robots.txt unavailable", extra={"site": site, "error": repr(e)})
            return False
        if status >= 500:
            log.warning("robots.txt unavailable", extra={"site": site, "status": status})
            return False
        stub.PublishRobots(googol_pb2.RobotsRequest(site=site, status=status, text=text), timeout=self.rpc_timeout)
        answer = stub.CanFetch(request, timeout=self.rpc_timeout)
        return answer.known and answer.allowed
