"""Tests of Index: the Barrel's persistent inverted index (search, ranking by inbound links, two-step storage)."""

import tempfile
import threading
import unittest
from pathlib import Path


from services.barrel.components.index import Index
from services.common.text.words import words


def add_page(index, url, text, links=()):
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


def urls(results):
    """Return the URLs of search results.

    Args:
        results (list[dict]): What Index.search returned.

    Returns:
        list[str]: Their URLs, in order.
    """
    return [r["url"] for r in results]


class IndexTest(unittest.TestCase):
    """Index stores pages in two steps and searches them."""

    def setUp(self):
        """Open an index in a temporary folder."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "barrel.fs")
        self.index = Index(self.path)

    def tearDown(self):
        """Close the index and remove the folder."""
        self.index.close()
        self.directory.cleanup()

    # --- two steps (reliable multicast on the Barrel side) ---

    def test_pending_page_is_not_searchable(self):
        """A page acked but not committed does not appear in searches nor in the size."""
        self.index.add_pending("http://s.test/a", "t", "s", ["coimbra"], [])
        self.assertEqual(self.index.search(["coimbra"]), [])
        self.assertEqual(self.index.size(), 0)

    def test_committed_page_is_searchable(self):
        """After commit the page is found, with its title and snippet."""
        add_page(self.index, "http://s.test/a", "universidade de coimbra")
        self.assertEqual(
            self.index.search(["coimbra"]),
            [{"url": "http://s.test/a", "title": "title http://s.test/a", "snippet": "snippet of http://s.test/a"}],
        )
        self.assertEqual(self.index.size(), 1)

    def test_commit_of_unknown_page(self):
        """A Barrel that never received the page cannot commit it."""
        self.assertFalse(self.index.commit("http://s.test/never"))

    def test_both_steps_are_idempotent(self):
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

    def test_pending_links_do_not_count_as_inlinks(self):
        """Inbound links count only from committed pages."""
        add_page(self.index, "http://s.test/target", "t")
        self.index.add_pending("http://s.test/linker", "t", "s", ["x"], ["http://s.test/target"])
        self.assertEqual(self.index.inlinks_of("http://s.test/target"), [])
        self.index.commit("http://s.test/linker")
        self.assertEqual(self.index.inlinks_of("http://s.test/target"), ["http://s.test/linker"])

    # --- search ---

    def test_inverted_index_finds_every_page_with_the_word(self):
        """One word gives all the pages that have it, and only those."""
        add_page(self.index, "http://s.test/a", "universidade de coimbra")
        add_page(self.index, "http://s.test/b", "coimbra e porto")
        add_page(self.index, "http://s.test/c", "lisboa")
        self.assertEqual(urls(self.index.search(["coimbra"])), ["http://s.test/a", "http://s.test/b"])
        self.assertEqual(urls(self.index.search(["lisboa"])), ["http://s.test/c"])

    def test_unknown_word_and_empty_terms(self):
        """A word nobody has, or no words at all, gives nothing."""
        add_page(self.index, "http://s.test/a", "coimbra")
        self.assertEqual(self.index.search(["porto"]), [])
        self.assertEqual(self.index.search(["coimbra", "porto"]), [])
        self.assertEqual(self.index.search([]), [])

    def test_a_page_with_a_repeated_word_appears_once(self):
        """Repeats inside a page do not repeat the result."""
        add_page(self.index, "http://s.test/a", "x x x")
        self.assertEqual(urls(self.index.search(["x"])), ["http://s.test/a"])

    def test_several_terms_must_all_be_in_the_page_as_a_phrase(self):
        """Several terms are an exact phrase: side by side and in order."""
        add_page(self.index, "http://s.test/a", "ola mundo cruel")
        add_page(self.index, "http://s.test/b", "ola cruel mundo")
        add_page(self.index, "http://s.test/c", "mundo ola")
        self.assertEqual(urls(self.index.search(["ola", "mundo"])), ["http://s.test/a"])
        self.assertEqual(urls(self.index.search(["mundo", "ola"])), ["http://s.test/c"])
        self.assertEqual(urls(self.index.search(["ola", "mundo", "cruel"])), ["http://s.test/a"])
        self.assertEqual(urls(self.index.search(["ola"])), ["http://s.test/a", "http://s.test/b", "http://s.test/c"])

    def test_phrase_with_repeated_words(self):
        """A phrase is found even when its words also appear elsewhere in the page."""
        add_page(self.index, "http://s.test/a", "a a b a")
        self.assertEqual(urls(self.index.search(["a", "b"])), ["http://s.test/a"])
        self.assertEqual(urls(self.index.search(["b", "b"])), [])

    # --- ranking and inlinks ---

    def test_results_are_ordered_by_inbound_links(self):
        """The page with more links from other pages comes first; ties are in URL order."""
        add_page(self.index, "http://s.test/p1", "w")
        add_page(self.index, "http://s.test/p2", "w")
        add_page(self.index, "http://s.test/p3", "w")
        add_page(self.index, "http://s.test/l1", "x", ["http://s.test/p2", "http://s.test/p3"])
        add_page(self.index, "http://s.test/l2", "y", ["http://s.test/p2"])
        self.assertEqual(urls(self.index.search(["w"])), ["http://s.test/p2", "http://s.test/p3", "http://s.test/p1"])

    def test_inlinks_of_a_page(self):
        """Every known page that links to a URL is listed, indexed or not."""
        add_page(self.index, "http://s.test/l1", "x", ["http://s.test/t", "http://far.test/"])
        add_page(self.index, "http://s.test/l2", "y", ["http://s.test/t"])
        self.assertEqual(self.index.inlinks_of("http://s.test/t"), ["http://s.test/l1", "http://s.test/l2"])
        self.assertEqual(self.index.inlinks_of("http://far.test/"), ["http://s.test/l1"])
        self.assertEqual(self.index.inlinks_of("http://s.test/nobody"), [])

    # --- persistence and concurrency ---

    def test_index_survives_a_restart(self):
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

    def test_many_threads_at_once(self):
        """Parallel writers (gRPC threads) lose nothing."""

        def add_ten(worker):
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


if __name__ == "__main__":
    unittest.main()
