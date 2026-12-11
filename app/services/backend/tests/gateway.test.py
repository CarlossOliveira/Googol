"""Tests of Gateway: URL queue, search with failover between Barrels, pagination and real-time statistics."""

import threading
import time
import unittest
from collections.abc import Callable
from functools import partial
from typing import TypedDict, Unpack
from unittest import mock

import grpc
import helpers
from google.protobuf import empty_pb2

from services.gateway.components.barrel_info import BarrelInfo
from services.gateway.components.robots import Robots
from services.gateway.gateway import RECOVERING, Gateway
from stubs.proto import googol_pb2

CONTEXT = helpers.FakeContext()
UNAVAILABLE = grpc.StatusCode.UNAVAILABLE


class GatewayArgs(TypedDict, total=False):
    """The Gateway arguments the tests change."""

    heartbeat_interval: float
    next_url_wait: float
    page_size: int
    max_query_length: int
    disconnect_check: float
    max_seen: int
    known_batch: int
    max_search_pages: int
    max_search_page: int
    consistency_interval: float
    max_queue: int


def make_gateway(barrels: dict[str, helpers.FakeBarrel], **kwargs: Unpack[GatewayArgs]) -> Gateway:
    """Build a Gateway whose Barrels are fakes.

    Args:
        barrels (dict[str, helpers.FakeBarrel]): host:port and fake of each Barrel the Gateway may search. The dict
            can be changed afterwards, like the config.
        **kwargs (Unpack[GatewayArgs]): Gateway arguments (heartbeat_interval, next_url_wait...).

    Returns:
        Gateway: The Gateway, with the fakes in place of the real stubs.
    """

    def assigned() -> list[str]:
        """Return the Barrels now.

        Returns:
            list[str]: Their host:port.
        """
        return list(barrels)

    kwargs.setdefault("next_url_wait", 0.05)

    class FakeStubGateway(Gateway):
        """A Gateway whose barrel stubs are the fakes."""

        def _new_stub(self, address: str) -> helpers.FakeBarrel:
            """Return the fake of that Barrel.

            Args:
                address (str): The Barrel's host:port.

            Returns:
                helpers.FakeBarrel: The fake (an empty one for a Barrel that is not in the dict).
            """
            return barrels.get(address) or helpers.FakeBarrel()

    return FakeStubGateway(assigned, **kwargs)


def index_url(gateway: Gateway, url: str) -> bool:
    """Ask the Gateway to index a URL, as a client does.

    Args:
        gateway (Gateway): The Gateway.
        url (str): The URL.

    Returns:
        bool: is_new.
    """
    return gateway.IndexUrl(googol_pb2.UrlRequest(url=url), CONTEXT).is_new


def next_url(gateway: Gateway) -> str:
    """Take the next URL, as a worker does.

    Args:
        gateway (Gateway): The Gateway.

    Returns:
        str: The URL, "" if none came.
    """
    return gateway.NextUrl(empty_pb2.Empty(), CONTEXT).url


def search(gateway: Gateway, query: str, page: int = 0) -> list[str]:
    """Search through the Gateway.

    Args:
        gateway (Gateway): The Gateway.
        query (str): The query.
        page (int): The page number, from 0.

    Returns:
        list[str]: The URLs of the results.
    """
    response = gateway.Search(googol_pb2.SearchRequest(query=query, page=page), CONTEXT)
    return [r.url for r in response.results]


