"""Tests of web: downloading a page (fetch) and extracting what the Barrels index (parse, BeautifulSoup)."""

import io
import socket
import threading
import time
import unittest
from http.client import HTTPResponse
from typing import cast
from unittest import mock
from http.client import HTTPMessage
from urllib.error import HTTPError, URLError
from urllib.request import Request

import helpers

from services.downloader.components import web
from services.downloader.components.web import MAX_SNIPPET, MAX_WORDS, fetch, parse
from stubs.proto import googol_pb2

PAGE_URL = "http://site.test/page.html"
HTML = """<html><head><title>  Hello\x1b World </title>
<style>.hidden { color: red }</style><script>var secret = 1;</script></head>
<body><p>Universidade de Coimbra</p>
<a href="/other">other</a>
<a href="/other#again">other again</a>
<a href="http://x.test/a#frag">external</a>
<a href="#top">this page</a>
<a href="page.html">this page again</a>
<a href="javascript:alert(1)">script</a>
<a href="mailto:a@b.test">mail</a>
</body></html>"""


class ParseTest(unittest.TestCase):
    """parse turns HTML into the page the Barrels index: title, snippet, words and links."""

    def test_title_is_plain_text(self) -> None:
        """The title is cleaned of control characters and extra spaces."""
        page = parse(PAGE_URL, HTML)
        self.assertEqual(page["title"], "Hello World")
        self.assertNotIn("\x1b", page["title"])

    def test_title_falls_back_to_the_url(self) -> None:
        """A page without a title is shown by its URL."""
        self.assertEqual(parse(PAGE_URL, "<p>text</p>")["title"], PAGE_URL)

    def test_scripts_and_styles_are_not_indexed(self) -> None:
        """Words from <script> and <style> never reach the index or the snippet."""
        page = parse(PAGE_URL, HTML)
        self.assertIn("universidade", page["words"])
        self.assertIn("coimbra", page["words"])
        self.assertNotIn("secret", page["words"])
        self.assertNotIn("hidden", page["words"])
        self.assertNotIn("secret", page["snippet"])

    def test_words_keep_order_and_repeats(self) -> None:
        """Words come in text order with repeats."""
        self.assertEqual(parse(PAGE_URL, "<p>a b a</p>")["words"], ["a", "b", "a"])

    def test_links_are_absolute_without_fragment_and_without_the_page_itself(self) -> None:
        """Links are made absolute, lose #fragment, repeat once and never point to the page itself."""
        page = parse(PAGE_URL, HTML)
        self.assertEqual(page["links"], ["http://site.test/other", "http://x.test/a"])

    def test_relative_links_are_resolved_against_the_page(self) -> None:
        """Relative links resolve against the page's own URL."""
        html = '<a href="../up">1</a><a href="sub/x">2</a>'
        page = parse("http://site.test/dir/page.html", html)
        self.assertEqual(page["links"], ["http://site.test/dir/sub/x", "http://site.test/up"])

    def test_only_http_links(self) -> None:
        """javascript:, mailto: and file: links are dropped."""
        html = '<a href="javascript:x()">1</a><a href="mailto:a@b.test">2</a><a href="file:///etc/passwd">3</a>'
        self.assertEqual(parse(PAGE_URL, html)["links"], [])

    def test_limits(self) -> None:
        """The snippet and the number of words are capped."""
        page = parse(PAGE_URL, "<p>" + "word " * (MAX_WORDS + 10) + "</p>")
        self.assertEqual(len(page["words"]), MAX_WORDS)
        self.assertLessEqual(len(page["snippet"]), MAX_SNIPPET)

    def test_number_of_words_is_a_setting(self) -> None:
        """Parse keeps only max_words words when told so."""
        page = parse(PAGE_URL, "<p>a b c d e</p>", max_words=3)
        self.assertEqual(page["words"], ["a", "b", "c"])

    def test_broken_html_does_not_raise(self) -> None:
        """Invalid HTML gives a page, not an exception."""
        page = parse(PAGE_URL, "<<<>>> <a href='  <p>unclosed")
        self.assertEqual(page["url"], PAGE_URL)

    def test_page_fits_the_grpc_message(self) -> None:
        """The dict has exactly the fields of googol.proto's Page."""
        page = googol_pb2.Page(**parse(PAGE_URL, HTML))
        self.assertEqual(page.url, PAGE_URL)
        self.assertEqual(list(page.links), ["http://site.test/other", "http://x.test/a"])


