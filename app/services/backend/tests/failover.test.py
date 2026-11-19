"""Tests of the Gateway with two real Barrels: search, ranking by inbound links, and failover when a Barrel dies."""

import tempfile
import unittest

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.downloader.components.outbox import Outbox
from services.downloader.types.parsed_page import ParsedPage
from services.gateway.gateway import Gateway
from stubs.proto import googol_pb2

CONTEXT = helpers.FakeContext()


def page(number: int, links: list[int]) -> ParsedPage:
    """Build a page about Coimbra.

    Args:
        number (int): Its number, used in the URL.
        links (list[int]): The numbers of the pages it links to.

    Returns:
        ParsedPage: The page, as web.parse returns it.
    """
    return {
        "url": "http://site.test/%d" % number,
        "title": "Page %d" % number,
        "snippet": "text of page %d" % number,
        "words": ["universidade", "de", "coimbra"],
        "links": ["http://site.test/%d" % n for n in links],
    }


class FailoverTest(unittest.TestCase):
    """A Gateway in front of two replicas keeps answering while at least one is alive."""

    def setUp(self) -> None:
        """Start two Barrels with the same three pages, and a Gateway over them.

        Page 2 has two inbound links (from 1 and 3), pages 1 and 3 have none.
        """
        self.directory = tempfile.TemporaryDirectory()
        self.started: list[tuple[Barrel, grpc.Server, str]] = []
        self.barrel_a, self.server_a, self.a = self.start("a")
        self.barrel_b, self.server_b, self.b = self.start("b")
        self.pool = [self.a, self.b]
        self.outbox = Outbox(
            self.current_pool, 3, 1000, 30, min_barrels=helpers.one
        )  # never expels: these tests are about the pool
        for number, links in ((1, [2]), (2, []), (3, [2])):
            self.assertTrue(self.outbox.deliver(page(number, links)))
        self.gateway = Gateway(self.current_pool, 60, 3, 0.05)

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
        """Return the Barrels now.

        Returns:
            list[str]: Their host:port.
        """
        return list(self.pool)

    def search(self, query: str) -> list[str]:
        """Search through the Gateway.

        Args:
            query (str): The query.

        Returns:
            list[str]: The URLs found, in order.
        """
        response = self.gateway.Search(googol_pb2.SearchRequest(query=query), CONTEXT)
        return [r.url for r in response.results]

    def test_results_are_ordered_by_inbound_links(self) -> None:
        """The page with most links from other pages comes first; ties are in URL order."""
        self.assertEqual(self.search("coimbra"), ["http://site.test/2", "http://site.test/1", "http://site.test/3"])

    def test_every_word_in_any_order(self) -> None:
        """Several words find the pages with all of them, in any order; a word no page has means no results."""
        self.assertEqual(len(self.search("universidade de coimbra")), 3)
        self.assertEqual(len(self.search("coimbra universidade")), 3)
        self.assertEqual(self.search("coimbra palavrainexistente"), [])

    def test_pages_linking_to_a_page(self) -> None:
        """Inlinks lists every known page that links to a URL."""
        response = self.gateway.Inlinks(googol_pb2.UrlRequest(url="http://site.test/2"), CONTEXT)
        self.assertEqual(sorted(response.urls), ["http://site.test/1", "http://site.test/3"])

    def test_search_survives_the_death_of_a_barrel(self) -> None:
        """With one replica dead every search still works, whichever one the Gateway tries first."""
        self.server_a.stop(0).wait()
        for _ in range(10):
            self.assertEqual(len(self.search("coimbra")), 3)

    def test_search_fails_clearly_when_every_barrel_is_dead(self) -> None:
        """With no replica alive the client gets UNAVAILABLE, not a hang or a crash."""
        self.server_a.stop(0).wait()
        self.server_b.stop(0).wait()
        with self.assertRaises(helpers.Aborted) as error:
            self.search("coimbra")
        self.assertEqual(error.exception.code, grpc.StatusCode.UNAVAILABLE)

    def test_indexing_goes_on_without_the_dead_barrel(self) -> None:
        """After the dead Barrel leaves the Downloader's pool, new pages are searchable through the Gateway."""
        self.server_b.stop(0).wait()
        self.pool = [self.a]
        self.assertTrue(self.outbox.deliver(page(4, [])))
        self.pool = [self.a, self.b]  # the Gateway still has both assigned
        for _ in range(10):
            self.assertIn("http://site.test/4", self.search("coimbra"))

    def test_stats_show_a_barrel_that_stops_answering_as_down(self) -> None:
        """Statistics show each active Barrel with its size, and the one that stops answering as down."""
        stats = self.gateway.Stats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual({b.address: b.size for b in stats.barrels}, {self.a: 3, self.b: 3})
        self.server_b.stop(0).wait()
        stats = self.gateway.Stats(empty_pb2.Empty(), CONTEXT)
        self.assertEqual({b.address: b.state for b in stats.barrels}, {self.a: "synced", self.b: "down"})


if __name__ == "__main__":
    unittest.main()
