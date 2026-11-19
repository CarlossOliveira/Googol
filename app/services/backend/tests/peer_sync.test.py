"""Tests of PeerSync: a barrel pulls from the others the pages it lacks (new barrel, barrel back after a failure)."""

import tempfile
import unittest
from collections.abc import Iterable
from typing import Never

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.barrel.components.index import GROUPS
from services.barrel.components.peer_sync import BATCH, PeerSync
from services.common.text.hash64 import hash64
from services.common.text.words import words
from stubs.proto import googol_pb2, googol_pb2_grpc


def add_page(barrel: Barrel, url: str, text: str, links: Iterable[str] = ()) -> None:
    """Store a page on a barrel and commit it.

    Args:
        barrel (Barrel): The barrel.
        url (str): The page's URL.
        text (str): Its text (split with words()).
        links (Iterable[str]): The URLs it links to.
    """
    barrel.index.add_pending(url, "title " + url, "snippet of " + url, words(text), list(links))
    barrel.index.commit(url)


def same_group_urls(count: int) -> list[str]:
    """Build URLs that all fall in group 0.

    Args:
        count (int): How many.

    Returns:
        list[str]: URLs that share one group (so one sync has to fetch them in several batches).
    """
    urls: list[str] = []
    i = 0
    while len(urls) < count:
        url = "http://site.test/p%d" % i
        if hash64(url) % GROUPS == 0:
            urls.append(url)
        i += 1
    return urls


class FakePeer(googol_pb2_grpc.BarrelStub):
    """A BarrelStub with scripted answers, for the cases a real barrel does not produce.

    Attributes:
        groups (list[int]): What Fingerprints answers.
        urls (list[str]): What GroupUrls answers (every group).
        pages (list[googol_pb2.Page]): What GetPages answers.
        fail_group_urls (bool): If True, GroupUrls fails with UNAVAILABLE.
        asked (list[list[str]]): The URLs of each GetPages received.
        fingerprint_timeouts (list[float | None]): The timeout of each Fingerprints received.
    """

    def __init__(
        self,
        groups: list[int],
        urls: Iterable[str] = (),
        pages: Iterable[googol_pb2.Page] = (),
        fail_group_urls: bool = False,
    ) -> None:
        """Answer with the given data.

        Args:
            groups (list[int]): What Fingerprints answers.
            urls (Iterable[str]): What GroupUrls answers.
            pages (Iterable[googol_pb2.Page]): What GetPages answers.
            fail_group_urls (bool): If True, GroupUrls fails.
        """
        self.groups = groups
        self.urls = list(urls)
        self.pages = list(pages)
        self.fail_group_urls = fail_group_urls
        self.asked: list[list[str]] = []
        self.fingerprint_timeouts: list[float | None] = []

    def Fingerprints(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.FingerprintsResponse:
        """Record the timeout and answer the scripted fingerprints.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Recorded.

        Returns:
            googol_pb2.FingerprintsResponse: groups.
        """
        self.fingerprint_timeouts.append(timeout)
        return googol_pb2.FingerprintsResponse(groups=self.groups)

    def GroupUrls(self, request: googol_pb2.GroupRequest, timeout: float | None = None) -> googol_pb2.UrlList:
        """Answer the scripted URLs, or fail.

        Args:
            request (googol_pb2.GroupRequest): The group (ignored).
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.UrlList: urls.
        """
        if self.fail_group_urls:
            raise helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)
        return googol_pb2.UrlList(urls=self.urls)

    def GetPages(self, request: googol_pb2.UrlList, timeout: float | None = None) -> googol_pb2.PageList:
        """Record what was asked and answer the scripted pages.

        Args:
            request (googol_pb2.UrlList): The URLs wanted.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.PageList: pages.
        """
        self.asked.append(list(request.urls))
        return googol_pb2.PageList(pages=self.pages)


