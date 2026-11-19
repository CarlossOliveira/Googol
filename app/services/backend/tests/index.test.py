"""Tests of Index: the Barrel's persistent inverted index (search, ranking by inbound links, two-step storage)."""

import tempfile
import threading
import unittest
from collections.abc import Iterable
from pathlib import Path

from services.barrel.components.index import Index
from services.barrel.types.page_data import PageData
from services.barrel.types.search_hit import SearchHit
from services.common.text.words import words


def add_page(index: Index, url: str, text: str, links: Iterable[str] = ()) -> bool:
    """Store a page and commit it, as the two steps of the multicast do.

    Args:
        index (Index): The index.
        url (str): The page's URL.
        text (str): Its text (split with words()).
        links (Iterable[str]): The URLs it links to.

    Returns:
        bool: What commit answered.
    """
    index.add_pending(url, "title " + url, "snippet of " + url, words(text), list(links))
    return index.commit(url)


def urls(results: list[SearchHit]) -> list[str]:
    """Return the URLs of search results.

    Args:
        results (list[SearchHit]): What Index.search returned.

    Returns:
        list[str]: Their URLs, in order.
    """
    return [r["url"] for r in results]


class IndexTest(unittest.TestCase):
    """Index stores pages in two steps and searches them."""

    def setUp(self) -> None:
        """Open an index in a temporary folder."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "barrel.fs")
        self.index = Index(self.path)

    def tearDown(self) -> None:
        """Close the index and remove the folder."""
        self.index.close()
        self.directory.cleanup()

    # --- two steps (reliable multicast on the Barrel side) ---

    def test_pending_page_is_not_searchable(self) -> None:
        """A page acked but not committed does not appear in searches nor in the size."""
        self.index.add_pending("http://s.test/a", "t", "s", ["coimbra"], [])
        self.assertEqual(self.index.search(["coimbra"]), [])
        self.assertEqual(self.index.size(), 0)

    def test_committed_page_is_searchable(self) -> None:
        """After commit the page is found, with its title and snippet."""
        add_page(self.index, "http://s.test/a", "universidade de coimbra")
        self.assertEqual(
            self.index.search(["coimbra"]),
            [{"url": "http://s.test/a", "title": "title http://s.test/a", "snippet": "snippet of http://s.test/a"}],
        )
        self.assertEqual(self.index.size(), 1)

    def test_size_counter_follows_every_write_and_survives_a_reopen(self) -> None:
        """size() counts commits, an add, a repeated commit once and a refused batch not at all; a reopen recounts."""
        add_page(self.index, "http://s.test/a", "coimbra")
        add_page(self.index, "http://s.test/a", "coimbra")
        self.index.add("http://s.test/b", "t", "s", ["porto"], [])
        self.index.add_pending("http://s.test/c", "t", "s", ["x"], [])
        self.assertFalse(self.index.commit_many(["http://s.test/c", "http://s.test/never-sent"]))
        self.assertEqual(self.index.size(), 2)
        self.index.close()
        self.index = Index(self.path)
        self.assertEqual(self.index.size(), 2)

    def test_commit_of_unknown_page(self) -> None:
        """A Barrel that never received the page cannot commit it."""
        self.assertFalse(self.index.commit("http://s.test/never"))

    def test_both_steps_are_idempotent(self) -> None:
        """Repeating either step changes nothing: the URL is the page's identity."""
        self.assertTrue(self.index.add_pending("http://s.test/a", "t", "s", ["x"], []))
        self.assertFalse(self.index.add_pending("http://s.test/a", "other", "s", ["y"], []))
        self.assertTrue(self.index.commit("http://s.test/a"))
        self.assertTrue(self.index.commit("http://s.test/a"))
        self.assertFalse(self.index.add_pending("http://s.test/a", "again", "s", ["z"], []))
        self.assertEqual(self.index.size(), 1)
        self.assertEqual(urls(self.index.search(["x"])), ["http://s.test/a"])
        self.assertEqual(self.index.search(["y"]), [])
        self.assertEqual(self.index.search(["z"]), [])

    def test_pending_links_do_not_count_as_inlinks(self) -> None:
        """Inbound links count only from committed pages."""
        add_page(self.index, "http://s.test/target", "t")
        self.index.add_pending("http://s.test/linker", "t", "s", ["x"], ["http://s.test/target"])
        self.assertEqual(self.index.inlinks_of("http://s.test/target"), [])
        self.index.commit("http://s.test/linker")
        self.assertEqual(self.index.inlinks_of("http://s.test/target"), ["http://s.test/linker"])

    # --- search ---

    def test_inverted_index_finds_every_page_with_the_word(self) -> None:
        """One word gives all the pages that have it, and only those."""
        add_page(self.index, "http://s.test/a", "universidade de coimbra")
        add_page(self.index, "http://s.test/b", "coimbra e porto")
        add_page(self.index, "http://s.test/c", "lisboa")
        self.assertEqual(urls(self.index.search(["coimbra"])), ["http://s.test/a", "http://s.test/b"])
        self.assertEqual(urls(self.index.search(["lisboa"])), ["http://s.test/c"])

    def test_unknown_word_and_empty_terms(self) -> None:
        """A word nobody has, or no words at all, gives nothing."""
        add_page(self.index, "http://s.test/a", "coimbra")
        self.assertEqual(self.index.search(["porto"]), [])
        self.assertEqual(self.index.search(["coimbra", "porto"]), [])
        self.assertEqual(self.index.search([]), [])

    def test_a_page_with_a_repeated_word_appears_once(self) -> None:
        """Repeats inside a page do not repeat the result."""
        add_page(self.index, "http://s.test/a", "x x x")
        self.assertEqual(urls(self.index.search(["x"])), ["http://s.test/a"])

    def test_several_terms_must_all_be_in_the_page_in_any_order(self) -> None:
        """Several terms find the pages with all of them, in any order and with other words in between."""
        add_page(self.index, "http://s.test/a", "ola mundo cruel")
        add_page(self.index, "http://s.test/b", "ola cruel mundo")
        add_page(self.index, "http://s.test/c", "mundo ola")
        add_page(self.index, "http://s.test/d", "ola apenas")
        with_both = ["http://s.test/a", "http://s.test/b", "http://s.test/c"]
        self.assertEqual(urls(self.index.search(["ola", "mundo"])), with_both)
        self.assertEqual(urls(self.index.search(["mundo", "ola"])), with_both)
        self.assertEqual(urls(self.index.search(["ola", "mundo", "cruel"])), ["http://s.test/a", "http://s.test/b"])
        self.assertEqual(urls(self.index.search(["ola", "ausente"])), [])

    # --- ranking and inlinks ---

    def test_results_are_ordered_by_inbound_links(self) -> None:
        """The page with more links from other pages comes first; ties are in URL order."""
        add_page(self.index, "http://s.test/p1", "w")
        add_page(self.index, "http://s.test/p2", "w")
        add_page(self.index, "http://s.test/p3", "w")
        add_page(self.index, "http://s.test/l1", "x", ["http://s.test/p2", "http://s.test/p3"])
        add_page(self.index, "http://s.test/l2", "y", ["http://s.test/p2"])
        self.assertEqual(urls(self.index.search(["w"])), ["http://s.test/p2", "http://s.test/p3", "http://s.test/p1"])

    def test_inlinks_of_a_page(self) -> None:
        """Every known page that links to a URL is listed, indexed or not."""
        add_page(self.index, "http://s.test/l1", "x", ["http://s.test/t", "http://far.test/"])
        add_page(self.index, "http://s.test/l2", "y", ["http://s.test/t"])
        self.assertEqual(self.index.inlinks_of("http://s.test/t"), ["http://s.test/l1", "http://s.test/l2"])
        self.assertEqual(self.index.inlinks_of("http://far.test/"), ["http://s.test/l1"])
        self.assertEqual(self.index.inlinks_of("http://s.test/nobody"), [])

    # --- persistence and concurrency ---

    def test_index_survives_a_restart(self) -> None:
        """Committed pages, links and pending pages are still there after closing and reopening the file."""
        add_page(self.index, "http://s.test/a", "coimbra", ["http://s.test/b"])
        self.index.add_pending("http://s.test/c", "t", "s", ["porto"], [])
        self.index.close()
        self.index = Index(self.path)
        self.assertEqual(urls(self.index.search(["coimbra"])), ["http://s.test/a"])
        self.assertEqual(self.index.inlinks_of("http://s.test/b"), ["http://s.test/a"])
        self.assertEqual(self.index.search(["porto"]), [])
        self.assertTrue(self.index.commit("http://s.test/c"))
        self.assertEqual(urls(self.index.search(["porto"])), ["http://s.test/c"])
        self.assertEqual(self.index.size(), 2)

    def test_many_threads_at_once(self) -> None:
        """Parallel writers (gRPC threads) lose nothing."""

        def add_ten(worker: int) -> None:
            """Add ten pages of one thread.

            Args:
                worker (int): The thread's number.
            """
            for i in range(10):
                add_page(self.index, "http://s.test/%d/%d" % (worker, i), "common")

        threads = [threading.Thread(target=add_ten, args=(w,)) for w in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.index.size(), 40)
        self.assertEqual(len(self.index.search(["common"])), 40)