class QueueTest(unittest.TestCase):
    """The Gateway queues the URLs of clients and of crawled pages for the Downloaders."""

    def setUp(self) -> None:
        """A Gateway with one Barrel."""
        self.gateway = make_gateway({"b:1": helpers.FakeBarrel()})

    def test_new_url_is_queued(self) -> None:
        """A URL a client suggests is new and waits in the queue."""
        self.assertTrue(index_url(self.gateway, "http://site.test/a"))
        self.assertEqual(self.gateway.Health(empty_pb2.Empty(), CONTEXT)["queued"], 1)

    def test_repeated_url_is_an_error(self) -> None:
        """The same URL is crawled once; asking again, with or without #fragment, fails with ALREADY_EXISTS."""
        self.assertTrue(index_url(self.gateway, "http://site.test/a"))
        for url in ("http://site.test/a", "http://site.test/a#section"):
            with self.assertRaises(helpers.Aborted) as error:
                index_url(self.gateway, url)
            self.assertEqual(error.exception.code, grpc.StatusCode.ALREADY_EXISTS, url)
        self.assertEqual(self.gateway.Health(empty_pb2.Empty(), CONTEXT)["queued"], 1)

    def test_unsafe_urls_never_enter(self) -> None:
        """Other schemes, spaces and CRLF are refused at the border with INVALID_ARGUMENT."""
        for url in ("javascript:alert(1)", "file:///etc/passwd", "http://exa mple.test/", "http://x.test/\r\nA: b", ""):
            with self.assertRaises(helpers.Aborted) as error:
                index_url(self.gateway, url)
            self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT, repr(url))
        self.assertEqual(self.gateway.Health(empty_pb2.Empty(), CONTEXT)["queued"], 0)

    def test_first_come_first_served(self) -> None:
        """Workers get URLs in the order they were accepted; an empty queue answers ""."""
        for name in "abc":
            index_url(self.gateway, "http://site.test/" + name)
        self.assertEqual([next_url(self.gateway) for _ in range(3)], ["http://site.test/%s" % n for n in "abc"])
        self.assertEqual(next_url(self.gateway), "")

    def test_full_queue_refuses_client_urls(self) -> None:
        """With max_queue URLs waiting, IndexUrl answers RESOURCE_EXHAUSTED, and the URL fits once a worker took one."""
        gateway = make_gateway({"b:1": helpers.FakeBarrel()}, max_queue=2)
        index_url(gateway, "http://site.test/a")
        index_url(gateway, "http://site.test/b")
        with self.assertRaises(helpers.Aborted) as error:
            index_url(gateway, "http://site.test/c")
        self.assertEqual(error.exception.code, grpc.StatusCode.RESOURCE_EXHAUSTED)
        self.assertEqual(next_url(gateway), "http://site.test/a")
        self.assertTrue(index_url(gateway, "http://site.test/c"))

    def test_full_queue_drops_found_links_and_forgets_them(self) -> None:
        """Links that do not fit are dropped, not kept as seen: they are accepted when they come again."""
        gateway = make_gateway({"b:1": helpers.FakeBarrel()}, max_queue=2)
        links = ["http://site.test/a", "http://site.test/b", "http://site.test/c", "http://site.test/d"]
        gateway.AddUrls(googol_pb2.UrlList(urls=links), CONTEXT)
        self.assertEqual(gateway.Health(empty_pb2.Empty(), CONTEXT)["queued"], 2)
        self.assertEqual([next_url(gateway), next_url(gateway)], links[:2])
        gateway.AddUrls(googol_pb2.UrlList(urls=links), CONTEXT)
        self.assertEqual([next_url(gateway), next_url(gateway)], links[2:])

    def test_found_links_are_queued_and_deduplicated(self) -> None:
        """Links of a crawled page join the queue (iterative indexing); known and invalid ones are dropped."""
        index_url(self.gateway, "http://site.test/a")
        self.assertEqual(next_url(self.gateway), "http://site.test/a")
        links = [
            "http://site.test/a",
            "http://site.test/b",
            "http://site.test/b",
            "ftp://site.test/c",
            "http://site.test/d",
        ]
        self.gateway.AddUrls(googol_pb2.UrlList(urls=links), CONTEXT)
        self.assertEqual(next_url(self.gateway), "http://site.test/b")
        self.assertEqual(next_url(self.gateway), "http://site.test/d")
        self.assertEqual(next_url(self.gateway), "")

    def test_url_a_barrel_has_indexed_is_not_queued(self) -> None:
        """A link a barrel already has committed is dropped, as is a client's URL (ALREADY_EXISTS)."""
        barrel = helpers.FakeBarrel(indexed=["http://site.test/old"])
        gateway = make_gateway({"b:1": barrel})
        links = ["http://site.test/old", "http://site.test/new"]
        gateway.AddUrls(googol_pb2.UrlList(urls=links), CONTEXT)
        self.assertEqual(next_url(gateway), "http://site.test/new")
        self.assertEqual(next_url(gateway), "")
        barrel.indexed.add("http://site.test/older")
        with self.assertRaises(helpers.Aborted) as error:
            index_url(gateway, "http://site.test/older")
        self.assertEqual(error.exception.code, grpc.StatusCode.ALREADY_EXISTS)

    def test_a_url_forgotten_by_seen_is_asked_of_the_barrel(self) -> None:
        """With max_seen=1 the first URL is forgotten; when it comes again the barrel says it is indexed."""
        barrel = helpers.FakeBarrel(indexed=["http://site.test/a"])
        gateway = make_gateway({"b:1": barrel}, max_seen=1)
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/b"]), CONTEXT)
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/c"]), CONTEXT)
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/b"]), CONTEXT)  # forgotten, not indexed: again
        self.assertEqual([next_url(gateway) for _ in range(3)], ["http://site.test/%s" % n for n in "bcb"])
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a"]), CONTEXT)  # forgotten, but indexed
        self.assertEqual(next_url(gateway), "")

    def test_a_url_in_seen_is_not_asked_of_the_barrel(self) -> None:
        """Only the URLs Seen does not know are sent to the barrel, and a list with none sends no call."""
        barrel = helpers.FakeBarrel()
        gateway = make_gateway({"b:1": barrel})
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a", "http://site.test/b"]), CONTEXT)
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a", "http://site.test/c"]), CONTEXT)
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a"]), CONTEXT)
        self.assertEqual(barrel.known_asked, [["http://site.test/a", "http://site.test/b"], ["http://site.test/c"]])

    def test_the_barrel_is_asked_in_batches(self) -> None:
        """With known_batch=2, five new links make three Known calls (2, 2 and 1 URLs)."""
        barrel = helpers.FakeBarrel()
        gateway = make_gateway({"b:1": barrel}, known_batch=2)
        links = ["http://site.test/%d" % i for i in range(5)]
        gateway.AddUrls(googol_pb2.UrlList(urls=links), CONTEXT)
        self.assertEqual([len(asked) for asked in barrel.known_asked], [2, 2, 1])

    def test_without_a_barrel_everything_is_queued(self) -> None:
        """With no usable barrel, or one that fails, the links are queued anyway (a repeat is harmless)."""
        none = make_gateway({})
        none.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a"]), CONTEXT)
        self.assertEqual(next_url(none), "http://site.test/a")
        broken = helpers.FakeBarrel(error=helpers.FakeRpcError(UNAVAILABLE))
        gateway = make_gateway({"b:1": broken})
        gateway.AddUrls(googol_pb2.UrlList(urls=["http://site.test/a"]), CONTEXT)
        self.assertEqual(next_url(gateway), "http://site.test/a")

    def test_each_url_goes_to_one_worker_only(self) -> None:
        """Parallel workers never get the same URL (each URL is indexed by a single Downloader)."""
        wanted = ["http://site.test/%d" % i for i in range(30)]
        for url in wanted:
            index_url(self.gateway, url)
        taken = []
        lock = threading.Lock()

        def worker() -> None:
            """Take URLs until the queue stays empty."""
            while True:
                url = next_url(self.gateway)
                if url == "":
                    return
                with lock:
                    taken.append(url)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(taken), sorted(wanted))

    def test_urls_are_accepted_with_zero_barrels(self) -> None:
        """A suggested URL is not lost because no Barrel is up: it waits in the queue."""
        gateway = make_gateway({})
        self.assertTrue(index_url(gateway, "http://site.test/a"))
        health = gateway.Health(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(health["queued"], 1)
        self.assertFalse(health["healthy"])
        self.assertEqual(next_url(gateway), "http://site.test/a")


class FakeRobots(Robots):
    """A Robots store that keeps what is published and gives it back.

    Attributes:
        answers (dict[str, tuple[int, str]]): For each URL asked about, the (status, body) to answer; others are unknown.
        stored (list[tuple[str, int, str]]): (site, status, text) of each store call.
    """

    def __init__(self, answers: dict[str, tuple[int, str]] | None = None) -> None:
        """Start with the answers with.

        Args:
            answers (dict[str, tuple[int, str]] | None): The (status, body) per URL.
        """
        self.answers = answers or {}
        self.stored: list[tuple[str, int, str]] = []

    def get(self, url: str) -> tuple[int, str] | None:
        """Answer for a URL.

        Args:
            url (str): The URL.

        Returns:
            tuple[int, str] | None: Its (status, body), None if unknown.
        """
        return self.answers.get(url)

    def store(self, site: str, status: int, text: str) -> bool:
        """Record a publication.

        Args:
            site (str): The site.
            status (int): The status.
            text (str): The body.

        Returns:
            bool: Always True.
        """
        self.stored.append((site, status, text))
        return True


class RobotsRpcTest(unittest.TestCase):
    """GetRobots gives the workers the published robots.txt; PublishRobots takes it, checked."""

    def setUp(self) -> None:
        """A Gateway whose Robots store is a fake."""
        self.gateway = make_gateway({"b:1": helpers.FakeBarrel()})
        self.robots = FakeRobots({"http://site.test/private": (200, "User-agent: *\nDisallow: /private\n")})
        self.gateway.robots = self.robots

    def get_robots(self, url: str) -> googol_pb2.RobotsResponse:
        """Ask GetRobots, as a worker does.

        Args:
            url (str): The URL.

        Returns:
            googol_pb2.RobotsResponse: The answer.
        """
        return self.gateway.GetRobots(googol_pb2.UrlRequest(url=url), CONTEXT)

    def publish(self, site: str, status: int = 200, text: str = "User-agent: *\n") -> None:
        """Publish a robots.txt, as a worker does.

        Args:
            site (str): The site.
            status (int): The HTTP status of its robots.txt.
            text (str): Its body.
        """
        request = googol_pb2.RobotsRequest(site=site, status=status, text=text)
        self.gateway.PublishRobots(request, CONTEXT)

    def test_gives_the_published_file(self) -> None:
        """A site with a file gets known=True with its status and body; the Gateway reads none of it."""
        answer = self.get_robots("http://site.test/private")
        self.assertTrue(answer.known)
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.text, "User-agent: *\nDisallow: /private\n")

    def test_site_without_a_file_is_unknown_so_the_worker_publishes(self) -> None:
        """Nothing published yet: known=False, and the Gateway downloaded nothing."""
        self.assertFalse(self.get_robots("http://new.test/page").known)

    def test_unsafe_url_is_refused(self) -> None:
        """GetRobots refuses a URL that fails is_safe_url with INVALID_ARGUMENT."""
        for url in ("file:///etc/passwd", "http://exa mple.test/", "http://user:pw@site.test/", ""):
            with self.assertRaises(helpers.Aborted) as error:
                self.get_robots(url)
            self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT, repr(url))

    def test_publish_keeps_the_file(self) -> None:
        """A valid publication reaches the store."""
        self.publish("http://new.test", 200, "User-agent: *\nDisallow: /x\n")
        self.assertEqual(self.robots.stored, [("http://new.test", 200, "User-agent: *\nDisallow: /x\n")])

    def test_publish_is_checked_at_the_border(self) -> None:
        """A site with a path or credentials, an odd status or a huge body is refused and nothing is stored."""
        bad = [
            ("http://new.test/path", 200, "User-agent: *\n"),
            ("http://user:pw@new.test", 200, "User-agent: *\n"),
            ("file:///etc", 200, "User-agent: *\n"),
            ("http://new.test", 99, "User-agent: *\n"),
            ("http://new.test", 600, "User-agent: *\n"),
            ("http://new.test", 200, "x" * (500 * 1024 + 1)),
        ]
        for site, status, text in bad:
            with self.assertRaises(helpers.Aborted) as error:
                self.publish(site, status, text)
            self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT, site)
        self.assertEqual(self.robots.stored, [])


