"""Tests of Worker: crawling URLs from the Gateways, checking robots.txt, and handing pages to the Outbox."""

import unittest
from collections.abc import Callable, Iterable
from unittest import mock

import grpc
import helpers
from google.protobuf import empty_pb2

from services.downloader.components.outbox import Outbox
from services.downloader.components.robots_check import RobotsCheck
from services.downloader.types.parsed_page import ParsedPage
from services.downloader.worker import Worker
from stubs.proto import googol_pb2, googol_pb2_grpc

HTML_A = b'<html><head><title>A</title></head><body>coimbra <a href="/b">b</a></body></html>'
HTML_B = b"<html><head><title>B</title></head><body>porto</body></html>"


class FakeGatewayStub(googol_pb2_grpc.GatewayStub):
    """A GatewayStub with a list of URLs to hand out.

    Attributes:
        urls (list[str]): What NextUrl gives, in order; "" when it is empty.
        next_calls (int): How many NextUrl calls were made.
        added (list[list[str]]): The links of each AddUrls.
        indexed (list[str]): The URLs reported by Indexed.
        robots_status (int): The status of the robots.txt GetRobots gives (404: the site has none).
        robots_text (str): Its body.
        get_robots_timeouts (list[float]): The timeout of each GetRobots call.
        error (Exception | None): If set, NextUrl raises it.
        get_robots_error (Exception | None): If set, GetRobots raises it.
    """

    def __init__(self, urls: Iterable[str] = ()) -> None:
        """Start with the URLs.

        Args:
            urls (Iterable[str]): What NextUrl gives.
        """
        self.urls = list(urls)
        self.next_calls = 0
        self.added: list[list[str]] = []
        self.indexed: list[str] = []
        self.robots_status = 404
        self.robots_text = ""
        self.get_robots_timeouts: list[float | None] = []
        self.error: Exception | None = None
        self.get_robots_error: Exception | None = None

    def NextUrl(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.UrlRequest:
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

    def GetRobots(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.RobotsResponse:
        """Give the robots.txt the test set up.

        Args:
            request (googol_pb2.UrlRequest): A URL of the site.
            timeout (float | None): Recorded.

        Returns:
            googol_pb2.RobotsResponse: Known, with ``robots_status`` and ``robots_text``.
        """
        self.get_robots_timeouts.append(timeout)
        if self.get_robots_error is not None:
            raise self.get_robots_error
        return googol_pb2.RobotsResponse(known=True, status=self.robots_status, text=self.robots_text)

    def AddUrls(self, request: googol_pb2.UrlList, timeout: float | None = None) -> None:
        """Record the links.

        Args:
            request (googol_pb2.UrlList): The links.
            timeout (float | None): Ignored.
        """
        self.added.append(list(request.urls))

    def Indexed(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> None:
        """Record the URL.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.
        """
        self.indexed.append(request.url)


class FakeOutbox(Outbox):
    """A Outbox that keeps what is submitted and can say its buffer is full.

    Attributes:
        full (bool): What is_full answers.
        submitted (list[tuple[dict, Callable[[], None]]]): The pages and their callbacks, in order.
        waits (list[float]): The timeout of each wait_for_room call.
    """

    def __init__(self) -> None:
        """Start with room."""
        self.full = False
        self.submitted: list[tuple[ParsedPage, Callable[[], None]]] = []
        self.waits: list[float] = []

    def submit(self, page: ParsedPage, on_delivered: Callable[[], None]) -> None:
        """Keep the page and its callback.

        Args:
            page (ParsedPage): The page.
            on_delivered (Callable[[], None]): Its callback.
        """
        self.submitted.append((page, on_delivered))

    def is_full(self) -> bool:
        """Say whether the buffer is full.

        Returns:
            bool: ``full``.
        """
        return self.full

    def wait_for_room(self, timeout: float) -> None:
        """Record the wait instead of sleeping.

        Args:
            timeout (float): The wait.
        """
        self.waits.append(timeout)


class WorkerTest(unittest.TestCase):
    """A Worker crawls one URL per round and hands the pages to the Outbox."""

    def setUp(self) -> None:
        """A local Web server, a fake Gateway and a Worker with a fake Outbox."""
        routes = {
            "/a": (200, "text/html", HTML_A),
            "/b": (200, "text/html", HTML_B),
            "/text": (200, "text/plain", b"plain"),
        }
        self.server, self.base, self.hits = helpers.start_web_server(routes)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.gateway = FakeGatewayStub()
        self.outbox = FakeOutbox()
        self.worker = Worker("test", self.gateways, self.outbox, 2, 1, 0.05)
        self.worker.gateway_stubs = helpers.FakeStubs({"g1:1": self.gateway, "g2:2": self.second})
        patcher = mock.patch("services.downloader.worker.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_workers_can_share_one_robots_check(self) -> None:
        """A RobotsCheck given to two workers is the one they both use; without one each makes its own."""
        shared = RobotsCheck(2, 1)
        first = Worker("one", self.gateways, self.outbox, 2, 1, 0.05, robots=shared)
        second = Worker("two", self.gateways, self.outbox, 2, 1, 0.05, robots=shared)
        self.assertIs(first.robots, shared)
        self.assertIs(second.robots, shared)
        self.assertIsNot(self.worker.robots, shared)

    @property
    def second(self) -> FakeGatewayStub:
        """The fake of the second Gateway (made on first use).

        Returns:
            FakeGatewayStub: It.
        """
        if not hasattr(self, "_second"):
            self._second = FakeGatewayStub()
        return self._second

    def gateways(self) -> list[str]:
        """Return the Gateways this Downloader uses.

        Returns:
            list[str]: Their host:port.
        """
        return ["g1:1"]

    def no_gateways(self) -> list[str]:
        """Return no Gateway at all.

        Returns:
            list[str]: Nothing.
        """
        return []

    def both_gateways(self) -> list[str]:
        """Return two Gateways.

        Returns:
            list[str]: Their host:port.
        """
        return ["g1:1", "g2:2"]

    def test_crawls_a_page_sends_its_links_and_submits_it(self) -> None:
        """A URL is downloaded and parsed, its links go back to the Gateway, and the page goes to the Outbox."""
        self.gateway.urls = [self.base + "/a"]
        self.assertTrue(self.worker.step())
        self.assertEqual(self.gateway.added, [[self.base + "/b"]])
        self.assertEqual([page["url"] for page, _ in self.outbox.submitted], [self.base + "/a"])

    def test_indexed_is_reported_to_the_gateway_the_url_came_from(self) -> None:
        """The callback given with the page tells that Gateway, and only when the Outbox calls it."""
        self.worker.gateways = self.both_gateways
        self.second.urls = [self.base + "/a"]
        self.worker.step()  # asks g1, which has nothing
        self.worker.step()  # asks g2
        self.assertEqual(self.gateway.indexed, [])
        self.assertEqual(self.second.indexed, [])
        _, on_delivered = self.outbox.submitted[0]
        on_delivered()
        self.assertEqual(self.second.indexed, [self.base + "/a"])
        self.assertEqual(self.gateway.indexed, [])

    def test_url_forbidden_by_robots_txt_is_not_downloaded(self) -> None:
        """A URL the site's robots.txt (from the Gateway) disallows is skipped without being requested."""
        self.gateway.urls = [self.base + "/a"]
        self.gateway.robots_status = 200
        self.gateway.robots_text = "User-agent: *\nDisallow: /a\n"
        self.worker.step()
        self.assertNotIn("/a", self.hits)
        self.assertEqual(self.outbox.submitted, [])
        self.assertEqual(self.gateway.added, [])

    def test_robots_are_asked_once_per_site_not_once_per_url(self) -> None:
        """The worker keeps the site's rules: the second URL of the site does not ask the Gateway again."""
        self.gateway.urls = [self.base + "/a", self.base + "/b"]
        self.worker.step()
        self.worker.step()
        self.assertEqual(self.gateway.get_robots_timeouts, [1])
        self.assertEqual(len(self.outbox.submitted), 2)

    def test_gateway_failing_on_get_robots_skips_the_url_and_the_worker_goes_on(self) -> None:
        """If GetRobots fails the URL is skipped (nothing is requested) and the worker lives."""
        self.gateway.urls = [self.base + "/a"]
        self.gateway.get_robots_error = helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)
        self.assertTrue(self.worker.step())
        self.assertNotIn("/a", self.hits)
        self.assertEqual(self.outbox.submitted, [])

    def test_dead_link_and_non_html_are_skipped(self) -> None:
        """A 404 or a page that is not HTML gives no page, and the worker goes on."""
        self.gateway.urls = [self.base + "/missing", self.base + "/text"]
        self.assertTrue(self.worker.step())
        self.assertTrue(self.worker.step())
        self.assertEqual(self.outbox.submitted, [])
        self.assertEqual(self.gateway.added, [])

    def test_unsafe_url_from_the_gateway_is_not_requested(self) -> None:
        """The worker does not trust the Gateway: a URL that fails is_safe_url is not downloaded."""
        self.gateway.urls = ["file:///etc/passwd"]
        self.assertTrue(self.worker.step())
        self.assertEqual(self.outbox.submitted, [])

    def test_full_buffer_stops_taking_urls_and_waits_for_room(self) -> None:
        """While the Outbox's buffer is full no URL is taken; the worker sleeps until a page leaves it."""
        self.outbox.full = True
        self.gateway.urls = [self.base + "/a"]
        self.assertTrue(self.worker.step())
        self.assertEqual(self.gateway.next_calls, 0)
        self.assertEqual(self.outbox.waits, [self.worker.gateway_retry])
        self.assertEqual(len(self.gateway.urls), 1)
        self.outbox.full = False
        self.worker.step()
        self.assertEqual(len(self.outbox.submitted), 1)

    def test_gateway_failure_does_not_kill_the_worker(self) -> None:
        """A Gateway that fails makes the worker wait a moment and go on."""
        self.gateway.error = helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)
        self.assertTrue(self.worker.step())
        self.sleep.assert_called()

    def test_no_gateways_in_the_config(self) -> None:
        """With zero Gateways the worker waits instead of spinning or dying."""
        self.worker.gateways = self.no_gateways
        self.assertTrue(self.worker.step())
        self.sleep.assert_called()

    def test_takes_urls_from_the_gateways_in_turn(self) -> None:
        """With several Gateways each round asks the next one."""
        self.worker.gateways = self.both_gateways
        self.worker.step()
        self.worker.step()
        self.assertEqual((self.gateway.next_calls, self.second.next_calls), (1, 1))

    def test_stop_ends_the_thread(self) -> None:
        """After stop() the next round does nothing and ends the thread."""
        self.gateway.urls = [self.base + "/a"]
        self.worker.stop()
        self.assertFalse(self.worker.step())
        self.assertEqual(self.gateway.next_calls, 0)


if __name__ == "__main__":
    unittest.main()