class IndexBatchAndReadTest(unittest.TestCase):
    """Batches are one transaction, a search can return just one page of results, and reads never wait for writes."""

    def setUp(self) -> None:
        """Open an index in a temporary folder."""
        self.directory = tempfile.TemporaryDirectory()
        self.index = Index(str(Path(self.directory.name) / "barrel.fs"))

    def tearDown(self) -> None:
        """Close the index and remove the folder."""
        self.index.close()
        self.directory.cleanup()

    def page(self, name: str, text: str = "common", links: Iterable[str] = ()) -> PageData:
        """Describe a page.

        Args:
            name (str): The last part of its URL.
            text (str): Its text.
            links (Iterable[str]): The URLs it links to.

        Returns:
            PageData: The page.
        """
        url = "http://s.test/" + name
        return {"url": url, "title": "t " + name, "snippet": "s " + name, "words": words(text), "links": list(links)}

    def test_batch_is_stored_and_committed_together(self) -> None:
        """add_pending_many keeps every page pending, commit_many makes them all searchable in one go."""
        pages = [self.page(name) for name in "abc"]
        self.assertEqual(self.index.add_pending_many(pages), 3)
        self.assertEqual(self.index.search(["common"]), [])
        self.assertTrue(self.index.commit_many([page["url"] for page in pages]))
        self.assertEqual(self.index.size(), 3)
        self.assertEqual(len(self.index.search(["common"])), 3)

    def test_batch_ignores_pages_already_there(self) -> None:
        """Repeating a batch changes nothing: both steps are idempotent."""
        pages = [self.page(name) for name in "ab"]
        self.index.add_pending_many(pages)
        self.assertEqual(self.index.add_pending_many(pages), 0)
        self.assertTrue(self.index.commit_many([page["url"] for page in pages]))
        self.assertTrue(self.index.commit_many([page["url"] for page in pages]))
        self.assertEqual(self.index.add_pending_many(pages), 0)
        self.assertEqual(self.index.size(), 2)

    def test_commit_of_a_batch_with_a_page_never_received_commits_nothing(self) -> None:
        """All or nothing: one missing page leaves the others pending and not searchable."""
        self.index.add_pending_many([self.page("a")])
        self.assertFalse(self.index.commit_many(["http://s.test/a", "http://s.test/never"]))
        self.assertEqual(self.index.size(), 0)
        self.assertTrue(self.index.commit_many(["http://s.test/a"]))
        self.assertEqual(self.index.size(), 1)

    def test_same_page_twice_in_a_batch_is_committed_once(self) -> None:
        """A repeated URL in one batch does not break the transaction."""
        self.index.add_pending_many([self.page("a")])
        self.assertTrue(self.index.commit_many(["http://s.test/a", "http://s.test/a"]))
        self.assertEqual(self.index.size(), 1)

    def test_search_returns_only_the_page_asked_for(self) -> None:
        """Offset and limit give a slice of the ranking (most inbound links first, ties by URL), the same as slicing all."""
        self.index.add_pending_many([self.page(name) for name in "abcdef"])
        self.index.commit_many(["http://s.test/" + name for name in "abcdef"])
        # c gets 3 inbound links, e gets 2, a gets 1
        add_page(self.index, "http://s.test/l1", "other", ["http://s.test/c", "http://s.test/e", "http://s.test/a"])
        add_page(self.index, "http://s.test/l2", "other", ["http://s.test/c", "http://s.test/e"])
        add_page(self.index, "http://s.test/l3", "other", ["http://s.test/c"])
        everything = urls(self.index.search(["common"]))
        self.assertEqual(everything, ["http://s.test/" + name for name in "ceabdf"])
        self.assertEqual(urls(self.index.search(["common"], 0, 2)), everything[0:2])
        self.assertEqual(urls(self.index.search(["common"], 2, 2)), everything[2:4])
        self.assertEqual(urls(self.index.search(["common"], 4, 10)), everything[4:])
        self.assertEqual(urls(self.index.search(["common"], 10, 10)), [])
        self.assertEqual(urls(self.index.search(["common"], 3, 0)), everything[3:])

    def test_search_with_several_terms_can_be_paged_too(self) -> None:
        """The limit applies to the pages with every term."""
        self.index.add_pending_many(
            [self.page("a", "ola mundo"), self.page("b", "ola apenas"), self.page("c", "mundo ola")]
        )
        self.index.commit_many(["http://s.test/" + name for name in "abc"])
        self.assertEqual(urls(self.index.search(["ola", "mundo"], 0, 1)), ["http://s.test/a"])
        self.assertEqual(urls(self.index.search(["ola", "mundo"], 1, 1)), ["http://s.test/c"])

    def test_searches_do_not_wait_for_a_write_in_progress(self) -> None:
        """With the write lock held (a commit running) a search, a size and a PeerSync read still answer at once."""
        add_page(self.index, "http://s.test/a", "common")
        answers: list[object] = []

        def read() -> None:
            """Read the index while the write lock is held."""
            answers.append(urls(self.index.search(["common"])))
            answers.append(self.index.size())
            answers.append(self.index.fingerprints()[0] >= 0)

        with self.index.lock:
            thread = threading.Thread(target=read)
            thread.start()
            thread.join(5)
            finished = not thread.is_alive()
        self.assertTrue(finished, "a read waited for the write lock")
        self.assertEqual(answers, [["http://s.test/a"], 1, True])

    def test_a_search_never_sees_half_a_batch(self) -> None:
        """While batches are being committed, every search sees a multiple of the batch size, never part of one."""
        failures = []
        stop = threading.Event()

        def writer() -> None:
            """Commit batches of 5 pages until told to stop."""
            for batch in range(20):
                pages = [self.page("%d-%d" % (batch, number)) for number in range(5)]
                self.index.add_pending_many(pages)
                self.index.commit_many([page["url"] for page in pages])
            stop.set()

        def reader() -> None:
            """Search until the writer is done, checking each answer."""
            while not stop.is_set():
                found = len(self.index.search(["common"]))
                if found % 5 != 0:
                    failures.append(found)

        threads = [threading.Thread(target=writer)] + [threading.Thread(target=reader) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(failures, [])
        self.assertEqual(len(self.index.search(["common"])), 100)


if __name__ == "__main__":
    unittest.main()
