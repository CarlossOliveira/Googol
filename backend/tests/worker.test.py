"""Tests of Worker: crawling URLs from the Gateways, the buffer, and pausing (without losing pages) when Barrels fail."""

import time
import unittest
from unittest import mock

import grpc


import helpers
from services.downloader.components.robots import Robots
from services.downloader.worker import Worker
from stubs.proto import googol_pb2

HTML_A = b'<html><head><title>A</title></head><body>coimbra <a href="/b">b</a></body></html>'
HTML_B = b"<html><head><title>B</title></head><body>porto</body></html>"


class FakeGatewayStub:
    """A GatewayStub with a list of URLs to hand out.

    Attributes:
        urls (list[str]): What NextUrl gives, in order; "" when it is empty.
        next_calls (int): How many NextUrl calls were made.
        added (list[list[str]]): The links of each AddUrls.
        indexed (list[str]): The URLs reported by Indexed.
        error (Exception | None): If set, NextUrl raises it.
    """

    def __init__(self, urls=()):
        """Start with the URLs.

        Args:
            urls (Iterable[str]): What NextUrl gives.
        """
        self.urls = list(urls)
        self.next_calls = 0
        self.added = []
        self.indexed = []
        self.error = None

    def NextUrl(self, request, timeout=None):
        """Give the next URL.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.UrlRequest: The URL, "" if there is none.
        """
        self.next_calls += 1
        if self.error is not None:
            raise self.error
        if self.urls:
            return googol_pb2.UrlRequest(url=self.urls.pop(0))
        return googol_pb2.UrlRequest(url="")

    def AddUrls(self, request, timeout=None):
        """Record the links.

        Args:
            request (googol_pb2.UrlList): The links.
            timeout (float | None): Ignored.
        """
        self.added.append(list(request.urls))

    def Indexed(self, request, timeout=None):
        """Record the URL.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.
        """
        self.indexed.append(request.url)


class FakePublisher:
    """A Publisher that succeeds or fails on demand.

    Attributes:
        works (bool): What deliver answers.
        delivered (list[str]): The URLs delivered successfully, in order.
        tries (int): How many deliver calls were made.
    """

    def __init__(self):
        """Start working."""
        self.works = True
        self.delivered = []
        self.tries = 0

    def deliver(self, page):
        """Deliver, or fail.

        Args:
            page (dict): The page.

        Returns:
            bool: Whether it worked.
        """
        self.tries += 1
        if self.works:
            self.delivered.append(page["url"])
        return self.works


