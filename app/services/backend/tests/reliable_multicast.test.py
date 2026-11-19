"""Tests of the reliable multicast over real gRPC: Downloader's Outbox and two real Barrels (replicas)."""

import tempfile
import unittest

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.common.rpc.stubs import Stubs
from services.downloader.components.outbox import Outbox
from services.downloader.types.parsed_page import ParsedPage
from stubs.proto import googol_pb2, googol_pb2_grpc

PAGE: ParsedPage = {
    "url": "http://site.test/a",
    "title": "Universidade de Coimbra",
    "snippet": "about coimbra",
    "words": ["universidade", "de", "coimbra"],
    "links": ["http://site.test/b"],
}


class ReliableMulticastTest(unittest.TestCase):
    """Barrels end up with identical information, and a page is searchable only when all of them have it."""

    def setUp(self) -> None:
        """Start two Barrels and a Outbox whose pool is both."""
        self.directory = tempfile.TemporaryDirectory()
        self.started: list[tuple[Barrel, grpc.Server, str]] = []
        self.stubs = Stubs(googol_pb2_grpc.BarrelStub)
        self.barrel_a, self.server_a, self.a = self.start("a")
        self.barrel_b, self.server_b, self.b = self.start("b")
        self.pool = [self.a, self.b]
        self.outbox = Outbox(
            self.current_pool, 3, 1000, 30, min_barrels=helpers.one
        )  # never expels: these tests are about the pool

    def start(self, name: str) -> tuple[Barrel, grpc.Server, str]:
        """Start a Barrel and remember it for tearDown.

        Args:
            name (str): Its index file name.

        Returns:
            tuple[Barrel, grpc.Server, str]: The Barrel, its server and its host:port.
        """
        started = helpers.start_barrel(self.directory.name, name)
        self.started.append(started)
        return started

    def tearDown(self) -> None:
        """Stop the servers, close the indexes and remove the folder."""
        for barrel, server, _ in self.started:
            server.stop(0).wait()
            barrel.index.close()
        self.directory.cleanup()

    def current_pool(self) -> list[str]:
        """Return the pool right now.

        Returns:
            list[str]: The Barrels to deliver to.
        """
        return list(self.pool)

    def size(self, address: str) -> int:
        """Ask a Barrel its size.

        Args:
            address (str): The Barrel's host:port.

        Returns:
            int: Its searchable pages.
        """
        response: googol_pb2.SizeResponse = self.stubs.get(address).Size(empty_pb2.Empty(), timeout=3)
        return response.size

    def search(self, address: str, terms: list[str]) -> list[googol_pb2.Result]:
        """Search one Barrel.

        Args:
            address (str): The Barrel's host:port.
            terms (list[str]): The terms.

        Returns:
            list[googol_pb2.Result]: What it found.
        """
        request = googol_pb2.BarrelSearchRequest(terms=terms)
        return list(self.stubs.get(address).Search(request, timeout=3).results)

    def test_replicas_hold_the_same_information(self) -> None:
        """After a delivery both Barrels answer the same search, with the same results and inlinks."""
        self.assertTrue(self.outbox.deliver(PAGE))
        self.assertEqual((self.size(self.a), self.size(self.b)), (1, 1))
        self.assertEqual(self.search(self.a, ["coimbra"]), self.search(self.b, ["coimbra"]))
        self.assertEqual(self.search(self.a, ["coimbra"])[0].url, PAGE["url"])
        request = googol_pb2.UrlRequest(url="http://site.test/b")
        for address in self.pool:
            self.assertEqual(list(self.stubs.get(address).Inlinks(request, timeout=3).urls), [PAGE["url"]])

    def test_acked_page_is_not_searchable_until_commit(self) -> None:
        """IndexPage is only the ACK: the page becomes searchable with Commit."""
        stub = self.stubs.get(self.a)
        stub.IndexPage(googol_pb2.Page(**PAGE), timeout=3)
        self.assertEqual(self.size(self.a), 0)
        self.assertEqual(self.search(self.a, ["coimbra"]), [])
        stub.Commit(googol_pb2.UrlRequest(url=PAGE["url"]), timeout=3)
        self.assertEqual(self.size(self.a), 1)

    def test_commit_of_a_page_never_received(self) -> None:
        """A Barrel that never got the page answers NOT_FOUND to Commit, so the worker sends it again."""
        with self.assertRaises(grpc.RpcError) as error:
            self.stubs.get(self.a).Commit(googol_pb2.UrlRequest(url="http://site.test/never"), timeout=3)
        self.assertEqual(error.exception.code(), grpc.StatusCode.NOT_FOUND)

    def test_batch_is_acked_then_committed_in_one_call_each(self) -> None:
        """IndexPages stores several pages as pending; CommitPages makes them all searchable."""
        stub = self.stubs.get(self.a)
        pages: list[ParsedPage] = [{**PAGE, "url": "http://site.test/%d" % number} for number in range(3)]
        stub.IndexPages(googol_pb2.PageList(pages=[googol_pb2.Page(**page) for page in pages]), timeout=3)
        self.assertEqual(self.size(self.a), 0)
        stub.CommitPages(googol_pb2.UrlList(urls=[page["url"] for page in pages]), timeout=3)
        self.assertEqual(self.size(self.a), 3)

    def test_commit_of_a_batch_with_a_page_never_received(self) -> None:
        """CommitPages answers NOT_FOUND and commits nothing if one page never arrived, so the worker sends all again."""
        stub = self.stubs.get(self.a)
        stub.IndexPages(googol_pb2.PageList(pages=[googol_pb2.Page(**PAGE)]), timeout=3)
        with self.assertRaises(grpc.RpcError) as error:
            stub.CommitPages(googol_pb2.UrlList(urls=[PAGE["url"], "http://site.test/never"]), timeout=3)
        self.assertEqual(error.exception.code(), grpc.StatusCode.NOT_FOUND)
        self.assertEqual(self.size(self.a), 0)

    def test_search_returns_the_slice_asked_for(self) -> None:
        """Search with offset and limit returns only that part of the ranking."""
        pages: list[ParsedPage] = [{**PAGE, "url": "http://site.test/%d" % number} for number in range(5)]
        self.assertTrue(self.outbox.deliver_many(pages))
        stub = self.stubs.get(self.a)
        everything = [r.url for r in stub.Search(googol_pb2.BarrelSearchRequest(terms=["coimbra"]), timeout=3).results]
        self.assertEqual(len(everything), 5)
        asked = googol_pb2.BarrelSearchRequest(terms=["coimbra"], offset=1, limit=2)
        self.assertEqual([r.url for r in stub.Search(asked, timeout=3).results], everything[1:3])

    def test_barrel_down_means_the_page_is_searchable_nowhere(self) -> None:
        """If a replica does not answer, the page is not searchable on the other one either (consistency)."""
        self.server_b.stop(0).wait()
        self.assertFalse(self.outbox.deliver(PAGE))
        self.assertEqual(self.size(self.a), 0)
        self.assertEqual(self.search(self.a, ["coimbra"]), [])

    def test_removing_the_dead_barrel_from_the_pool_lets_indexing_go_on(self) -> None:
        """The same page is delivered again to the smaller pool and becomes searchable there."""
        self.server_b.stop(0).wait()
        self.assertFalse(self.outbox.deliver(PAGE))
        self.pool = [self.a]
        self.assertTrue(self.outbox.deliver(PAGE))
        self.assertEqual(self.search(self.a, ["coimbra"])[0].url, PAGE["url"])

    def test_delivering_twice_changes_nothing(self) -> None:
        """At-least-once delivery: a repeated page is acked and ignored."""
        self.assertTrue(self.outbox.deliver(PAGE))
        self.assertTrue(self.outbox.deliver(PAGE))
        self.assertEqual((self.size(self.a), self.size(self.b)), (1, 1))
        self.assertEqual(len(self.search(self.a, ["coimbra"])), 1)

    def test_empty_pool(self) -> None:
        """With zero Barrels nothing is delivered."""
        self.pool = []
        self.assertFalse(self.outbox.deliver(PAGE))

    def test_barrel_does_not_trust_what_it_receives(self) -> None:
        """Control characters in the title are removed and unsafe links are dropped, whoever sent the page."""
        page: ParsedPage = {
            **PAGE,
            "title": "Hello\x1b[31m red",
            "links": ["javascript:alert(1)", "http://site.test/ok"],
        }
        self.assertTrue(self.outbox.deliver(page))
        self.assertNotIn("\x1b", self.search(self.a, ["coimbra"])[0].title)
        stub = self.stubs.get(self.a)
        unsafe = stub.Inlinks(googol_pb2.UrlRequest(url="http://site.test/ok"), timeout=3)
        self.assertEqual(list(unsafe.urls), [PAGE["url"]])

    def test_unsafe_page_url_is_acked_and_dropped(self) -> None:
        """A page with an unsafe URL is acked (an error would make the worker retry forever) but never stored."""
        bad: ParsedPage = {**PAGE, "url": "javascript:alert(1)"}
        self.assertTrue(self.outbox.deliver(bad))
        self.assertEqual(self.size(self.a), 0)


if __name__ == "__main__":
    unittest.main()
