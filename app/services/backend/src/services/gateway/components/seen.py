"""Seen: the URLs a Gateway accepted lately, so none is crawled twice in a row.

Layer 2 (gateway component). It is a FIFO with a ceiling: once ``max_size`` URLs are remembered, each new one makes
the oldest be forgotten. The Gateway asks a barrel about a URL it does not find here, so forgetting is cheap.
"""

import threading
from collections import OrderedDict
from collections.abc import Iterable


class Seen:
    """Thread-safe set of the last URLs queued by this Gateway, the oldest forgotten first."""

    def __init__(self, max_size: int = 0) -> None:
        """Start empty.

        Args:
            max_size (int): Most URLs remembered (the MAX_SEEN setting); 0 means no limit.
        """
        self.lock = threading.Lock()
        self.max_size = max_size
        # ponytail: first in, first out (a URL seen again keeps its place); an LRU would keep the busy ones longer
        self.urls: OrderedDict[str, None] = OrderedDict()

    def add(self, url: str) -> bool:
        """Remember a URL, unless it is already there.

        Returns:
            bool: True if it was new (and is now remembered).
        """
        with self.lock:
            if url in self.urls:
                return False
            self.urls[url] = None
            self._trim()
            return True

    def add_many(self, urls: Iterable[str]) -> list[str]:
        """Remember several URLs at once, taking the lock once; the ones already there are skipped.

        Returns:
            list[str]: The ones that were new (and are now remembered), in order, each once.
        """
        fresh: list[str] = []
        with self.lock:
            for url in urls:
                if url not in self.urls:
                    self.urls[url] = None
                    fresh.append(url)
            self._trim()
        return fresh

    def remove(self, url: str) -> None:
        """Forget a URL, so a later add accepts it again (it was not queued after all)."""
        with self.lock:
            self.urls.pop(url, None)

    def _trim(self) -> None:
        """Forget the oldest URLs while there are more than ``max_size``. Call with the lock held."""
        if self.max_size <= 0:
            return
        while len(self.urls) > self.max_size:
            self.urls.popitem(last=False)