class AddUrlsTest(unittest.TestCase):
    """AddUrls queues the links of a page together, with the same rules as the other ways in."""

    def setUp(self) -> None:
        """A Gateway and a way to send links."""
        self.gateway = make_gateway({"b:1": helpers.FakeBarrel()}, max_queue=3)

    def add_urls(self, gateway: Gateway, urls: list[str]) -> None:
        """Send links, as a worker does.

        Args:
            gateway (Gateway): The Gateway.
            urls (list[str]): The links.
        """
        gateway.AddUrls(googol_pb2.UrlList(urls=urls), CONTEXT)

    def test_new_links_are_queued_once_in_order_without_fragments(self) -> None:
        """Links are queued in order; repeats, known URLs and unsafe ones are dropped; #fragments are removed."""
        index_url(self.gateway, "http://site.test/known")
        self.add_urls(
            self.gateway,
            [
                "http://site.test/a#x",
                "http://site.test/a",
                "http://site.test/known",
                "file:///etc",
                "http://site.test/b",
            ],
        )
        self.assertEqual(
            [next_url(self.gateway) for _ in range(3)],
            ["http://site.test/known", "http://site.test/a", "http://site.test/b"],
        )
        self.assertEqual(next_url(self.gateway), "")

    def test_full_queue_drops_the_rest_and_lets_them_come_again(self) -> None:
        """With max_queue 3 only three fit; the others are forgotten, so they are accepted once there is room."""
        self.add_urls(self.gateway, ["http://site.test/%d" % number for number in range(5)])
        self.assertEqual(self.gateway.Health(empty_pb2.Empty(), CONTEXT)["queued"], 3)
        self.assertEqual(next_url(self.gateway), "http://site.test/0")
        self.add_urls(self.gateway, ["http://site.test/4", "http://site.test/0"])
        queued = [next_url(self.gateway) for _ in range(3)]
        self.assertEqual(queued, ["http://site.test/1", "http://site.test/2", "http://site.test/4"])


