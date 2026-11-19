"""Index: a barrel's inverted index, kept in a ZODB file so it survives a crash.

Layer 2 (barrel component). A page arrives in two steps (the reliable multicast of the Downloader workers):
add_pending stores it apart, not searchable; commit moves it into the index once every barrel of the pool has it.
Each step is one transaction, for one page or for a batch of them: either all of it (docs, words, inlinks) is on disk
or none of it is. A URL is the page's identity (each URL is crawled once), so a page already there is ignored: both
steps are safe to repeat.

The ZODB root holds eight OOBTrees:

- pending: url -> (title, snippet, words, links): acked, waiting for its commit, not searchable.
- docs: url -> the same tuple, for the searchable pages (words in order, kept whole to resend the page to a peer).
- index: word -> OOTreeSet of the urls that have it (the inverted index).
- inlinks: url -> OOTreeSet of the urls that link to it (the relevance of a result).
- groups: group number -> OOTreeSet of the committed urls in it (``hash64(url) % GROUPS``).
- group_prints: group number -> fingerprint of the group, the XOR of the hashes of its urls.
- search_counts: query -> how many times this barrel served it.
- search_totals: "seconds" -> the total time of its searches, "searches" -> how many (the statistics of the barrel,
  saved now and then by save_search_stats).

The groups and the fingerprints let two barrels find out what one lacks (PeerSync): equal fingerprints mean equal
groups, so only the groups that differ are compared url by url. Both are updated in the same transaction as the commit
that changes them.

Writes go through one connection behind a lock. Reads (searches, PeerSync) each open their own read-only connection:
ZODB gives it a consistent snapshot of the last commit, so a search never waits for a write nor sees half of one.
"""

import heapq
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import transaction
import ZODB
import ZODB.FileStorage
from BTrees.OOBTree import OOBTree, OOTreeSet, intersection

from services.barrel.types.page_data import PageData
from services.barrel.types.search_hit import SearchHit
from services.common.text.hash64 import hash64

#: Number of groups the committed urls are split into (and so of fingerprints a barrel offers its peers).
#: A stored page: title, snippet, words in order, links.
Doc = tuple[str, str, tuple[str, ...], tuple[str, ...]]

GROUPS = 256


