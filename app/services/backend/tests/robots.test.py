"""Tests of Robots: the Gateway's store of the robots.txt files that the workers publish (it downloads and reads nothing)."""

import unittest

from services.gateway.components.robots import Robots

RULES = "User-agent: *\nDisallow: /private\n"
SITE = "http://site.test"


class RobotsTest(unittest.TestCase):
    """Robots gives back what a worker published for a site, and says "nothing" for a site nobody published."""

    def test_unknown_site_is_none(self) -> None:
        """Nothing published: the answer is None, so the asking worker downloads and publishes the robots.txt."""
        self.assertIsNone(Robots().get(SITE + "/page"))

    def test_published_file_is_given_back_for_any_url_of_the_site(self) -> None:
        """The status and the body come back for every URL of the site, whatever its path."""
        robots = Robots()
        self.assertTrue(robots.store(SITE, 200, RULES))
        self.assertEqual(robots.get(SITE + "/private/secret"), (200, RULES))
        self.assertEqual(robots.get(SITE + "/"), (200, RULES))

    def test_client_errors_are_kept_without_a_body(self) -> None:
        """A 404 (no rules), a 401 or a 403 (closed) are kept: the other Downloaders learn them too."""
        for status in (401, 403, 404):
            robots = Robots()
            self.assertTrue(robots.store(SITE, status, "ignored"))
            self.assertEqual(robots.get(SITE + "/x"), (status, ""))

    def test_server_error_is_not_kept(self) -> None:
        """A 5xx says nothing about the site: nothing is stored, the site stays unknown."""
        robots = Robots()
        for status in (500, 503, 301, 100):
            self.assertFalse(robots.store(SITE, status, ""), status)
        self.assertIsNone(robots.get(SITE + "/page"))

    def test_sites_are_separate(self) -> None:
        """What was published for a site (host, scheme and port) never answers for another."""
        robots = Robots()
        robots.store(SITE, 200, RULES)
        self.assertIsNone(robots.get("https://site.test/page"))
        self.assertIsNone(robots.get("http://site.test:8080/page"))
        self.assertIsNone(robots.get("http://other.test/page"))

    def test_file_expires_after_the_ttl(self) -> None:
        """Once the time to live is over the site is unknown again, so a worker publishes it afresh."""
        robots = Robots(ttl=60)
        robots.store(SITE, 200, RULES)
        self.assertIsNotNone(robots.get(SITE + "/page"))
        status, text, _ = robots.files[SITE]
        robots.files[SITE] = (status, text, 0)  # expired
        self.assertIsNone(robots.get(SITE + "/page"))

    def test_published_again_replaces_the_file(self) -> None:
        """A new publication replaces the old one."""
        robots = Robots()
        robots.store(SITE, 200, RULES)
        robots.store(SITE, 404, "")
        self.assertEqual(robots.get(SITE + "/page"), (404, ""))

    def test_oldest_site_goes_when_the_cap_is_reached(self) -> None:
        """Past ``max_sites`` the site published longest ago is dropped, so nobody can fill the memory."""
        robots = Robots(max_sites=2)
        robots.store("http://a.test", 200, RULES)
        robots.store("http://b.test", 200, RULES)
        robots.store("http://a.test", 200, RULES)  # published again: now the newest
        robots.store("http://c.test", 200, RULES)
        self.assertEqual(len(robots.files), 2)
        self.assertIsNone(robots.get("http://b.test/x"))
        self.assertIsNotNone(robots.get("http://a.test/x"))
        self.assertIsNotNone(robots.get("http://c.test/x"))


if __name__ == "__main__":
    unittest.main()