class SearchTest(unittest.TestCase):
    """Search returns the Barrel's results 10 at a time."""

    def setUp(self) -> None:
        """A Gateway with a Barrel that has 25 results."""
        self.barrel = helpers.FakeBarrel(helpers.results(25))
        self.gateway = make_gateway({"b:1": self.barrel})

    def test_results_come_ten_at_a_time(self) -> None:
        """Page 0 has 10 results, page 1 the next 10, page 2 the last 5, page 3 none."""
        everything = [r.url for r in self.barrel.results]
        self.assertEqual(search(self.gateway, "coimbra", 0), everything[0:10])
        self.assertEqual(search(self.gateway, "coimbra", 1), everything[10:20])
        self.assertEqual(search(self.gateway, "coimbra", 2), everything[20:25])
        self.assertEqual(search(self.gateway, "coimbra", 3), [])

    def test_only_the_page_asked_for_is_requested_from_the_barrel(self) -> None:
        """The Gateway asks the Barrel for page * 10 .. +10 only, not for every result."""
        search(self.gateway, "coimbra", 2)
        self.assertEqual(self.barrel.requests, [(20, 10)])

    def test_several_pages_come_in_one_call_to_the_barrel(self) -> None:
        """page_count=2 from page 1 answers results 10..30 (here 10..25) with a single request to the Barrel."""
        everything = [r.url for r in self.barrel.results]
        request = googol_pb2.SearchRequest(query="x", page=1, page_count=2)
        found = self.gateway.Search(request, CONTEXT).results
        self.assertEqual([r.url for r in found], everything[10:25])
        self.assertEqual(self.barrel.requests, [(10, 20)])

    def test_all_pages_from_one_on(self) -> None:
        """all=true answers every result from the page on, ignoring page_count."""
        everything = [r.url for r in self.barrel.results]
        request = googol_pb2.SearchRequest(query="x", page=1, page_count=1, all=True)
        found = self.gateway.Search(request, CONTEXT).results
        self.assertEqual([r.url for r in found], everything[10:])

    def test_a_request_for_more_pages_than_the_limit_is_cut(self) -> None:
        """With max_search_pages=2, asking for 5 pages (or all) gets 2 pages, and the Barrel is asked for 2 only."""
        gateway = make_gateway({"b:1": self.barrel}, max_search_pages=2)
        everything = [r.url for r in self.barrel.results]
        asked_for_five = googol_pb2.SearchRequest(query="x", page_count=5)
        self.assertEqual([r.url for r in gateway.Search(asked_for_five, CONTEXT).results], everything[0:20])
        asked_for_all = googol_pb2.SearchRequest(query="x", all=True)
        self.assertEqual([r.url for r in gateway.Search(asked_for_all, CONTEXT).results], everything[0:20])
        self.assertEqual(self.barrel.requests, [(0, 20), (0, 20)])

    def test_result_shows_url_title_and_snippet(self) -> None:
        """Each result has the full URL, the title and a short quote."""
        result = self.gateway.Search(googol_pb2.SearchRequest(query="x"), CONTEXT).results[0]
        self.assertEqual((result.url, result.title, result.snippet), ("http://site.test/0", "t0", "s0"))

    def test_query_is_split_like_the_pages(self) -> None:
        """The Barrel gets lower-case words, whatever the user typed."""
        search(self.gateway, "  Carlos   OLIVEIRA! ")
        self.assertEqual(self.barrel.searched, [["carlos", "oliveira"]])

    def test_empty_query_or_negative_page_asks_nobody(self) -> None:
        """No words, or a page before the first, gives nothing and does not bother the Barrels."""
        self.assertEqual(search(self.gateway, "  ,; "), [])
        self.assertEqual(search(self.gateway, "coimbra", -1), [])
        self.assertEqual(self.barrel.searched, [])

    def test_page_past_the_limit_asks_nobody(self) -> None:
        """A first page above MAX_SEARCH_PAGE gives nothing and the Barrels do not rank pages for it."""
        gateway = make_gateway({"a:1": self.barrel}, max_search_page=5)
        self.assertEqual(search(gateway, "coimbra", 6), [])
        self.assertEqual(self.barrel.searched, [])
        search(gateway, "coimbra", 5)
        self.assertEqual(len(self.barrel.searched), 1)

    def test_query_too_long_is_refused(self) -> None:
        """A query over MAX_QUERY_LENGTH is refused with INVALID_ARGUMENT."""
        with self.assertRaises(helpers.Aborted) as error:
            search(self.gateway, "a" * 201)
        self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT)

    def test_page_size_and_query_limit_are_settings(self) -> None:
        """A Gateway built with page_size=3 answers 3 results per page, and max_query_length=5 refuses a longer query."""
        gateway = make_gateway({"b:1": self.barrel}, page_size=3, max_query_length=5)
        everything = [r.url for r in self.barrel.results]
        self.assertEqual(search(gateway, "coimb", 0), everything[0:3])
        self.assertEqual(search(gateway, "coimb", 1), everything[3:6])
        with self.assertRaises(helpers.Aborted) as error:
            search(gateway, "coimbra")
        self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT)

    def test_inlinks_are_asked_to_a_barrel(self) -> None:
        """The pages linking to a URL come from a Barrel; an unsafe URL gets none."""
        request = googol_pb2.UrlRequest(url="http://site.test/t")
        self.assertEqual(list(self.gateway.Inlinks(request, CONTEXT).urls), ["http://linker.test/"])
        unsafe = googol_pb2.UrlRequest(url="javascript:alert(1)")
        self.assertEqual(list(self.gateway.Inlinks(unsafe, CONTEXT).urls), [])


