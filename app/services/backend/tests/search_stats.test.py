"""Tests of the search statistics a Barrel keeps: the SearchStats counter, their ZODB snapshot and the Barrel RPC."""

import tempfile
import unittest

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.components.index import Index
from services.barrel.components.search_stats import SearchStats
from stubs.proto import googol_pb2, googol_pb2_grpc


class SearchStatsTest(unittest.TestCase):
    """The counter of served queries and their time."""

    def test_counts_queries_and_time(self) -> None:
        """Every recorded search adds to its query's count and to the total time."""
        stats = SearchStats()
        stats.record("coimbra", 0.5)
        stats.record("coimbra", 0.25)
        stats.record("porto", 0.25)
        self.assertEqual(stats.totals(), (1.0, 3))
        self.assertEqual(stats.top(10), [("coimbra", 2), ("porto", 1)])

    def test_top_is_cut_and_ties_are_alphabetical(self) -> None:
        """Only the asked number of queries come back; equal counts are in alphabetical order."""
        stats = SearchStats()
        for query in ("b", "a", "c"):
            stats.record(query, 0.0)
        self.assertEqual(stats.top(2), [("a", 1), ("b", 1)])

    def test_starts_from_what_was_saved(self) -> None:
        """A counter made from a saved snapshot goes on from it."""
        stats = SearchStats({"coimbra": 4}, 2.0, 4)
        stats.record("coimbra", 1.0)
        self.assertEqual(stats.snapshot(), ({"coimbra": 5}, 3.0, 5))


class IndexStatsTest(unittest.TestCase):
    """The snapshot of the statistics in the Index's file."""

    def test_saved_statistics_survive_a_reopen(self) -> None:
        """What save_search_stats stored is what load_search_stats gives after the file is opened again."""
        with tempfile.TemporaryDirectory() as directory:
            path = directory + "/barrel.fs"
            index = Index(path)
            self.assertEqual(index.load_search_stats(), ({}, 0.0, 0))
            index.save_search_stats({"coimbra": 3, "porto": 1}, 1.5, 4)
            index.save_search_stats({"coimbra": 5, "porto": 1}, 2.5, 6)
            index.close()
            reopened = Index(path)
            self.assertEqual(reopened.load_search_stats(), ({"coimbra": 5, "porto": 1}, 2.5, 6))
            reopened.close()


class BarrelStatsTest(unittest.TestCase):
    """A real Barrel counts the searches it serves, answers SearchStats and keeps the numbers across a restart."""

    def setUp(self) -> None:
        """Start a Barrel with one page."""
        self.directory = tempfile.TemporaryDirectory()
        self.barrel, self.server, self.address = helpers.start_barrel(self.directory.name, "stats")
        self.stub = googol_pb2_grpc.BarrelStub(grpc.insecure_channel(self.address))
        page = googol_pb2.Page(url="http://site.test/a", title="t", snippet="s", words=["coimbra"])
        self.stub.IndexPage(page, timeout=5)
        self.stub.Commit(googol_pb2.UrlRequest(url="http://site.test/a"), timeout=5)

    def tearDown(self) -> None:
        """Stop the Barrel and close its index."""
        self.server.stop(0).wait()
        self.barrel.index.close()
        self.directory.cleanup()

    def search(self, *terms: str) -> None:
        """Ask the Barrel for a search.

        Args:
            *terms (str): The words.
        """
        self.stub.Search(googol_pb2.BarrelSearchRequest(terms=list(terms)), timeout=5)

    def test_it_reports_the_searches_it_served(self) -> None:
        """SearchStats gives the queries with their counts, the number of searches and their time."""
        self.search("coimbra")
        self.search("coimbra")
        self.search("coimbra", "porto")
        reply = self.stub.SearchStats(empty_pb2.Empty(), timeout=5)
        self.assertEqual([(q.query, q.count) for q in reply.top_queries], [("coimbra", 2), ("coimbra porto", 1)])
        self.assertEqual(reply.searches, 3)
        self.assertGreater(reply.search_seconds, 0.0)

    def test_it_reports_at_most_the_configured_number_of_queries(self) -> None:
        """Only the SEARCH_STATS_TOP most common queries come back."""
        self.barrel.stats_top = 1
        self.search("coimbra")
        self.search("coimbra")
        self.search("porto")
        reply = self.stub.SearchStats(empty_pb2.Empty(), timeout=5)
        self.assertEqual([q.query for q in reply.top_queries], ["coimbra"])

    def test_the_statistics_survive_a_restart(self) -> None:
        """After a save and a new Barrel on the same file, the counts are still there."""
        self.search("coimbra")
        self.search("coimbra")
        self.barrel.save_search_stats()
        self.server.stop(0).wait()
        self.barrel.index.close()
        self.barrel, self.server, self.address = helpers.start_barrel(self.directory.name, "stats")
        self.stub = googol_pb2_grpc.BarrelStub(grpc.insecure_channel(self.address))
        reply = self.stub.SearchStats(empty_pb2.Empty(), timeout=5)
        self.assertEqual([(q.query, q.count) for q in reply.top_queries], [("coimbra", 2)])
        self.assertEqual(reply.searches, 2)

    def test_watch_report_pushes_a_search_and_a_new_page(self) -> None:
        """WatchReport sends the report now, then one message after a search and one after a page is committed."""
        stream = self.stub.WatchReport(empty_pb2.Empty(), timeout=10)
        first = next(stream)
        self.assertEqual((first.size, first.stats.searches), (1, 0))
        self.search("coimbra")
        second = next(stream)
        self.assertEqual((second.size, second.stats.searches), (1, 1))
        page = googol_pb2.Page(url="http://site.test/b", title="t", snippet="s", words=["porto"])
        self.stub.IndexPage(page, timeout=5)
        self.stub.Commit(googol_pb2.UrlRequest(url="http://site.test/b"), timeout=5)
        third = next(stream)
        stream.cancel()
        self.assertEqual(third.size, 2)


if __name__ == "__main__":
    unittest.main()
