"""Seen: the URLs a Gateway already accepted, so none is crawled twice.

Layer 2 (gateway component).
"""

import threading


class Seen:
    """Thread-safe set of every URL ever queued by this Gateway.

    Attributes:
        lock (threading.Lock): Guards urls.
        urls (set[str]): The URLs.
    """

    def __init__(self):
        """Start empty."""
        self.lock = threading.Lock()
        self.urls = set()  # ponytail: unbounded in-memory dedupe, a Bloom filter if the crawl gets huge

    def add(self, url):
        """Remember a URL, unless it is already there.

        Args:
            url (str): The URL, already normalised (no fragment).

        Returns:
            bool: True if it was new (and is now remembered).
        """
        with self.lock:
            if url in self.urls:
                return False
            self.urls.add(url)
            return True

    def add_many(self, urls):
        """Remember several URLs at once, taking the lock once; the ones already there are skipped.

        Args:
            urls (Iterable[str]): The URLs, already normalised (no fragment).

        Returns:
            list[str]: The ones that were new (and are now remembered), in order, each once.
        """
        fresh = []
        with self.lock:
            for url in urls:
                if url not in self.urls:
                    self.urls.add(url)
                    fresh.append(url)
        return fresh

    def remove(self, url):
        """Forget a URL, so a later add accepts it again (it was not queued after all).

        Args:
            url (str): The URL, as it was added.
        """
        with self.lock:
            self.urls.discard(url)
