"""Tests of Robots: the Gateway's store of the robots.txt rules that the workers publish (it downloads nothing)."""

import unittest

from services.gateway.components.robots import Robots

RULES = "User-agent: *\nDisallow: /private\nAllow: /private/open\n"
SITE = "http://site.test"


class RobotsTest(unittest.TestCase):
    """Robots answers from the published rules and says "unknown" for a site nobody published."""

    def test_unknown_site_is_unknown(self):
        """No rules published: the answer is None, so the asking worker publishes them."""
        self.assertIsNone(Robots("test-agent").check(SITE + "/page"))

    def test_disallowed_paths_are_refused_and_the_rest_allowed(self):
        """A path under Disallow is refused, an Allow inside it and every other path are accepted."""
        robots = Robots("test-agent")
        self.assertTrue(robots.store(SITE, 200, RULES))
        self.assertFalse(robots.check(SITE + "/private/secret"))
        self.assertTrue(robots.check(SITE + "/private/open"))
        self.assertTrue(robots.check(SITE + "/public"))

    def test_missing_robots_txt_allows_everything(self):
        """A 404 (or any client error but 401 and 403) means the site sets no rules."""
        robots = Robots("test-agent")
        self.assertTrue(robots.store(SITE, 404, ""))
        self.assertTrue(robots.check(SITE + "/anything"))

    def test_forbidden_robots_txt_closes_the_site(self):
        """A 401 or 403 on robots.txt is read as "keep out"."""
        for status in (401, 403):
            robots = Robots("test-agent")
            self.assertTrue(robots.store(SITE, status, ""))
            self.assertFalse(robots.check(SITE + "/anything"), status)

    def test_server_error_is_not_kept(self):
        """A 5xx says nothing about the site: nothing is stored, the site stays unknown."""
        robots = Robots("test-agent")
        self.assertFalse(robots.store(SITE, 503, ""))
        self.assertIsNone(robots.check(SITE + "/page"))

    def test_sites_are_separate(self):
        """The rules of one site (host, scheme and port) never apply to another."""
        robots = Robots("test-agent")
        robots.store(SITE, 200, "User-agent: *\nDisallow: /\n")
        self.assertFalse(robots.check(SITE + "/page"))
        self.assertIsNone(robots.check("https://site.test/page"))
        self.assertIsNone(robots.check("http://site.test:8080/page"))
        self.assertIsNone(robots.check("http://other.test/page"))

    def test_rules_expire_after_the_ttl(self):
        """Once the time to live is over the site is unknown again, so a worker publishes fresh rules."""
        robots = Robots("test-agent", ttl=60)
        robots.store(SITE, 200, RULES)
        self.assertTrue(robots.check(SITE + "/public"))
        robots.rules[SITE] = (robots.rules[SITE][0], 0)  # expired
        self.assertIsNone(robots.check(SITE + "/public"))

    def test_published_again_replaces_the_rules(self):
        """A new publication replaces the old rules of the site."""
        robots = Robots("test-agent")
        robots.store(SITE, 200, "User-agent: *\nDisallow: /\n")
        robots.store(SITE, 404, "")
        self.assertTrue(robots.check(SITE + "/page"))


if __name__ == "__main__":
    unittest.main()
