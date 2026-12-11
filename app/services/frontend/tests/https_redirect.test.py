"""Tests of the HTTP to HTTPS redirect (``web.components.https_redirect``)."""

import unittest

from starlette.testclient import TestClient

from web.components.https_redirect import create_redirect_app


class HttpsRedirectTest(unittest.TestCase):
    """The plain-HTTP app sends every request to the same path on the HTTPS port."""

    def setUp(self) -> None:
        """Make a client that does not follow redirects."""
        self.client = TestClient(create_redirect_app(8443), follow_redirects=False)

    def test_search_goes_to_https_with_path_and_query(self) -> None:
        """A search over HTTP gets a 308 to the same path and query on the HTTPS port."""
        reply = self.client.get("/search?q=a%20b&page=1", headers={"host": "exemplo.pt:8080"})
        self.assertEqual(reply.status_code, 308)
        self.assertEqual(reply.headers["location"], "https://exemplo.pt:8443/search?q=a%20b&page=1")

    def test_host_without_port_and_ipv6(self) -> None:
        """A host without a port and a bracketed IPv6 address both work."""
        self.assertEqual(
            self.client.get("/", headers={"host": "exemplo.pt"}).headers["location"], "https://exemplo.pt:8443/"
        )
        self.assertEqual(self.client.get("/", headers={"host": "[::1]:80"}).headers["location"], "https://[::1]:8443/")

    def test_bad_host_is_refused(self) -> None:
        """A ``Host`` with a path, a space or a second host is a 400, never a redirect."""
        for host in ("evil.test/x", "a b", "a@evil.test", ""):
            with self.subTest(host=host):
                self.assertEqual(self.client.get("/", headers={"host": host}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