class Index:
    """The index of one barrel. Thread-safe: writes one at a time on one connection, reads on connections of their own."""

    def __init__(self, path: str | Path, on_change: Callable[[], None] | None = None) -> None:
        """Open (or create) the barrel's file and pack it.

        Args:
            on_change (Callable[[], None] | None): Called, with the write lock held, after each transaction that made
                pages searchable (commit_many, add). It must be quick and never call the Index.
        """
        self.on_change = on_change
        self.lock = threading.Lock()
        self.db = ZODB.DB(ZODB.FileStorage.FileStorage(path))
        self.db.pack()  # drop the old object versions every commit leaves behind, or the file only grows
        self.tm = transaction.TransactionManager()
        root = self.db.open(self.tm).root()
        if "docs" not in root:
            root["docs"] = OOBTree()
            root["pending"] = OOBTree()
            root["index"] = OOBTree()
            root["inlinks"] = OOBTree()
        self.docs = root["docs"]
        self.committed = len(self.docs)  # once, at open; commit_many and add keep it up to date
        self.pending = root["pending"]
        self.index = root["index"]
        self.inlinks = root["inlinks"]
        build_groups = "groups" not in root
        if build_groups:
            root["groups"] = OOBTree()
            root["group_prints"] = OOBTree()
        self.groups = root["groups"]
        self.group_prints = root["group_prints"]
        if build_groups:
            # a new file, or one made before the groups existed: group the pages it already has
            for url in self.docs:
                self._register(url)
        if "search_counts" not in root:  # a file made before the barrel kept its search statistics
            root["search_counts"] = OOBTree()
            root["search_totals"] = OOBTree()
        self.search_counts = root["search_counts"]
        self.search_totals = root["search_totals"]
        self.tm.commit()

    @contextmanager
    def _reader(self) -> Iterator[Any]:
        """Open a read-only connection for one read, and close it after.

        Its view is the database as of the last commit when it was opened, so the read never sees half a write and
        never waits for one. ZODB keeps closed connections in a pool, with their caches, for the next read.
        """
        manager = transaction.TransactionManager()
        connection = self.db.open(manager)
        try:
            yield connection.root()
        finally:
            manager.abort()
            connection.close()

    def add_pending(self, url: str, title: str, snippet: str, words: list[str], links: list[str]) -> bool:
        """Store a page as pending (step 1), in one transaction.

        Returns:
            bool: False if it was already pending or committed (nothing changes), True if stored now.
        """
        page: PageData = {"url": url, "title": title, "snippet": snippet, "words": words, "links": links}
        return self.add_pending_many([page]) > 0

    def add_pending_many(self, pages: list[PageData]) -> int:
        """Store several pages as pending (step 1), all in one transaction.

        Returns:
            int: How many were stored now (the ones already pending or committed are ignored).
        """
        with self.lock:
            stored = 0
            try:
                for page in pages:
                    url = page["url"]
                    if url in self.docs or url in self.pending:
                        continue
                    # a tuple: replaced, never changed
                    self.pending[url] = (page["title"], page["snippet"], tuple(page["words"]), tuple(page["links"]))
                    stored += 1
                self.tm.commit()
            except Exception:
                self.tm.abort()
                raise
            return stored

    def commit(self, url: str) -> bool:
        """Make a pending page searchable (step 2), in one transaction.

        The page goes to docs, its URL into the set of each of its words in index, and into inlinks of each URL it
        links to.

        Returns:
            bool: True if it is committed now (or already was), False if this barrel never got it.
        """
        return self.commit_many([url])

    def commit_many(self, urls: list[str]) -> bool:
        """Make several pending pages searchable (step 2), all in one transaction.

        All or nothing: if this barrel never got one of the pages, nothing is committed.

        Returns:
            bool: True if every page is committed now (or already was), False if this barrel never got one of them.
        """
        with self.lock:
            for url in urls:
                if url not in self.docs and url not in self.pending:
                    return False
            try:
                stored = 0
                for url in urls:
                    if url in self.docs:
                        continue  # committed before, or earlier in this same batch
                    doc = self.pending[url]
                    del self.pending[url]
                    self._store(url, doc)
                    stored += 1
                self.tm.commit()
            except Exception:
                self.tm.abort()  # undo the half-made changes, in memory too
                raise
            self.committed += stored
            self._changed()
            return True

    def add(self, url: str, title: str, snippet: str, words: list[str], links: list[str]) -> bool:
        """Make a page searchable at once, in one transaction: one another barrel already committed (PeerSync).

        It skips the pending step: a page pending here (acked, but its commit never came) is promoted.

        Returns:
            bool: False if it was already committed (nothing changes), True if stored now.
        """
        with self.lock:
            if url in self.docs:
                return False
            try:
                if url in self.pending:
                    del self.pending[url]
                self._store(url, (title, snippet, tuple(words), tuple(links)))
                self.tm.commit()
            except Exception:
                self.tm.abort()
                raise
            self.committed += 1
            self._changed()
            return True

    def _changed(self) -> None:
        """Tell on_change (if any) that pages became searchable."""
        if self.on_change is not None:
            self.on_change()

    def _store(self, url: str, doc: Doc) -> None:
        """Make a page searchable: docs, index, inlinks and its group. Call with lock held, inside a transaction."""
        _, _, words, links = doc
        self.docs[url] = doc
        for word in set(words):
            self._add_to(self.index, word, url)
        for target in links:
            self._add_to(self.inlinks, target, url)
        self._register(url)

    def _register(self, url: str) -> None:
        """Put a committed URL in its group and in the group's fingerprint. Call with lock held, inside a transaction."""
        group = hash64(url) % GROUPS
        self._add_to(self.groups, group, url)
        self.group_prints[group] = self.group_prints.get(group, 0) ^ hash64(url)  # replaced: an int is not tracked

    def _add_to(self, tree: OOBTree, key: str | int, url: str) -> None:
        """Add a URL to the set of a key, creating the set the first time. Call with lock held, inside a transaction."""
        if key not in tree:
            tree[key] = OOTreeSet()
        tree[key].add(url)

    def search(self, terms: list[str], offset: int = 0, limit: int = 0) -> list[SearchHit]:
        """Find the pages of a search, most inbound links first.

        The inverted index gives the pages with every term, in any order and anywhere in the page. Only the pages
        asked for are returned, and only their title and snippet are read.

        Args:
            terms (list[str]): Lower-case words; a page must have all of them.
            limit (int): Most pages to return after the offset; 0 means all of them.

        Returns:
            list[dict]: {url, title, snippet} of each page asked for; ties in URL order.
        """
        with self._reader() as root:
            index = root["index"]
            docs = root["docs"]
            inlinks = root["inlinks"]
            found = None
            for term in terms:
                if term not in index:
                    return []
                if found is None:
                    found = index[term]
                else:
                    found = intersection(found, index[term])
            if found is None:
                return []
            ranked = []
            for url in found:
                ranked.append((-self._inlink_count(inlinks, url), url))  # most inlinks first, ties in URL order
            if limit > 0:
                best = heapq.nsmallest(offset + limit, ranked)  # no need to sort what is not returned
                wanted = best[offset:]
            else:
                ranked.sort()
                wanted = ranked[offset:]
            results: list[SearchHit] = []
            for _, url in wanted:
                title, snippet, _, _ = docs[url]
                results.append({"url": url, "title": title, "snippet": snippet})
            return results

    def _inlink_count(self, inlinks: OOBTree, url: str) -> int:
        """Count the pages linking to a URL."""
        if url in inlinks:
            return len(inlinks[url])
        return 0

    def inlinks_of(self, url: str) -> list[str]:
        """Return the pages linking to a URL.

        Returns:
            list[str]: The URLs of the committed pages that link to it.
        """
        with self._reader() as root:
            inlinks = root["inlinks"]
            if url in inlinks:
                return list(inlinks[url])
            return []

    def fingerprints(self) -> list[int]:
        """Return the fingerprint of each group of committed URLs.

        Returns:
            list[int]: GROUPS numbers, each the XOR of the 64-bit hashes of the group's URLs (0 for an empty group).
            Two barrels with the same URLs in a group have the same number there.
        """
        with self._reader() as root:
            group_prints = root["group_prints"]
            prints = []
            for group in range(GROUPS):
                prints.append(group_prints.get(group, 0))
            return prints

    def urls_in(self, group: int) -> list[str]:
        """Return the committed URLs of one group."""
        with self._reader() as root:
            groups = root["groups"]
            if group in groups:
                return list(groups[group])
            return []

    def missing(self, urls: list[str]) -> list[str]:
        """Return the URLs that are not committed here.

        A page that is only pending counts as missing: it is not searchable.
        """
        with self._reader() as root:
            docs = root["docs"]
            absent = []
            for url in urls:
                if url not in docs:
                    absent.append(url)
            return absent

    def pages(self, urls: list[str]) -> list[PageData]:
        """Return the committed pages among some URLs, whole.

        Returns:
            list[dict]: {url, title, snippet, words, links} of each one committed here (the others are skipped).
        """
        with self._reader() as root:
            docs = root["docs"]
            found: list[PageData] = []
            for url in urls:
                if url in docs:
                    title, snippet, words, links = docs[url]
                    found.append(
                        {"url": url, "title": title, "snippet": snippet, "words": list(words), "links": list(links)}
                    )
            return found

    def load_search_stats(self) -> tuple[dict[str, int], float, int]:
        """Read the search statistics saved by save_search_stats.

        Returns:
            tuple[dict[str, int], float, int]: The query counts, the total search time and the number of searches
            (empty and zero in a new file).
        """
        with self._reader() as root:
            counts = dict(root["search_counts"])
            totals = root["search_totals"]
            return counts, totals.get("seconds", 0.0), totals.get("searches", 0)

    def save_search_stats(self, counts: dict[str, int], seconds: float, searches: int) -> None:
        """Save the search statistics, in one transaction (what was saved before is replaced).

        Only the queries whose count changed are written.

        Args:
            counts (dict[str, int]): For each query, how many times it was served.
        """
        with self.lock:
            try:
                for query, count in counts.items():
                    if self.search_counts.get(query) != count:
                        self.search_counts[query] = count
                self.search_totals["seconds"] = seconds
                self.search_totals["searches"] = searches
                self.tm.commit()
            except BaseException:
                self.tm.abort()
                raise

    def close(self) -> None:
        """Close the database, after the write in progress (it holds the lock) has finished.

        Nothing may use the index afterwards.
        """
        with self.lock:
            self.db.close()

    def size(self) -> int:
        """Return how many pages are searchable.

        Returns:
            int: Number of committed pages (a counter: no tree is walked).
        """
        return self.committed
