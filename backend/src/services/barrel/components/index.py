"""Index: a barrel's inverted index, kept in a ZODB file so it survives a crash.

Layer 2 (barrel component). A page arrives in two steps (the reliable multicast of the Downloader workers):
add_pending stores it apart, not searchable; commit moves it into the index once every barrel of the pool has it.
Each step is one transaction: either all of it (docs, words, inlinks) is on disk or none of it is. A URL is the page's
identity (each URL is crawled once), so a page already there is ignored: both steps are safe to repeat.

The ZODB root holds four OOBTrees:

- pending: url -> (title, snippet, words, links): acked, waiting for its commit, not searchable.
- docs: url -> the same tuple, for the searchable pages (words in order, kept whole for phrase searches).
- index: word -> OOTreeSet of the urls that have it (the inverted index).
- inlinks: url -> OOTreeSet of the urls that link to it (the relevance of a result).
"""

import threading

import transaction
import ZODB
import ZODB.FileStorage
from BTrees.OOBTree import OOBTree, OOTreeSet, intersection


class Index:
    """The index of one barrel. Thread-safe: one ZODB connection behind one lock.

    Attributes:
        lock (threading.Lock): Every operation holds it, so they run one at a time.
        db (ZODB.DB): The database in the barrel's file.
        tm (transaction.TransactionManager): The connection's transactions (explicit: the default one is per
            thread, and gRPC uses many).
        docs (BTrees.OOBTree.OOBTree): url -> (title, snippet, words, links) of the searchable pages.
        pending (BTrees.OOBTree.OOBTree): url -> the same tuple, acked but not committed.
        index (BTrees.OOBTree.OOBTree): word -> OOTreeSet of urls.
        inlinks (BTrees.OOBTree.OOBTree): url -> OOTreeSet of the urls linking to it.
    """

    def __init__(self, path):
        """Open (or create) the barrel's file and pack it.

        Args:
            path (str): The ZODB file, e.g. data/barrel-localhost-9101.fs.
        """
        # ponytail: one connection behind one lock, so operations run one at a time and ZODB never raises
        # ConflictError; a connection per thread (and retrying conflicts) if searches must run in parallel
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
            self.tm.commit()
        self.docs = root["docs"]
        self.pending = root["pending"]
        self.index = root["index"]
        self.inlinks = root["inlinks"]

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
        with self.lock:
            if url in self.docs or url in self.pending:
                return False
            try:
                self.pending[url] = (title, snippet, tuple(words), tuple(links))  # a tuple: replaced, never changed
                self.tm.commit()
            except Exception:
                self.tm.abort()
                raise
            return True

    def commit(self, url):
        """Make a pending page searchable (step 2), in one transaction.

        The page goes to docs, its URL into the set of each of its words in index, and into inlinks of each URL it
        links to.

        Args:
            url (str): The page's URL.

        Returns:
            bool: True if it is committed now (or already was), False if this barrel never got it.
        """
        with self.lock:
            if url in self.docs:
                return True
            if url not in self.pending:
                return False
            doc = self.pending[url]
            title, snippet, words, links = doc
            try:
                del self.pending[url]
                self.docs[url] = doc
                for word in set(words):
                    self._add_to(self.index, word, url)
                for target in links:
                    self._add_to(self.inlinks, target, url)
                self.tm.commit()
            except Exception:
                self.tm.abort()  # undo the half-made changes, in memory too
                raise
            return True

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

    def search(self, terms):
        """Find the pages of a search, most inbound links first.

        The inverted index gives the pages with every term; with more than one term, each of those is then checked
        for the terms side by side, in order (exact phrase).

        Args:
            terms (list[str]): Lower-case words, in query order (one term: pages with that word).

        Returns:
            list[dict]: {url, title, snippet} of each page found; ties in URL order.
        """
        with self.lock:
            found = None
            for term in terms:
                if term not in self.index:
                    return []
                if found is None:
                    found = self.index[term]
                else:
                    found = intersection(found, self.index[term])
            if found is None:
                return []
            phrase = tuple(terms)
            ranked = []
            for url in found:
                if len(phrase) > 1 and not self._has_phrase(self.docs[url][2], phrase):
                    continue
                ranked.append((-self._inlink_count(url), url))  # most inlinks first, ties in URL order
            ranked.sort()
            results = []
            for _, url in ranked:
                title, snippet, _, _ = self.docs[url]
                results.append({"url": url, "title": title, "snippet": snippet})
            return results

    def _has_phrase(self, words, phrase):
        """Tell whether a phrase appears in a page's words with nothing in between.

        Args:
            words (tuple[str, ...]): The page's words, in order.
            phrase (tuple[str, ...]): The words searched, in order.

        Returns:
            bool: True if phrase is a contiguous run of words.
        """
        size = len(phrase)
        start = 0
        while start + size <= len(words):
            if words[start] == phrase[0] and words[start : start + size] == phrase:
                return True
            start += 1
        return False

    def _inlink_count(self, url):
        """Count the pages linking to a URL. Call with lock held.

        Args:
            url (str): The URL.

        Returns:
            int: How many committed pages link to it.
        """
        if url in self.inlinks:
            return len(self.inlinks[url])
        return 0

    def inlinks_of(self, url):
        """Return the pages linking to a URL.

        Args:
            url (str): The URL (indexed or not).

        Returns:
            list[str]: The URLs of the committed pages that link to it.
        """
        with self.lock:
            if url in self.inlinks:
                return list(self.inlinks[url])
            return []

    def close(self):
        """Close the database, after the operation in progress (it holds the lock) has finished.

        Nothing may use the index afterwards.
        """
        with self.lock:
            self.db.close()

    def size(self):
        """Count the searchable pages.

        Returns:
            int: Number of committed pages.
        """
        with self.lock:
            return len(self.docs)