class FailoverTest(unittest.TestCase):
    """A Barrel that fails mid search is skipped: the same request goes to another one."""

    def test_failing_barrel_is_skipped(self) -> None:
        """Whichever Barrel is tried first, the client always gets its results."""
        for status in (UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED):
            broken = helpers.FakeBarrel(error=helpers.FakeRpcError(status))
            gateway = make_gateway({"a:1": broken, "b:2": helpers.FakeBarrel(helpers.results(3))})
            for _ in range(20):
                self.assertEqual(len(search(gateway, "coimbra")), 3)
            self.assertLessEqual(len(broken.searched), 1)  # out until its next heartbeat

    def test_all_barrels_down(self) -> None:
        """With every Barrel failing the client gets UNAVAILABLE 'no active barrels'."""
        barrels = {
            "a:1": helpers.FakeBarrel(error=helpers.FakeRpcError(UNAVAILABLE)),
            "b:2": helpers.FakeBarrel(error=helpers.FakeRpcError(UNAVAILABLE)),
        }
        gateway = make_gateway(barrels)
        with self.assertRaises(helpers.Aborted) as error:
            search(gateway, "coimbra")
        self.assertEqual(error.exception.code, UNAVAILABLE)
        self.assertEqual(error.exception.details, "no active barrels")

    def test_zero_barrels(self) -> None:
        """With no Barrel at all the search fails with a clear error, and health says unhealthy."""
        gateway = make_gateway({})
        with self.assertRaises(helpers.Aborted) as error:
            search(gateway, "coimbra")
        self.assertEqual(error.exception.details, "no active barrels")
        health = gateway.Health(empty_pb2.Empty(), CONTEXT)
        self.assertEqual((health["healthy"], health["barrels"]), (False, 0))

    def test_error_answered_by_a_barrel_is_passed_on(self) -> None:
        """A Barrel that answers with an error (not 'down') is not retried: the client sees that error."""
        gateway = make_gateway({"a:1": helpers.FakeBarrel(error=helpers.FakeRpcError(grpc.StatusCode.INTERNAL))})
        with self.assertRaises(helpers.Aborted) as error:
            search(gateway, "coimbra")
        self.assertEqual(error.exception.code, grpc.StatusCode.INTERNAL)

    def test_barrel_comes_back_with_its_heartbeat(self) -> None:
        """A Barrel out after a failure is used again once it sends a heartbeat."""
        broken = helpers.FakeBarrel(error=helpers.FakeRpcError(UNAVAILABLE))
        gateway = make_gateway({"a:1": broken})
        with self.assertRaises(helpers.Aborted):
            search(gateway, "x")
        self.assertEqual(gateway.Health(empty_pb2.Empty(), CONTEXT)["barrels"], 0)
        broken.error = None
        broken.results = helpers.results(2)
        gateway.RegisterBarrel(googol_pb2.RegisterBarrelRequest(address="a:1"), CONTEXT)
        self.assertEqual(len(search(gateway, "x")), 2)

    def test_barrel_without_heartbeats_is_not_used(self) -> None:
        """After 3 missed heartbeat intervals a Barrel is not searched; its next heartbeat brings it back."""
        gateway = make_gateway({"a:1": helpers.FakeBarrel(helpers.results(1))}, heartbeat_interval=0.02)
        time.sleep(0.15)
        with self.assertRaises(helpers.Aborted):
            search(gateway, "x")
        gateway.RegisterBarrel(googol_pb2.RegisterBarrelRequest(address="a:1"), CONTEXT)
        self.assertEqual(len(search(gateway, "x")), 1)

    def test_barrel_not_assigned_is_not_used(self) -> None:
        """A heartbeat from an address not in BARRELS is refused: no stub, no thread, no Barrel counted."""
        gateway = make_gateway({"a:1": helpers.FakeBarrel(helpers.results(1))})
        with self.assertRaises(helpers.Aborted) as error:
            gateway.RegisterBarrel(googol_pb2.RegisterBarrelRequest(address="c:3"), CONTEXT)
        self.assertEqual(error.exception.code, grpc.StatusCode.INVALID_ARGUMENT)
        self.assertNotIn("c:3", gateway.barrels)
        self.assertEqual(gateway.Health(empty_pb2.Empty(), CONTEXT)["barrels"], 1)

    def test_barrel_added_while_running(self) -> None:
        """A Barrel added to the assignment (the config) is used by the next search, with nothing restarted."""
        barrels: dict[str, helpers.FakeBarrel] = {}
        gateway = make_gateway(barrels)
        with self.assertRaises(helpers.Aborted):
            search(gateway, "x")
        barrels["a:1"] = helpers.FakeBarrel(helpers.results(4))
        gateway.RegisterBarrel(googol_pb2.RegisterBarrelRequest(address="a:1"), CONTEXT)
        self.assertEqual(len(search(gateway, "x")), 4)