class WorkerTest(unittest.TestCase):
    """A Worker crawls one URL per round and keeps pages until every Barrel has them."""

    def setUp(self):
        """A local Web server, a fake Gateway and a Worker with a buffer of 2 pages."""
        routes = {
            "/a": (200, "text/html", HTML_A),
            "/b": (200, "text/html", HTML_B),
            "/text": (200, "text/plain", b"plain"),
        }
        self.routes = routes
        self.server, self.base, self.hits = helpers.start_web_server(routes)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.gateway = FakeGatewayStub()
        self.publisher = FakePublisher()
        self.robots = Robots(2, "test-agent")
        self.worker = Worker("test", self.gateways, self.publisher, self.robots, 2, 2, 1, 0.05)
        self.worker.gateway_stubs = helpers.FakeStubs({"g1:1": self.gateway, "g2:2": self.second})
        patcher = mock.patch("services.downloader.worker.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    @property
    def second(self):
        """The fake of the second Gateway (made on first use).

        Returns:
            FakeGatewayStub: It.
        """
        if not hasattr(self, "_second"):
            self._second = FakeGatewayStub()
        return self._second

    def gateways(self):
        """Return the Gateways this Downloader uses.

        Returns:
            list[str]: Their host:port.
        """
        return ["g1:1"]

    def no_gateways(self):
        """Return no Gateway at all.

        Returns:
            list[str]: Nothing.
        """
        return []

    def both_gateways(self):
        """Return two Gateways.

        Returns:
            list[str]: Their host:port.
        """
        return ["g1:1", "g2:2"]

    def test_crawls_a_page_sends_its_links_and_delivers_it(self):
        """A URL is downloaded and parsed, its links go back to the Gateway, and the page is delivered."""
        self.gateway.urls = [self.base + "/a"]
        self.assertTrue(self.worker.step())
        self.assertEqual(self.gateway.added, [[self.base + "/b"]])
        self.assertEqual(len(self.worker.buffer), 1)
        self.worker.step()
        self.assertEqual(self.publisher.delivered, [self.base + "/a"])
        self.assertEqual(len(self.worker.buffer), 0)
        self.assertEqual(self.gateway.indexed, [self.base + "/a"])

    def test_url_forbidden_by_robots_txt_is_not_downloaded(self):
        """A URL that the site's robots.txt disallows is skipped without being requested, and not buffered."""
        self.routes["/robots.txt"] =(200, "text/plain", b"User-agent: *\nDisallow: /a\n")
        self.gateway.urls = [self.base + "/a"]
        self.worker.step()
        self.assertNotIn("/a", self.hits)
        self.assertEqual(len(self.worker.buffer), 0)

    def test_dead_link_and_non_html_are_skipped(self):
        """A 404 or a page that is not HTML gives no page, and the worker goes on."""
        self.gateway.urls = [self.base + "/missing", self.base + "/text"]
        self.assertTrue(self.worker.step())
        self.assertTrue(self.worker.step())
        self.assertEqual(len(self.worker.buffer), 0)
        self.assertEqual(self.gateway.added, [])

    def test_unsafe_url_from_the_gateway_is_not_requested(self):
        """The worker does not trust the Gateway: a URL that fails is_safe_url is not downloaded."""
        self.gateway.urls = ["file:///etc/passwd"]
        self.assertTrue(self.worker.step())
        self.assertEqual(len(self.worker.buffer), 0)

    def test_barrels_down_keep_the_pages_and_stop_taking_urls(self):
        """While a Barrel fails, pages wait in the buffer; when it is full no more URLs are taken; nothing is lost."""
        self.publisher.works = False
        self.gateway.urls = [self.base + "/a", self.base + "/b", self.base + "/a?third"]
        self.worker.step()  # crawls the first page
        self.worker.step()  # delivery fails and starts the pause; crawls the second page
        self.assertEqual(len(self.worker.buffer), 2)
        self.assertFalse(self.worker.backoff.over())
        taken = self.gateway.next_calls
        self.worker.backoff.retry_at = time.monotonic() + 0.05
        self.worker.step()  # buffer full: it waits for the pause to end, taking nothing
        self.assertEqual(self.gateway.next_calls, taken)
        self.assertEqual(len(self.gateway.urls), 1)
        self.assertEqual(len(self.worker.buffer), 2)

    def test_pages_are_delivered_in_order_when_the_barrel_returns(self):
        """When the Barrel is back, the buffer is delivered oldest first, then crawling goes on."""
        self.publisher.works = False
        self.gateway.urls = [self.base + "/a", self.base + "/b"]
        self.worker.step()
        self.worker.step()
        self.publisher.works = True
        self.worker.backoff.retry_at = 0.0  # the pause is over
        self.worker.step()
        self.assertEqual(self.publisher.delivered, [self.base + "/a", self.base + "/b"])
        self.assertEqual(self.gateway.indexed, [self.base + "/a", self.base + "/b"])
        self.assertEqual(len(self.worker.buffer), 0)

    def test_delivery_pauses_after_a_failure(self):
        """After a failed delivery the worker does not try again until the pause is over."""
        self.publisher.works = False
        self.gateway.urls = [self.base + "/a"]
        self.worker.step()
        self.worker.step()
        tries = self.publisher.tries
        self.worker.step()
        self.assertEqual(self.publisher.tries, tries)

    def test_gateway_failure_does_not_kill_the_worker(self):
        """A Gateway that fails makes the worker wait a moment and go on."""
        self.gateway.error = helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)
        self.assertTrue(self.worker.step())
        self.sleep.assert_called()

    def test_no_gateways_in_the_config(self):
        """With zero Gateways the worker waits instead of spinning or dying."""
        self.worker.gateways = self.no_gateways
        self.assertTrue(self.worker.step())
        self.sleep.assert_called()

    def test_takes_urls_from_the_gateways_in_turn(self):
        """With several Gateways each round asks the next one."""
        self.worker.gateways = self.both_gateways
        self.worker.step()
        self.worker.step()
        self.assertEqual((self.gateway.next_calls, self.second.next_calls), (1, 1))

    def test_stop_tries_a_last_delivery(self):
        """After stop() the next round delivers what it can and ends the thread."""
        self.worker.buffer.append(("g1:1", helpers.PAGE))
        self.worker.stop()
        self.assertFalse(self.worker.step())
        self.assertEqual(self.publisher.delivered, [helpers.PAGE["url"]])
        self.assertEqual(len(self.worker.buffer), 0)


if __name__ == "__main__":
    unittest.main()
