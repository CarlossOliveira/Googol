"""Tests of Robots: what a site's robots.txt lets the Downloader crawl, and how long the answer is kept."""

import unittest

import helpers
from services.downloader.components.robots import Robots

RULES = b"User-agent: *\nDisallow: /private\nAllow: /private/open\n"


class RobotsTest(unittest.TestCase):
    """Robots follows the rules of the site's robots.txt and fails closed when it cannot read them."""

    def start_site(self, routes):
        """Start a local Web server.

        Args:
            routes (dict): The routes, as helpers.start_web_server takes them.

        Returns:
            str: Its base URL.
        """
        server, base, self.hits = helpers.start_web_server(routes)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return base

    def test_disallowed_paths_are_refused_and_the_rest_allowed(self):
        """A path under Disallow is refused, an Allow inside it and every other path are accepted."""
        base = self.start_site({"/robots.txt": (200, "text/plain", RULES)})
        robots = Robots(2, "test-agent")
        self.assertFalse(robots.allowed(base + "/private/secret"))
        self.assertTrue(robots.allowed(base + "/private/open"))
        self.assertTrue(robots.allowed(base + "/public"))

    def test_missing_robots_txt_allows_everything(self):
        """A 404 means the site sets no rules."""
        base = self.start_site({})
        self.assertTrue(Robots(2, "test-agent").allowed(base + "/anything"))

    def test_forbidden_robots_txt_closes_the_site(self):
        """A 403 on robots.txt is read as "keep out"."""
        base = self.start_site({"/robots.txt": (403, "text/plain", b"no")})
        self.assertFalse(Robots(2, "test-agent").allowed(base + "/anything"))

    def test_unreadable_robots_txt_closes_the_site_but_is_asked_again(self):
        """A 503 refuses the URL, is not remembered, and the next URL asks for the file again."""
        base = self.start_site({"/robots.txt": (503, "text/plain", b"down")})
        robots = Robots(2, "test-agent")
        self.assertFalse(robots.allowed(base + "/a"))
        self.assertFalse(robots.allowed(base + "/b"))
        self.assertEqual(self.hits["/robots.txt"], 2)

    def test_unreachable_site_is_closed(self):
        """A site that refuses the connection is not crawled."""
        self.assertFalse(Robots(2, "test-agent").allowed("http://localhost:1/page"))

    def test_rules_are_kept_for_the_ttl(self):
        """robots.txt is downloaded once for many URLs of a site, and again once the time to live is over."""
        base = self.start_site({"/robots.txt": (200, "text/plain", RULES)})
        robots = Robots(2, "test-agent", ttl=60)
        robots.allowed(base + "/a")
        robots.allowed(base + "/b")
        self.assertEqual(self.hits["/robots.txt"], 1)
        robots.rules[base] = (robots.rules[base][0], 0)  # expired
        robots.allowed(base + "/c")
        self.assertEqual(self.hits["/robots.txt"], 2)


if __name__ == "__main__":
    unittest.main()
