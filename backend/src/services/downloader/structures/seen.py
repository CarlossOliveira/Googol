"""Seen: the URLs already accepted, shared by every Downloader."""

import threading


class Seen:
    """Thread-safe set of URLs already accepted, shared by all Downloaders so no URL is crawled twice."""

    def __init__(self):
        self.lock = threading.Lock()
        self.urls = set()  # ponytail: unbounded in-memory dedupe, a Bloom filter if the crawl gets huge

    def add(self, url):
        """True if the URL was not there yet."""
        with self.lock:
            if url in self.urls:
                return False
            self.urls.add(url)
            return True
