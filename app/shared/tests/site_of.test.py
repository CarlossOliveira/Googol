"""Tests of site_of: the key of a site's robots.txt, the same for every spelling of the same site."""

import unittest

from services.common.url.site_of import site_of


class SiteOfTest(unittest.TestCase):
    """site_of keeps scheme, host and port, in lower case, without the default port."""

    def test_path_query_and_fragment_are_dropped(self) -> None:
        """Only scheme, host and port remain."""
        self.assertEqual(site_of("http://localhost:8000/a/b?c=d#e"), "http://localhost:8000")

    def test_case_does_not_make_another_site(self) -> None:
        """Host names are not case sensitive: Example.com and example.com are one site."""
        self.assertEqual(site_of("HTTP://Example.COM/x"), site_of("http://example.com/y"))
        self.assertEqual(site_of("http://Example.COM/x"), "http://example.com")

    def test_default_port_is_left_out(self) -> None:
        """http://a.test:80 and http://a.test are one site, and so are the https ones with 443."""
        self.assertEqual(site_of("http://a.test:80/"), "http://a.test")
        self.assertEqual(site_of("https://a.test:443/"), "https://a.test")
        self.assertEqual(site_of("https://a.test:80/"), "https://a.test:80")
        self.assertEqual(site_of("http://a.test:443/"), "http://a.test:443")

    def test_ipv6_keeps_its_brackets(self) -> None:
        """An IPv6 host is written in brackets, with its port after them."""
        self.assertEqual(site_of("http://[::1]:8080/x"), "http://[::1]:8080")


if __name__ == "__main__":
    unittest.main()