class PeerSyncTest(unittest.TestCase):
    """PeerSync makes the barrel's pages equal to the peers'."""

    def setUp(self) -> None:
        """Start two real barrels, A (the peer) and B (the one catching up), and a PeerSync of B towards A."""
        self.directory = tempfile.TemporaryDirectory()
        self.started: list[tuple[Barrel, grpc.Server]] = []
        self.barrel_a, self.address_a = self.start("a")
        self.barrel_b, self.address_b = self.start("b")
        self.sync = PeerSync(self.barrel_b.index, self.peers_of_b, 3)

    def start(self, name: str) -> tuple[Barrel, str]:
        """Start a barrel and remember it for tearDown.

        Args:
            name (str): Its index file name.

        Returns:
            tuple[Barrel, str]: The barrel and its host:port.
        """
        barrel, server, address = helpers.start_barrel(self.directory.name, name)
        self.started.append((barrel, server))
        return barrel, address

    def tearDown(self) -> None:
        """Stop the servers, close the indexes and remove the folder."""
        for barrel, server in self.started:
            server.stop(0).wait()
            barrel.index.close()
        self.directory.cleanup()

    def peers_of_b(self) -> list[str]:
        """Return the peers of B: only A.

        Returns:
            list[str]: A's host:port.
        """
        return [self.address_a]

    def peers_of_a(self) -> list[str]:
        """Return the peers of A: only B.

        Returns:
            list[str]: B's host:port.
        """
        return [self.address_b]

    def test_empty_barrel_gets_every_page(self) -> None:
        """B starts empty and ends with all of A's pages, searchable, with the same fingerprints."""
        for i in range(25):
            add_page(self.barrel_a, "http://site.test/%d" % i, "coimbra pagina %d" % i, ["http://site.test/links"])
        self.assertTrue(self.sync.run())
        self.assertEqual(self.barrel_b.index.size(), 25)
        self.assertEqual(self.barrel_b.index.fingerprints(), self.barrel_a.index.fingerprints())
        self.assertEqual(len(self.barrel_b.index.search(["coimbra"])), 25)
        self.assertEqual(len(self.barrel_b.index.inlinks_of("http://site.test/links")), 25)

    def test_pages_of_one_group_come_in_several_batches(self) -> None:
        """More missing pages in one group than fit in a GetPages are all fetched, a batch at a time."""
        urls = same_group_urls(BATCH * 2 + 3)
        for url in urls:
            add_page(self.barrel_a, url, "coimbra")
        self.assertTrue(self.sync.run())
        self.assertEqual(self.barrel_b.index.size(), len(urls))

    def test_barrel_with_some_pages_gets_the_rest(self) -> None:
        """B had part of the pages: it ends equal to A, and what it had is untouched."""
        for i in range(5):
            add_page(self.barrel_a, "http://site.test/%d" % i, "coimbra")
        for i in range(2):
            add_page(self.barrel_b, "http://site.test/%d" % i, "coimbra")
        self.assertTrue(self.sync.run())
        self.assertEqual(self.barrel_b.index.size(), 5)
        self.assertEqual(self.barrel_b.index.fingerprints(), self.barrel_a.index.fingerprints())

    def test_second_round_changes_nothing(self) -> None:
        """When the fingerprints already match, a round fetches nothing and still completes."""
        add_page(self.barrel_a, "http://site.test/a", "coimbra")
        self.assertTrue(self.sync.run())
        before = self.barrel_b.index.fingerprints()
        self.assertTrue(self.sync.run())
        self.assertEqual(self.barrel_b.index.fingerprints(), before)
        self.assertEqual(self.barrel_b.index.size(), 1)

    def test_page_left_pending_is_promoted(self) -> None:
        """B acked a page but never got its Commit, A committed it: after the sync B has it searchable, not pending."""
        url = "http://site.test/a"
        add_page(self.barrel_a, url, "coimbra")
        self.barrel_b.index.add_pending(url, "t", "s", ["coimbra"], [])
        self.assertTrue(self.sync.run())
        self.assertEqual(self.barrel_b.index.size(), 1)
        self.assertNotIn(url, self.barrel_b.index.pending)

    def test_barrels_converge_by_pulling_from_each_other(self) -> None:
        """A has one page and B another; each pulls from the other and both end with both."""
        add_page(self.barrel_a, "http://site.test/only-a", "coimbra")
        add_page(self.barrel_b, "http://site.test/only-b", "coimbra")
        sync_a = PeerSync(self.barrel_a.index, self.peers_of_a, 3)
        self.assertTrue(self.sync.run())
        self.assertTrue(sync_a.run())
        self.assertEqual(self.barrel_a.index.size(), 2)
        self.assertEqual(self.barrel_b.index.size(), 2)
        self.assertEqual(self.barrel_a.index.fingerprints(), self.barrel_b.index.fingerprints())

    def test_peer_that_does_not_answer_is_skipped(self) -> None:
        """A peer that is down does not stop the round: it is skipped until the next one, and the round completes."""
        sync = PeerSync(self.barrel_b.index, lambda: ["localhost:1"], 1)
        self.assertTrue(sync.run())
        self.assertEqual(self.barrel_b.index.size(), 0)

    def test_first_question_gets_the_short_probe_timeout(self) -> None:
        """Fingerprints is asked with the probe timeout, not the full one: a peer that is down costs little."""
        peer = FakePeer([0] * GROUPS)
        sync = PeerSync(self.barrel_b.index, lambda: ["x:1"], 7, probe_timeout=2)
        sync.stubs = helpers.FakeStubs({"x:1": peer})
        self.assertTrue(sync.run())
        self.assertEqual(peer.fingerprint_timeouts, [2])

    def test_no_peers_is_a_complete_round(self) -> None:
        """A lone barrel has nobody to sync with, and that counts as done."""
        sync = PeerSync(self.barrel_b.index, list, 1)
        self.assertTrue(sync.run())

    def test_unreadable_list_of_peers_is_an_incomplete_round(self) -> None:
        """If the config has no list of barrels the round fails, to be tried again."""

        def broken() -> Never:
            """Fail like Resources does without a BARRELS key.

            Raises:
                KeyError: Always.
            """
            raise KeyError("BARRELS")

        self.assertFalse(PeerSync(self.barrel_b.index, broken, 1).run())

    def test_peer_failing_halfway_is_an_incomplete_round(self) -> None:
        """A peer that answers its fingerprints and then fails is reported, so the barrel does not count as synced."""
        peer = FakePeer([1] * GROUPS, fail_group_urls=True)
        sync = PeerSync(self.barrel_b.index, lambda: ["x:1"], 1)
        sync.stubs = helpers.FakeStubs({"x:1": peer})
        self.assertFalse(sync.run())

    def test_peer_with_another_number_of_groups_is_refused(self) -> None:
        """Fingerprints of a different length cannot be compared: the round is incomplete and nothing is fetched."""
        peer = FakePeer([1, 2, 3], urls=["http://site.test/a"])
        sync = PeerSync(self.barrel_b.index, lambda: ["x:1"], 1)
        sync.stubs = helpers.FakeStubs({"x:1": peer})
        self.assertFalse(sync.run())
        self.assertEqual(peer.asked, [])

    def test_pages_from_a_peer_are_cleaned_like_any_other(self) -> None:
        """Control characters and unsafe links in a peer's page are removed; an unsafe URL is not even requested."""
        url = "http://evil.test/a"
        groups = [0] * GROUPS
        groups[hash64(url) % GROUPS] = 1  # differs from this barrel's, so the group is compared
        page = googol_pb2.Page(
            url=url,
            title="red \x1b[31mtitle",
            snippet="s",
            words=["coimbra"],
            links=["javascript:alert(1)", "http://ok.test/"],
        )
        peer = FakePeer(groups, urls=[url, "javascript:alert(1)"], pages=[page])
        sync = PeerSync(self.barrel_b.index, lambda: ["x:1"], 1)
        sync.stubs = helpers.FakeStubs({"x:1": peer})
        self.assertTrue(sync.run())
        self.assertEqual(peer.asked, [[url]])
        title, _, _, links = self.barrel_b.index.docs[url]
        self.assertNotIn("\x1b", title)
        self.assertEqual(links, ("http://ok.test/",))


if __name__ == "__main__":
    unittest.main()
