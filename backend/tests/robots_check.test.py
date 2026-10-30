"""Tests of RobotsCheck: the worker asks the Gateway, and downloads and publishes a robots.txt only for a new site."""

import unittest

import helpers
from services.downloader.components.robots_check import RobotsCheck
from services.gateway.components.robots import Robots
from stubs.proto import googol_pb2

RULES = b"User-agent: *\nDisallow: /private\n"


class GatewayWithRobots:
    """A GatewayStub that answers CanFetch and PublishRobots with a real Robots store.

    Attributes:
        robots (Robots): The store.
        published (list[tuple[str, int]]): (site, status) of each PublishRobots, in order.
    """

    def __init__(self):
        """Start with an empty store."""
        self.robots = Robots("test-agent")
        self.published = []

    def CanFetch(self, request, timeout=None):
        """Answer from the store.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.CanFetchResponse: known, and allowed.
        """
        verdict = self.robots.check(request.url)
        if verdict is None:
            return googol_pb2.CanFetchResponse(known=False, allowed=False)
        return googol_pb2.CanFetchResponse(known=True, allowed=verdict)

    def PublishRobots(self, request, timeout=None):
        """Keep the rules in the store.

        Args:
            request (googol_pb2.RobotsRequest): The site, status and body.
            timeout (float | None): Ignored.
        """
        self.published.append((request.site, request.status))
        self.robots.store(request.site, request.status, request.text)


class RobotsCheckTest(unittest.TestCase):
    """RobotsCheck gets rules from the Gateway, and only downloads and publishes them for a site it does not know."""

    def setUp(self):
        """A local site with a robots.txt, a Gateway with an empty store and a RobotsCheck."""
        routes = {"/robots.txt": (200, "text/plain", RULES)}
        self.server, self.base, self.hits = helpers.start_web_server(routes)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.routes = routes
        self.gateway = GatewayWithRobots()
        self.check = RobotsCheck(2, 1, "test-agent")

    def test_new_site_is_downloaded_published_and_answered(self):
        """The first URL of a site downloads its robots.txt, publishes it and is answered by its rules."""
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/private/x"))
        self.assertEqual(self.gateway.published, [(self.base, 200)])
        self.assertEqual(self.hits["/robots.txt"], 1)

    def test_known_site_is_not_downloaded_again(self):
        """Once the Gateway has the rules, no worker downloads that robots.txt again (this one or another's)."""
        self.check.allowed(self.gateway, self.base + "/a")
        other_worker = RobotsCheck(2, 1, "test-agent")
        self.assertTrue(other_worker.allowed(self.gateway, self.base + "/public"))
        self.assertFalse(other_worker.allowed(self.gateway, self.base + "/private/y"))
        self.assertEqual(self.hits["/robots.txt"], 1)
        self.assertEqual(len(self.gateway.published), 1)

    def test_site_without_robots_txt_is_open_and_published(self):
        """A 404 is published too (the other Downloaders learn the site has no rules), and everything is allowed."""
        del self.routes["/robots.txt"]
        self.assertTrue(self.check.allowed(self.gateway, self.base + "/private/x"))
        self.assertEqual(self.gateway.published, [(self.base, 404)])

    def test_unreadable_robots_txt_closes_the_url_and_publishes_nothing(self):
        """A 503 refuses the URL and is not published, so the next URL of the site tries the download again."""
        self.routes["/robots.txt"] = (503, "text/plain", b"down")
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/a"))
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/b"))
        self.assertEqual(self.gateway.published, [])
        self.assertEqual(self.hits["/robots.txt"], 2)

    def test_unreachable_site_is_closed_and_publishes_nothing(self):
        """A site that refuses the connection is not crawled, and nothing is published."""
        self.assertFalse(self.check.allowed(self.gateway, "http://localhost:1/page"))
        self.assertEqual(self.gateway.published, [])


if __name__ == "__main__":
    unittest.main()