class FetchTest(unittest.TestCase):
    """fetch downloads HTML pages and treats everything else as a dead link."""

    def setUp(self) -> None:
        """Start a local Web server and make the retry pauses instant."""
        routes: dict[str, helpers.Route] = {
            "/ok": (200, "text/html; charset=utf-8", "<html>Olá</html>".encode("utf-8")),
            "/text": (200, "text/plain", b"plain"),
            "/flaky": self.flaky,
            "/down": (503, "text/plain", b"unavailable"),
            "/P%C3%A1gina": (200, "text/html", b"<html>accent</html>"),
        }
        self.server, self.base, self.hits = helpers.start_web_server(routes)
        patcher = mock.patch.object(web, "RETRY_PAUSES", (0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def flaky(self, hit: int) -> helpers.Response:
        """Answer 503 the first time and the page after that.

        Args:
            hit (int): How many times the path was requested.

        Returns:
            tuple: status, content type and body.
        """
        if hit == 1:
            return (503, "text/plain", b"try again")
        return (200, "text/html", b"<html>now ok</html>")

    def test_downloads_html_with_its_charset(self) -> None:
        """An HTML page is returned decoded with its charset."""
        self.assertEqual(fetch(self.base + "/ok", 5), "<html>Olá</html>")

    def test_non_html_is_skipped(self) -> None:
        """A page that is not HTML gives None."""
        self.assertIsNone(fetch(self.base + "/text", 5))

    def test_missing_page_is_an_error_and_not_retried(self) -> None:
        """404 raises at once (a dead link), with a single request."""
        with self.assertRaises(HTTPError) as error:
            fetch(self.base + "/missing", 5)
        self.assertEqual(error.exception.code, 404)
        self.assertEqual(self.hits["/missing"], 1)

    def test_temporary_server_error_is_retried(self) -> None:
        """503 is tried again, and the page that follows is returned."""
        self.assertEqual(fetch(self.base + "/flaky", 5), "<html>now ok</html>")
        self.assertEqual(self.hits["/flaky"], 2)

    def test_server_error_that_stays_gives_up(self) -> None:
        """A 503 that never ends is tried 3 times (1 + the two pauses) and then raised."""
        with self.assertRaises(HTTPError) as error:
            fetch(self.base + "/down", 5)
        self.assertEqual(error.exception.code, 503)
        self.assertEqual(self.hits["/down"], 3)

    def test_retry_pauses_are_a_setting(self) -> None:
        """On a 503, one pause means one retry (2 requests); no pauses means no retry (1 more request)."""
        with self.assertRaises(HTTPError):
            fetch(self.base + "/down", 5, retry_pauses=(0,))
        self.assertEqual(self.hits["/down"], 2)
        with self.assertRaises(HTTPError):
            fetch(self.base + "/down", 5, retry_pauses=())
        self.assertEqual(self.hits["/down"], 3)

    def test_unreachable_server(self) -> None:
        """A server that refuses the connection is a dead link (URLError)."""
        with self.assertRaises(URLError):
            fetch("http://localhost:1/", 2)

    def test_unsafe_url_is_never_requested(self) -> None:
        """The worker does not trust the Gateway: an unsafe URL raises ValueError without any request."""
        for url in ("file:///etc/passwd", "http://exa mple.test/", "http://user:pw@localhost/", "ftp://localhost/x"):
            with self.assertRaises(ValueError):
                fetch(url, 2)
        self.assertEqual(self.hits, {})

    def test_non_ascii_url_is_percent_encoded(self) -> None:
        """A URL with accents is requested percent-encoded."""
        self.assertEqual(fetch(self.base + "/Página", 5), "<html>accent</html>")


class SlowServerTest(unittest.TestCase):
    """A server that sends its body one byte at a time must not hold a worker: the whole download has a deadline."""

    def setUp(self) -> None:
        """Start a server that sends the headers at once and then one byte every 0.05 s."""
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.base = "http://127.0.0.1:%d" % self.listener.getsockname()[1]
        self.stop = threading.Event()
        thread = threading.Thread(target=self.serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.listener.close)
        self.addCleanup(self.stop.set)

    def serve(self) -> None:
        """Answer every connection with a 200 and a body that arrives very slowly."""
        self.listener.settimeout(0.2)
        while not self.stop.is_set():
            try:
                connection, _ = self.listener.accept()
            except OSError:
                continue
            with connection:
                try:
                    connection.recv(4096)
                    connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n")
                    while not self.stop.is_set():
                        connection.sendall(b"x")
                        time.sleep(0.05)
                except OSError:
                    pass

    def test_slow_body_is_cut_at_the_deadline(self) -> None:
        """Every wait is far below ``timeout``, yet the download ends near ``deadline`` seconds (TimeoutError)."""
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            fetch(self.base + "/", 5, deadline=0.5)
        self.assertLess(time.monotonic() - started, 2)

    def test_slow_robots_is_cut_at_the_deadline(self) -> None:
        """The same goes for a robots.txt."""
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            web.fetch_robots(self.base, 5, deadline=0.5)
        self.assertLess(time.monotonic() - started, 2)


class ReadWithinTest(unittest.TestCase):
    """_read_within reads up to a limit and gives up at the deadline."""

    class Fake:
        """A response that gives ``size`` bytes, ``block`` at a time, each after ``pause`` seconds."""

        def __init__(self, size: int, block: int = 10, pause: float = 0) -> None:
            """Remember how much there is and how fast it comes."""
            self.left = size
            self.block = block
            self.pause = pause

        def read1(self, amount: int) -> bytes:
            """Return the next piece."""
            time.sleep(self.pause)
            piece = min(self.left, self.block, amount)
            self.left -= piece
            return b"x" * piece

    def read(self, fake: "ReadWithinTest.Fake", limit: int, deadline: float) -> bytes:
        """Call _read_within on a fake response."""
        return web._read_within(cast(HTTPResponse, fake), limit, deadline, time.monotonic())

    def test_reads_everything_up_to_the_end(self) -> None:
        """A fast body arrives complete."""
        self.assertEqual(len(self.read(self.Fake(95), 1000, 5)), 95)

    def test_stops_at_the_limit(self) -> None:
        """No more than ``limit`` bytes are kept."""
        self.assertEqual(len(self.read(self.Fake(1000), 100, 5)), 100)

    def test_gives_up_at_the_deadline(self) -> None:
        """A body that is still coming when the deadline passes raises TimeoutError."""
        with self.assertRaises(TimeoutError):
            self.read(self.Fake(1000, block=1, pause=0.02), 1000, 0.1)


class RedirectTest(unittest.TestCase):
    """SafeRedirect follows a redirect only to a safe URL and never from a public site to a private address."""

    PRIVATE_HOSTS = ("internal.test", "localhost")

    def setUp(self) -> None:
        """Decide by host name which hosts count as private, so no DNS is needed."""
        patcher = mock.patch.object(web, "_is_private", side_effect=self.is_private)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.handler = web.SafeRedirect()

    def is_private(self, host: str) -> bool:
        """Say whether a test host name is private."""
        return host in self.PRIVATE_HOSTS

    def redirect(self, origin: str, target: str) -> object:
        """Ask the handler about a 302 from ``origin`` to ``target``."""
        return self.handler.redirect_request(Request(origin), io.BytesIO(), 302, "Found", HTTPMessage(), target)

    def test_public_to_private_is_refused(self) -> None:
        """A public page that redirects to an internal address is a dead link (HTTPError 302)."""
        for target in ("http://internal.test/admin", "http://localhost:8080/"):
            with self.assertRaises(HTTPError, msg=target) as caught:
                self.redirect("http://public.test/x", target)
            self.assertEqual(caught.exception.code, 302)

    def test_unsafe_target_is_refused(self) -> None:
        """A redirect to another scheme (ftp, file) or with a user:password part is refused."""
        for target in ("ftp://public.test/f", "file:///etc/passwd", "http://u:p@public.test/"):
            with self.assertRaises(HTTPError, msg=target):
                self.redirect("http://public.test/x", target)

    def test_public_to_public_is_followed(self) -> None:
        """A normal redirect gives the new request."""
        self.assertIsNotNone(self.redirect("http://public.test/x", "http://other.test/y"))

    def test_private_to_private_is_followed(self) -> None:
        """A page already on a private host may redirect inside it (the local test pages do)."""
        self.assertIsNotNone(self.redirect("http://localhost/x", "http://internal.test/y"))


class IsPrivateTest(unittest.TestCase):
    """_is_private recognises addresses that are not on the public Internet."""

    def test_addresses(self) -> None:
        """Loopback, private and link-local addresses are private; a public one is not; an unresolvable name is."""
        for host in ("127.0.0.1", "10.1.2.3", "192.168.0.1", "169.254.169.254", "::1"):
            self.assertTrue(web._is_private(host), host)
        self.assertFalse(web._is_private("8.8.8.8"))
        with mock.patch.object(socket, "getaddrinfo", side_effect=OSError):
            self.assertTrue(web._is_private("no-such-host.invalid"))


class FetchRobotsTest(unittest.TestCase):
    """fetch_robots gives the status and body of a site's robots.txt, for the worker to publish."""

    def setUp(self) -> None:
        """Start a local Web server with a robots.txt that can be changed."""
        self.routes = {"/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /áé\n".encode("utf-8"))}
        self.server, self.base, self.hits = helpers.start_web_server(self.routes)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_returns_status_and_text(self) -> None:
        """A 200 gives its status and the decoded body."""
        self.assertEqual(web.fetch_robots(self.base, 5), (200, "User-agent: *\nDisallow: /áé\n"))

    def test_error_status_is_a_result(self) -> None:
        """A 404 or a 503 is returned with an empty body, not raised: the worker publishes or decides on it."""
        del self.routes["/robots.txt"]
        self.assertEqual(web.fetch_robots(self.base, 5), (404, ""))
        self.routes["/robots.txt"] = (503, "text/plain", b"down")
        self.assertEqual(web.fetch_robots(self.base, 5), (503, ""))

    def test_unreachable_site_raises(self) -> None:
        """A site that refuses the connection raises URLError: there is nothing to publish."""
        with self.assertRaises(URLError):
            web.fetch_robots("http://localhost:1", 2)

    def test_unsafe_site_is_never_requested(self) -> None:
        """The worker does not trust what it is given: an unsafe site raises ValueError without any request."""
        for site in ("file:///etc", "http://exa mple.test", "http://user:pw@localhost"):
            with self.assertRaises(ValueError):
                web.fetch_robots(site, 2)
        self.assertEqual(self.hits, {})


if __name__ == "__main__":
    unittest.main()
