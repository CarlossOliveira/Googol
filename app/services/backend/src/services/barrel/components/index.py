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
from contextlib import contextmanager

import transaction
import ZODB
import ZODB.FileStorage
from BTrees.OOBTree import OOBTree, OOTreeSet, intersection

from services.common.text.hash64 import hash64

#: Number of groups the committed urls are split into (and so of fingerprints a barrel offers its peers).
GROUPS = 256


class Index:
    """The index of one barrel. Thread-safe: writes one at a time on one connection, reads on connections of their own.

    Attributes:
        on_change (Callable[[], None] | None): Told when pages become searchable (the size changed).
        committed (int): How many pages are searchable (len of docs), kept by the writes so size() is O(1).
        lock (threading.Lock): Every write (add_pending, commit, add, close) holds it, so they run one at a time.
            Reads do not take it.
        db (ZODB.DB): The database in the barrel's file.
        tm (transaction.TransactionManager): The write connection's transactions (explicit: the default one is per
            thread, and gRPC uses many).
        docs (BTrees.OOBTree.OOBTree): url -> (title, snippet, words, links) of the searchable pages (write connection).
        pending (BTrees.OOBTree.OOBTree): url -> the same tuple, acked but not committed (write connection).
        index (BTrees.OOBTree.OOBTree): word -> OOTreeSet of urls (write connection).
        inlinks (BTrees.OOBTree.OOBTree): url -> OOTreeSet of the urls linking to it (write connection).
        groups (BTrees.OOBTree.OOBTree): group number -> OOTreeSet of the committed urls in it (write connection).
        group_prints (BTrees.OOBTree.OOBTree): group number -> fingerprint (XOR of the 64-bit hashes of its urls)
            (write connection).
        search_counts (BTrees.OOBTree.OOBTree): query -> how many times it was served (write connection).
        search_totals (BTrees.OOBTree.OOBTree): "seconds" and "searches" of the searches served (write connection).
    """

    def __init__(self, path, on_change=None):
        """Open (or create) the barrel's file and pack it.

        Args:
            path (str): The ZODB file, e.g. data/barrel-localhost-9101.fs.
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
    def _reader(self):
        """Open a read-only connection for one read, and close it after.

        Its view is the database as of the last commit when it was opened, so the read never sees half a write and
        never waits for one. ZODB keeps closed connections in a pool, with their caches, for the next read.

        Yields:
            ZODB.Connection.Connection root: The root mapping of that connection (docs, index, inlinks...).
        """
        manager = transaction.TransactionManager()
        connection = self.db.open(manager)
        try:
            yield connection.root()
        finally:
            manager.abort()
            connection.close()

    def add_pending(self, url, title, snippet, words, links):
        """Store a page as pending (step 1), in one transaction.

        Args:
            url (str): The page's URL (its identity).
            title (str): Its title.
            snippet (str): Its short quote.
            words (list[str]): Its words in order, repeats included.
            links (list[str]): The URLs it links to.

        Returns:
            bool: False if it was already pending or committed (nothing changes), True if stored now.
        """
        page = {"url": url, "title": title, "snippet": snippet, "words": words, "links": links}
        return self.add_pending_many([page]) > 0

    def add_pending_many(self, pages):
        """Store several pages as pending (step 1), all in one transaction.

        Args:
            pages (list[dict]): {url, title, snippet, words, links} of each page.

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

    def commit(self, url):
        """Make a pending page searchable (step 2), in one transaction.

        The page goes to docs, its URL into the set of each of its words in index, and into inlinks of each URL it
        links to.

        Args:
            url (str): The page's URL.

        Returns:
            bool: True if it is committed now (or already was), False if this barrel never got it.
        """
        return self.commit_many([url])

    def commit_many(self, urls):
        """Make several pending pages searchable (step 2), all in one transaction.

        All or nothing: if this barrel never got one of the pages, nothing is committed.

        Args:
            urls (list[str]): The pages' URLs.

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

    def add(self, url, title, snippet, words, links):
        """Make a page searchable at once, in one transaction: one another barrel already committed (PeerSync).

        It skips the pending step: a page pending here (acked, but its commit never came) is promoted.

        Args:
            url (str): The page's URL (its identity).
            title (str): Its title.
            snippet (str): Its short quote.
            words (list[str]): Its words in order, repeats included.
            links (list[str]): The URLs it links to.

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

    def _changed(self):
        """Tell on_change (if any) that pages became searchable."""
        if self.on_change is not None:
            self.on_change()

    def _store(self, url, doc):
        """Make a page searchable: docs, index, inlinks and its group. Call with lock held, inside a transaction.

        Args:
            url (str): The page's URL.
            doc (tuple): (title, snippet, words, links), words and links as tuples.
        """
        _, _, words, links = doc
        self.docs[url] = doc
        for word in set(words):
            self._add_to(self.index, word, url)
        for target in links:
            self._add_to(self.inlinks, target, url)
        self._register(url)

    def _register(self, url):
        """Put a committed URL in its group and in the group's fingerprint. Call with lock held, inside a transaction.

        Args:
            url (str): The committed page's URL, not yet in its group (a second XOR would undo the first).
        """
        group = hash64(url) % GROUPS
        self._add_to(self.groups, group, url)
        self.group_prints[group] = self.group_prints.get(group, 0) ^ hash64(url)  # replaced: an int is not tracked

    def _add_to(self, tree, key, url):
        """Add a URL to the set of a key, creating the set the first time. Call with lock held, inside a transaction.

        Args:
            tree (BTrees.OOBTree.OOBTree): index or inlinks.
            key (str): A word, or a linked URL.
            url (str): The page's URL.
        """
        if key not in tree:
            tree[key] = OOTreeSet()
        tree[key].add(url)

    def search(self, terms, offset=0, limit=0):
        """Find the pages of a search, most inbound links first.

        The inverted index gives the pages with every term, in any order and anywhere in the page. Only the pages
        asked for are returned, and only their title and snippet are read.

        Args:
            terms (list[str]): Lower-case words; a page must have all of them.
            offset (int): How many of the best pages to skip.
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
            results = []
            for _, url in wanted:
                title, snippet, _, _ = docs[url]
                results.append({"url": url, "title": title, "snippet": snippet})
            return results

    def _inlink_count(self, inlinks, url):
        """Count the pages linking to a URL.

        Args:
            inlinks (BTrees.OOBTree.OOBTree): The inlinks tree of the connection being read.
            url (str): The URL.

        Returns:
            int: How many committed pages link to it.
        """
        if url in inlinks:
            return len(inlinks[url])
        return 0

    def inlinks_of(self, url):
        """Return the pages linking to a URL.

        Args:
            url (str): The URL (indexed or not).

        Returns:
            list[str]: The URLs of the committed pages that link to it.
        """
        with self._reader() as root:
            inlinks = root["inlinks"]
            if url in inlinks:
                return list(inlinks[url])
            return []

    def fingerprints(self):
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

    def urls_in(self, group):
        """Return the committed URLs of one group.

        Args:
            group (int): The group number, 0 to GROUPS - 1.

        Returns:
            list[str]: Its URLs (none for an empty group).
        """
        with self._reader() as root:
            groups = root["groups"]
            if group in groups:
                return list(groups[group])
            return []

    def missing(self, urls):
        """Return the URLs that are not committed here.

        A page that is only pending counts as missing: it is not searchable.

        Args:
            urls (list[str]): URLs another barrel has committed.

        Returns:
            list[str]: Those not in docs, in the same order.
        """
        with self._reader() as root:
            docs = root["docs"]
            absent = []
            for url in urls:
                if url not in docs:
                    absent.append(url)
            return absent

    def pages(self, urls):
        """Return the committed pages among some URLs, whole.

        Args:
            urls (list[str]): The URLs asked for.

        Returns:
            list[dict]: {url, title, snippet, words, links} of each one committed here (the others are skipped).
        """
        with self._reader() as root:
            docs = root["docs"]
            found = []
            for url in urls:
                if url in docs:
                    title, snippet, words, links = docs[url]
                    found.append(
                        {"url": url, "title": title, "snippet": snippet, "words": list(words), "links": list(links)}
                    )
            return found

    def load_search_stats(self):
        """Read the search statistics saved by save_search_stats.

        Returns:
            tuple[dict[str, int], float, int]: The query counts, the total search time and the number of searches
            (empty and zero in a new file).
        """
        with self._reader() as root:
            counts = dict(root["search_counts"])
            totals = root["search_totals"]
            return counts, totals.get("seconds", 0.0), totals.get("searches", 0)

    def save_search_stats(self, counts, seconds, searches):
        """Save the search statistics, in one transaction (what was saved before is replaced).

        Only the queries whose count changed are written.

        Args:
            counts (dict[str, int]): For each query, how many times it was served.
            seconds (float): Total time of the searches.
            searches (int): How many searches that is.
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

    def close(self):
        """Close the database, after the write in progress (it holds the lock) has finished.

        Nothing may use the index afterwards.
        """
        with self.lock:
            self.db.close()

    def size(self):
        """Return how many pages are searchable.

        Returns:
            int: Number of committed pages (a counter: no tree is walked).
        """
        return self.committed
