"""Googol RMI Gateway (Pyro5): the only entry point for clients; stores no index data.

Built and served by main.py, which passes the barrel URIs and the in-process Downloaders.

Barrel contract (what the Gateway calls on each Index Storage Barrel):
    search(terms: list[str]) -> list[dict]   # {url, title, snippet}, already sorted by inbound links desc
    inlinks(url: str)        -> list[str]
    size()                   -> int          # index size, for the stats page
A restarted barrel can come back with Gateway.register_barrel(uri).
Client-suggested URLs are handed to a Downloader (add_urls); the URL queues live in the Downloaders.
"""
import random
import threading
import time
from collections import Counter
from urllib.parse import urlparse

import Pyro5.api
from Pyro5.errors import CommunicationError

PAGE_SIZE = 10


@Pyro5.api.expose
class Gateway:
    def __init__(self, barrels=(), downloaders=()):
        self.barrels = list(barrels)  # Pyro URIs of active barrels
        self.downloaders = list(downloaders)  # in-process Downloader objects
        self.lock = threading.Lock()
        self.searches = Counter()
        self.resp = {}  # barrel uri -> [total seconds, calls]

    def register_barrel(self, uri):
        with self.lock:
            if uri not in self.barrels:
                self.barrels.append(uri)

    def _drop(self, uri):
        # ponytail: dead barrels are forgotten; a restarted barrel must re-register
        with self.lock:
            if uri in self.barrels:
                self.barrels.remove(uri)

    def _call(self, method, *args):
        """Try the barrels starting at a random one; on a connection failure drop it and go on to the next."""
        with self.lock:
            uris = list(self.barrels)
        start = random.randrange(len(uris)) if uris else 0
        for i in range(len(uris)):
            uri = uris[(start + i) % len(uris)]
            t = time.perf_counter()
            try:
                with Pyro5.api.Proxy(uri) as barrel:  # proxies are per-thread, so one per call
                    result = getattr(barrel, method)(*args)
            except CommunicationError:
                self._drop(uri)
                continue
            with self.lock:
                tot = self.resp.setdefault(uri, [0.0, 0])
                tot[0] += time.perf_counter() - t
                tot[1] += 1
            return result
        raise RuntimeError("no active barrels")

    def search(self, query, page=0):
        """Pages of 10 results containing all terms, most linked-to first."""
        terms = query.lower().split()
        if not terms or page < 0:
            return []
        with self.lock:
            self.searches[" ".join(terms)] += 1
        return self._call("search", terms)[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    def inlinks(self, url):
        return self._call("inlinks", url)

    def index_url(self, url):
        """Client suggestion, handed to a Downloader. True if it was new."""
        if urlparse(url).scheme not in ("http", "https"):
            return False
        if not self.downloaders:
            raise RuntimeError("no downloaders")
        return random.choice(self.downloaders).add_urls([url]) == 1

    def stats(self):
        with self.lock:
            top = [q for q, _ in self.searches.most_common(10)]
            uris = list(self.barrels)
            avg = {u: t / n * 10 for u, (t, n) in self.resp.items()}  # deciseconds
        barrels = []
        for uri in uris:
            try:
                with Pyro5.api.Proxy(uri) as b:
                    barrels.append({"uri": uri, "size": b.size(), "avg_ds": round(avg.get(uri, 0), 1)})
            except CommunicationError:
                self._drop(uri)
        return {"top_searches": top, "barrels": barrels}
        # ponytail: pull-based; push on change needs client callbacks, add if the UI must update live