class BalancingTest(unittest.TestCase):
    """Searches are spread over the usable Barrels: the least busy first, ties by the lowest search processing time."""

    def test_new_barrels_each_get_a_search_first(self) -> None:
        """A Barrel that never answered has an average of 0, so the first searches visit every Barrel once."""
        a = helpers.FakeBarrel(helpers.results(1))
        b = helpers.FakeBarrel(helpers.results(1))
        c = helpers.FakeBarrel(helpers.results(1))
        gateway = make_gateway({"a:1": a, "b:2": b, "c:3": c})
        for _ in range(3):
            search(gateway, "coimbra")
        self.assertEqual([len(a.searched), len(b.searched), len(c.searched)], [1, 1, 1])

    def test_idle_tie_goes_to_the_barrel_that_processes_faster(self) -> None:
        """With nothing in progress the Barrel with the lowest processing time gets the search, once each has answered."""
        a = helpers.FakeBarrel(helpers.results(1))
        b = helpers.FakeBarrel(helpers.results(1))
        a.seconds_per_search = 0.5
        b.seconds_per_search = 0.05
        gateway = make_gateway({"a:1": a, "b:2": b})
        for _ in range(6):
            search(gateway, "coimbra")
        self.assertEqual(len(a.searched), 1)  # the first search of a Barrel that never answered
        self.assertEqual(len(b.searched), 5)

    def test_the_time_used_is_the_one_the_barrel_reports_not_the_round_trip(self) -> None:
        """The Gateway averages the processing time in the Barrel's answer, whatever the call itself took."""
        barrel = helpers.FakeBarrel(helpers.results(1))
        barrel.seconds_per_search = 0.7
        gateway = make_gateway({"a:1": barrel})
        search(gateway, "coimbra")
        self.assertAlmostEqual(gateway.barrels["a:1"].average_ds(), 7.0)

    def test_busy_barrel_is_avoided(self) -> None:
        """A Barrel with calls still in progress only gets a search when the others are busier."""
        a = helpers.FakeBarrel(helpers.results(1))
        b = helpers.FakeBarrel(helpers.results(1))
        gateway = make_gateway({"a:1": a, "b:2": b})
        gateway.barrels["a:1"].in_flight = 3
        for _ in range(6):
            search(gateway, "coimbra")
        self.assertEqual(len(a.searched), 0)
        self.assertEqual(len(b.searched), 6)

    def test_nothing_stays_in_progress_after_a_call(self) -> None:
        """The load goes back to zero after an answer, after a Barrel down and after a Barrel's error."""
        down = helpers.FakeBarrel(error=helpers.FakeRpcError(UNAVAILABLE))
        gateway = make_gateway({"a:1": down, "b:2": helpers.FakeBarrel(helpers.results(1))})
        search(gateway, "coimbra")
        broken = make_gateway({"a:1": helpers.FakeBarrel(error=helpers.FakeRpcError(grpc.StatusCode.INTERNAL))})
        with self.assertRaises(helpers.Aborted):
            search(broken, "coimbra")
        for built in (gateway, broken):
            for info in built.barrels.values():
                self.assertEqual(info.in_flight, 0)


def wait_until(condition: Callable[[], bool]) -> None:
    """Wait up to 2 s for a condition (the Barrels push their reports on their own threads).

    Args:
        condition (Callable[[], bool]): Checked every 10 ms.
    """
    deadline = time.monotonic() + 2
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)


def settled(gateway: Gateway) -> bool:
    """Tell whether the Gateway holds the last report of every fake Barrel.

    Args:
        gateway (Gateway): A Gateway made by make_gateway.

    Returns:
        bool: True when each Barrel's pushed size and number of searches equal the fake's.
    """
    for address, info in gateway.barrels.items():
        pushed = gateway.reports.get(address)
        fake = helpers.fake_barrel(info)
        if pushed is None or pushed[0] != len(fake.results) or pushed[1].searches != sum(fake.counts.values()):
            return False
    return True


