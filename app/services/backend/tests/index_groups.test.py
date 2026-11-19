"""Tests of the groups and fingerprints of Index: what PeerSync compares between barrels, and Index.add."""

import tempfile
import unittest
from collections.abc import Iterable
from pathlib import Path

from services.barrel.components.index import GROUPS, Index
from services.common.text.hash64 import hash64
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


def group_of(url: str) -> int:
    """Return the group a URL belongs to.

    Args:
        url (str): The URL.

    Returns:
        int: Its group number.
    """
    return hash64(url) % GROUPS


class IndexGroupsTest(unittest.TestCase):
    """Fingerprints change exactly with the committed URLs, whatever order they came in."""

    def setUp(self) -> None:
        """Open an index in a temporary folder."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "barrel.fs")
        self.index = Index(self.path)

    def tearDown(self) -> None:
        """Close the index and remove the folder."""
        self.index.close()
        self.directory.cleanup()

    def test_empty_index_has_a_zero_fingerprint_in_every_group(self) -> None:
        """Nothing committed: GROUPS fingerprints, all zero."""
        self.assertEqual(self.index.fingerprints(), [0] * GROUPS)

    def test_commit_changes_only_the_fingerprint_of_its_group(self) -> None:
        """A committed URL changes the fingerprint of its own group, to the hash of the URL, and no other."""
        url = "http://s.test/a"
        add_page(self.index, url, "coimbra")
        prints = self.index.fingerprints()
        changed = []
        for group in range(GROUPS):
            if prints[group] != 0:
                changed.append(group)
        self.assertEqual(changed, [group_of(url)])
        self.assertEqual(prints[group_of(url)], hash64(url))

    def test_pending_page_changes_no_fingerprint(self) -> None:
        """A page that is only pending is not committed, so the fingerprints stay as they were."""
        self.index.add_pending("http://s.test/a", "t", "s", ["coimbra"], [])
        self.assertEqual(self.index.fingerprints(), [0] * GROUPS)

    def test_repeating_a_step_does_not_undo_the_fingerprint(self) -> None:
        """Committing or adding an already committed URL leaves its fingerprint alone (a second XOR would undo it)."""
        url = "http://s.test/a"
        add_page(self.index, url, "coimbra")
        before = self.index.fingerprints()
        self.assertTrue(self.index.commit(url))
        self.assertFalse(self.index.add(url, "t", "s", ["coimbra"], []))
        self.assertEqual(self.index.fingerprints(), before)

    def test_same_pages_in_another_order_give_the_same_fingerprints(self) -> None:
        """Two barrels with the same URLs agree, whatever order the pages arrived in."""
        other_directory = tempfile.TemporaryDirectory()
        other = Index(str(Path(other_directory.name) / "other.fs"))
        try:
            urls = ["http://s.test/a", "http://s.test/b", "http://s.test/c"]
            for url in urls:
                add_page(self.index, url, "coimbra")
            for url in reversed(urls):
                add_page(other, url, "coimbra")
            self.assertEqual(self.index.fingerprints(), other.fingerprints())
        finally:
            other.close()
            other_directory.cleanup()

    def test_urls_in_lists_the_urls_of_each_group(self) -> None:
        """Every committed URL is listed in its group, and in no other; a group nobody is in lists none."""
        urls = ["http://s.test/a", "http://s.test/b", "http://s.test/c"]
        used = []
        for url in urls:
            add_page(self.index, url, "coimbra")
            used.append(group_of(url))
        listed = []
        for group in range(GROUPS):
            for url in self.index.urls_in(group):
                self.assertEqual(group_of(url), group)
                listed.append(url)
            if group not in used:
                self.assertEqual(self.index.urls_in(group), [])
        self.assertEqual(sorted(listed), sorted(urls))

    def test_missing_counts_pending_and_unknown_urls(self) -> None:
        """A committed URL is not missing; a pending one is (not searchable); an unknown one is. Order is kept."""
        add_page(self.index, "http://s.test/done", "coimbra")
        self.index.add_pending("http://s.test/pending", "t", "s", ["coimbra"], [])
        asked = ["http://s.test/unknown", "http://s.test/done", "http://s.test/pending"]
        self.assertEqual(self.index.missing(asked), ["http://s.test/unknown", "http://s.test/pending"])

    def test_pages_returns_whole_committed_pages_only(self) -> None:
        """The page comes back with its words in order and its links; pending and unknown URLs are skipped."""
        add_page(self.index, "http://s.test/a", "uma pagina de coimbra", ["http://s.test/b"])
        self.index.add_pending("http://s.test/pending", "t", "s", ["coimbra"], [])
        found = self.index.pages(["http://s.test/a", "http://s.test/pending", "http://s.test/unknown"])
        self.assertEqual(
            found,
            [
                {
                    "url": "http://s.test/a",
                    "title": "title http://s.test/a",
                    "snippet": "snippet of http://s.test/a",
                    "words": ["uma", "pagina", "de", "coimbra"],
                    "links": ["http://s.test/b"],
                }
            ],
        )

    def test_add_makes_a_page_searchable_at_once(self) -> None:
        """Index.add (a page another barrel committed) goes straight into the index, inlinks and fingerprints."""
        self.assertTrue(self.index.add("http://s.test/a", "t", "s", ["coimbra"], ["http://s.test/b"]))
        self.assertEqual([r["url"] for r in self.index.search(["coimbra"])], ["http://s.test/a"])
        self.assertEqual(self.index.inlinks_of("http://s.test/b"), ["http://s.test/a"])
        self.assertEqual(self.index.size(), 1)
        self.assertNotEqual(self.index.fingerprints(), [0] * GROUPS)

    def test_add_promotes_a_pending_page(self) -> None:
        """A page acked here whose Commit never came is committed by add: no longer pending, searchable, once."""
        url = "http://s.test/a"
        self.index.add_pending(url, "t", "s", ["coimbra"], [])
        self.assertTrue(self.index.add(url, "t", "s", ["coimbra"], []))
        self.assertNotIn(url, self.index.pending)
        self.assertEqual(self.index.size(), 1)
        self.assertTrue(self.index.commit(url))  # a late Commit is still fine
        self.assertEqual(self.index.fingerprints()[group_of(url)], hash64(url))

    def test_file_made_before_groups_existed_is_grouped_on_open(self) -> None:
        """An index file without groups (from before PeerSync) gets them built from its pages, nothing lost."""
        urls = ["http://s.test/a", "http://s.test/b"]
        for url in urls:
            add_page(self.index, url, "coimbra")
        expected = self.index.fingerprints()
        root = self.index.docs._p_jar.root()
        del root["groups"]
        del root["group_prints"]
        self.index.tm.commit()
        self.index.close()
        self.index = Index(self.path)  # tearDown closes this one
        self.assertEqual(self.index.fingerprints(), expected)
        self.assertEqual(self.index.size(), 2)


if __name__ == "__main__":
    unittest.main()
