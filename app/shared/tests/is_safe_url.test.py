"""Tests of is_safe_url: the check every external URL goes through (security at the system's borders)."""

import unittest

from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url


class IsSafeUrlTest(unittest.TestCase):
    """is_safe_url accepts plain http(s) URLs and nothing else."""

    def test_accepts_plain_http_and_https(self) -> None:
        """Plain http and https URLs, with port, path, query and fragment, pass."""
        for url in (
            "http://example.com",
            "https://example.com/a/b?c=d#e",
            "http://localhost:8000/x",
            "https://example.com:8443/",
        ):
            self.assertTrue(is_safe_url(url), url)

    def test_accepts_non_ascii_characters(self) -> None:
        """Non-ASCII characters are fine: the Downloader percent-encodes them."""
        self.assertTrue(is_safe_url("http://example.com/Página_principal"))

    def test_rejects_other_schemes(self) -> None:
        """Only http and https: file:, javascript:, ftp:, mailto: and friends are refused."""
        for url in ("file:///etc/passwd", "javascript:alert(1)", "ftp://example.com/x", "mailto:a@b.c", "gopher://x"):
            self.assertFalse(is_safe_url(url), url)

    def test_rejects_missing_host(self) -> None:
        """A URL without a host is refused."""
        for url in ("http://", "https:///path", "example.com", ""):
            self.assertFalse(is_safe_url(url), url)

    def test_rejects_credentials_in_the_url(self) -> None:
        """user:password@ hides the real host in links, so it is refused."""
        self.assertFalse(is_safe_url("http://user:pass@example.com/"))
        self.assertFalse(is_safe_url("http://user@example.com/"))

    def test_rejects_invalid_ports(self) -> None:
        """Ports that are not numbers, are zero or are out of range are refused."""
        for url in ("http://example.com:abc/", "http://example.com:99999/", "http://example.com:0/"):
            self.assertFalse(is_safe_url(url), url)

    def test_rejects_spaces_and_control_characters(self) -> None:
        """Spaces, CRLF (header injection), ESC and NUL are refused."""
        for url in (
            "http://exa mple.com/",
            "http://example.com/\r\nHost: evil.com",
            "http://example.com/\x1b[31m",
            "http://example.com/\x00",
            "http://example.com/\ta",
        ):
            self.assertFalse(is_safe_url(url), repr(url))

    def test_rejects_too_long_urls(self) -> None:
        """A URL over MAX_URL_LENGTH is refused, one of exactly that length passes."""
        prefix = "http://example.com/"
        self.assertTrue(is_safe_url(prefix + "a" * (MAX_URL_LENGTH - len(prefix))))
        self.assertFalse(is_safe_url(prefix + "a" * (MAX_URL_LENGTH - len(prefix) + 1)))

    def test_rejects_non_strings(self) -> None:
        """Anything that is not a string is refused instead of raising."""
        for value in (None, 123, b"http://example.com", ["http://example.com"]):
            self.assertFalse(is_safe_url(value), repr(value))

    def test_rejects_malformed_hosts(self) -> None:
        """Empty or too long labels, percent escapes, backslashes and the like in the host are refused."""
        for url in (
            "http://a..b/",
            "http://.example.com/",
            "http://exa%2fmple.com/",
            "http://exa\\mple.com/",
            "http://" + "a" * 64 + ".com/",
            "http://" + ".".join(["abcdefghi"] * 30) + "/",
        ):
            self.assertFalse(is_safe_url(url), url)

    def test_accepts_ip_addresses_and_the_root_dot(self) -> None:
        """IPv4, IPv6 and a name ending in a dot are valid hosts."""
        for url in ("http://127.0.0.1:8080/", "http://[::1]/", "http://example.com./"):
            self.assertTrue(is_safe_url(url), url)


if __name__ == "__main__":
    unittest.main()