class StatsTest(unittest.TestCase):
    """The statistics asked by the enunciado: top searches, active Barrels with size, answer times."""

    def setUp(self) -> None:
        """A Gateway with two Barrels of different sizes."""
        self.gateway = make_gateway(
            {"a:1": helpers.FakeBarrel(helpers.results(3)), "b:2": helpers.FakeBarrel(helpers.results(5))}
        )

    def stats(self) -> googol_pb2.StatsResponse:
        """Ask the statistics once.

        Returns:
            googol_pb2.StatsResponse: The statistics, once the pushed reports have arrived.
        """
        wait_until(partial(settled, self.gateway))
        return self.gateway.Stats(empty_pb2.Empty(), CONTEXT)

    def a_stream_broke(self) -> bool:
        """Tell whether the Gateway dropped the report of Barrel a:1 (its stream broke).

        Returns:
            bool: True once ``reports`` has no entry for it.
        """
        return "a:1" not in self.gateway.reports

    def test_top_ten_searches(self) -> None:
        """The 10 most common queries, most common first."""
        for i in range(12):
            for _ in range(12 - i):
                search(self.gateway, "word%d" % i)
        top = list(self.stats().top_searches)
        self.assertEqual(len(top), 10)
        self.assertEqual(top[:3], ["word0", "word1", "word2"])
        self.assertNotIn("word11", top)

    def test_queries_are_counted_after_normalising(self) -> None:
        """'Coimbra' and ' coimbra! ' are the same search."""
        search(self.gateway, "Coimbra")
        search(self.gateway, " coimbra! ")
        search(self.gateway, "porto")
        self.assertEqual(list(self.stats().top_searches), ["coimbra", "porto"])

    def test_active_barrels_with_their_size(self) -> None:
        """Each active Barrel is listed with the size of its index."""
        sizes = {b.address: b.size for b in self.stats().barrels}
        self.assertEqual(sizes, {"a:1": 3, "b:2": 5})
        self.assertEqual(self.stats().indexed_pages, 5)

    def test_searches_are_added_up_over_the_barrels(self) -> None:
        """The top searches are the counts of every Barrel summed, and each Barrel shows the time it measured itself."""
        a = helpers.fake_barrel(self.gateway.barrels["a:1"])
        b = helpers.fake_barrel(self.gateway.barrels["b:2"])
        a.counts = {"coimbra": 2, "porto": 1}
        b.counts = {"porto": 4}
        a.search_seconds = 0.2
        b.search_seconds = 0.5
        a.bump()
        b.bump()
        stats = self.stats()
        self.assertEqual(list(stats.top_searches), ["porto", "coimbra"])
        avg = {barrel.address: barrel.avg_ds for barrel in stats.barrels}
        self.assertEqual(avg, {"a:1": round(0.2 / 3 * 10, 1), "b:2": round(0.5 / 4 * 10, 1)})

    def test_the_gateway_keeps_no_search_counts(self) -> None:
        """The numbers come from the Barrels: a Gateway that did not serve the search shows it just the same."""
        search(self.gateway, "coimbra")
        other = make_gateway(
            {
                "a:1": helpers.fake_barrel(self.gateway.barrels["a:1"]),
                "b:2": helpers.fake_barrel(self.gateway.barrels["b:2"]),
            },
        )
        wait_until(partial(settled, other))
        stats = other.Stats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(list(stats.top_searches), ["coimbra"])

    def test_dead_barrel_is_listed_as_down(self) -> None:
        """A Barrel that does not answer is listed as down, and only the others have a size."""
        helpers.fake_barrel(self.gateway.barrels["a:1"]).error = helpers.FakeRpcError(UNAVAILABLE)
        wait_until(self.a_stream_broke)
        states = {b.address: b.state for b in self.stats().barrels}
        self.assertEqual(states, {"b:2": "synced", "a:1": "down"})

    def test_answer_times_are_recorded_per_barrel(self) -> None:
        """Every answered search is counted for the Barrel that answered, to average its time."""
        for _ in range(20):
            search(self.gateway, "x")
        calls = sum(info.calls for info in self.gateway.barrels.values())
        self.assertEqual(calls, 20)
        for barrel in self.stats().barrels:
            self.assertGreaterEqual(barrel.avg_ds, 0.0)

    def test_stats_are_pushed_when_they_change(self) -> None:
        """WatchStats sends the current stats at once, then one message when something changes (no polling)."""
        stream = self.gateway.WatchStats(empty_pb2.Empty(), CONTEXT)
        first = next(stream)
        self.assertEqual(list(first.top_searches), [])
        timer = threading.Timer(0.2, search, args=(self.gateway, "coimbra"))
        timer.start()
        started = time.monotonic()
        second = next(stream)
        timer.join()
        stream.close()
        self.assertEqual(list(second.top_searches), ["coimbra"])
        self.assertGreaterEqual(time.monotonic() - started, 0.15)

    def test_a_barrel_added_while_watching_appears_in_the_stream(self) -> None:
        """A Barrel that starts sending heartbeats while WatchStats runs is in the next message, with no new call."""
        barrels = {"a:1": helpers.FakeBarrel(helpers.results(3))}
        gateway = make_gateway(barrels, disconnect_check=0.1)
        stream = gateway.WatchStats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual([b.address for b in next(stream).barrels], ["a:1"])

        def add_barrel() -> None:
            """Start a Barrel the way a runtime addition does: listed in the config, then its first heartbeat."""
            barrels["b:2"] = helpers.FakeBarrel(helpers.results(5))
            gateway.barrels["b:2"] = BarrelInfo(barrels["b:2"])  # the fake in place of the real stub, before the beat
            gateway.RegisterBarrel(googol_pb2.RegisterBarrelRequest(address="b:2"), CONTEXT)

        threading.Timer(0.2, add_barrel).start()
        second = next(stream)
        stream.close()
        self.assertEqual([b.address for b in second.barrels], ["a:1", "b:2"])


class RecoveringTest(unittest.TestCase):
    """While a live Barrel lags behind the others, Search and Inlinks skip it."""

    def setUp(self) -> None:
        """A Gateway with two Barrels that hold the same pages, checking at every call."""
        self.a = helpers.FakeBarrel(helpers.results(3))
        self.b = helpers.FakeBarrel(helpers.results(3))
        self.gateway = make_gateway({"a:1": self.a, "b:2": self.b})

    def refused(self, call: Callable[[], object]) -> bool:
        """Run a call and tell whether it was refused as recovering.

        Args:
            call (Callable[[], object]): The Gateway call.

        Returns:
            bool: True if it aborted with UNAVAILABLE and the recovering message.
        """
        try:
            call()
        except helpers.Aborted as error:
            return error.code == UNAVAILABLE and error.details == RECOVERING
        return False

    def test_equal_barrels_search_normally(self) -> None:
        """Barrels with the same fingerprints answer."""
        self.assertEqual(len(search(self.gateway, "coimbra")), 3)

    def test_a_lagging_barrel_is_skipped_by_the_searches(self) -> None:
        """From the second check on the lagging Barrel gets no searches, but the Barrel in sync keeps answering."""
        self.b.prints = [0, 5, 0]
        search(self.gateway, "coimbra")  # the grace period: the first difference is tolerated
        search(self.gateway, "coimbra")
        self.b.searched.clear()
        for _ in range(4):
            self.assertEqual(len(search(self.gateway, "coimbra")), 3)
        self.assertEqual(self.b.searched, [])

    def test_the_lagging_barrel_is_asked_to_resync(self) -> None:
        """From the second check on, the Gateway asks the lagging Barrel (and only it) to run a PeerSync round."""
        self.b.prints = [0, 5, 0]
        search(self.gateway, "coimbra")  # the grace period: nothing is asked yet
        self.assertEqual((self.a.resyncs, self.b.resyncs), (0, 0))
        search(self.gateway, "coimbra")
        self.assertEqual((self.a.resyncs, self.b.resyncs), (0, 1))

    def test_resync_is_not_asked_again_within_the_interval(self) -> None:
        """With a CONSISTENCY_INTERVAL the same Barrel is asked once, not at every search."""
        self.gateway.consistency_interval = 1000
        self.b.prints = [0, 5, 0]
        self.gateway.consistency.recovering_now = True
        self.gateway.consistency.checked_at = float("inf")
        self.gateway.prints = {"a:1": self.a.prints, "b:2": self.b.prints}
        for _ in range(3):
            search(self.gateway, "coimbra")
        self.assertEqual(self.b.resyncs, 1)

    def test_the_search_is_refused_when_no_barrel_is_in_sync(self) -> None:
        """With no Barrel to take as the reference (none answered Fingerprints) the search waits for the recovery."""
        self.gateway.consistency.recovering_now = True
        self.gateway.consistency.checked_at = float("inf")
        self.assertTrue(self.refused(partial(search, self.gateway, "coimbra")))

    def test_stats_tell_which_barrel_is_in_sync(self) -> None:
        """The statistics mark the differing Barrel only from the second check on, until it catches up."""

        def states() -> dict[str, str]:
            """Return the state column of the statistics, by Barrel."""
            return {b.address: b.state for b in self.gateway._stats().barrels}

        self.assertEqual(states(), {"a:1": "synced", "b:2": "synced"})
        self.b.prints = [0, 5, 0]
        self.assertEqual(states(), {"a:1": "synced", "b:2": "synced"})
        self.assertEqual(states(), {"a:1": "synced", "b:2": "syncing"})
        self.b.prints = self.a.prints
        self.assertEqual(states(), {"a:1": "synced", "b:2": "synced"})

    def test_searches_resume_when_the_barrels_are_equal_again(self) -> None:
        """Once the lagging Barrel has caught up, the next check clears the refusal."""
        self.b.prints = [0, 5, 0]
        search(self.gateway, "coimbra")
        self.b.prints = [0, 0, 0]
        search(self.gateway, "coimbra")
        self.assertEqual(len(search(self.gateway, "coimbra")), 3)
        self.assertGreater(len(self.b.searched), 0)

    def test_a_single_difference_is_ignored(self) -> None:
        """A difference that is gone at the next check (a commit in progress) never refuses a search."""
        self.b.prints = [0, 5, 0]
        search(self.gateway, "coimbra")
        self.b.prints = [0, 0, 0]
        search(self.gateway, "coimbra")
        self.b.prints = [0, 7, 0]
        self.assertEqual(len(search(self.gateway, "coimbra")), 3)

    def test_a_barrel_that_is_down_does_not_count_as_lagging(self) -> None:
        """A Barrel that does not answer is not compared: the searches go on with the others."""
        self.b.error = helpers.FakeRpcError(UNAVAILABLE)
        for _ in range(3):
            self.assertEqual(len(search(self.gateway, "coimbra")), 3)

    def test_the_check_is_not_repeated_within_the_interval(self) -> None:
        """With CONSISTENCY_INTERVAL seconds between checks, a Gateway does not ask the Barrels at every search."""
        asked = []
        original = self.a.Fingerprints

        def counting(request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.FingerprintsResponse:
            """Count the call, then answer.

            Args:
                request (google.protobuf.empty_pb2.Empty): Nothing.
                timeout (float | None): Ignored.

            Returns:
                googol_pb2.FingerprintsResponse: The fake's fingerprints.
            """
            asked.append(1)
            return original(request, timeout)

        patcher = mock.patch.object(self.a, "Fingerprints", counting)
        patcher.start()
        self.addCleanup(patcher.stop)
        gateway = make_gateway({"a:1": self.a, "b:2": self.b}, consistency_interval=60)
        for _ in range(5):
            search(gateway, "coimbra")
        self.assertEqual(len(asked), 1)

    def test_stats_still_work_while_recovering(self) -> None:
        """The statistics are not refused, so the recovery can be watched."""
        self.b.prints = [0, 5, 0]
        search(self.gateway, "coimbra")
        stats = self.gateway.Stats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(len(stats.barrels), 2)


class PushedStatsTest(unittest.TestCase):
    """The statistics are event driven: the Barrels push, the Gateway never asks while the stream is open."""

    def test_pushed_report_replaces_the_questions(self) -> None:
        """With the stream open, Stats does not call Size or SearchStats on the Barrel."""
        barrel = helpers.FakeBarrel(helpers.results(3))
        asked = []

        def size(request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.SizeResponse:
            """Record that the Gateway asked.

            Args:
                request (google.protobuf.empty_pb2.Empty): Nothing.
                timeout (float | None): Ignored.
            """
            asked.append("Size")
            return googol_pb2.SizeResponse(size=0)

        patcher = mock.patch.object(barrel, "Size", size)
        patcher.start()
        self.addCleanup(patcher.stop)
        gateway = make_gateway({"a:1": barrel})
        barrel.bump()
        deadline = time.monotonic() + 2
        while "a:1" not in gateway.reports and time.monotonic() < deadline:
            time.sleep(0.01)
        stats = gateway.Stats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(stats.indexed_pages, 3)
        self.assertEqual(asked, [])

    def test_watch_hears_a_barrel_change_at_once(self) -> None:
        """A change that happens only inside a Barrel (another Gateway's search) reaches the watcher quickly."""
        barrel = helpers.FakeBarrel(helpers.results(3))
        gateway = make_gateway({"a:1": barrel})
        stream = gateway.WatchStats(empty_pb2.Empty(), CONTEXT)
        next(stream)
        started = time.monotonic()
        barrel.counts["coimbra"] = 1
        barrel.bump()
        second = next(stream)
        stream.close()
        self.assertEqual(list(second.top_searches), ["coimbra"])
        self.assertLess(time.monotonic() - started, 0.5)

    def test_watch_hears_a_barrel_that_dies(self) -> None:
        """When the Barrel's stream breaks the watcher gets a message showing it down, with no polling."""
        barrel = helpers.FakeBarrel(helpers.results(3))
        gateway = make_gateway({"a:1": barrel}, heartbeat_interval=60)
        stream = gateway.WatchStats(empty_pb2.Empty(), CONTEXT)
        next(stream)
        barrel.error = helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)
        second = next(stream)
        stream.close()
        self.assertEqual(second.barrels[0].state, "down")


if __name__ == "__main__":
    unittest.main()
