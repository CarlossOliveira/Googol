"""Googol RMI Gateway (Pyro5): the only entry point for clients; stores no index data.

Built and served by main.py, which passes the barrel URIs and the in-process Downloaders.

Barrel contract (what the Gateway calls on each Index Storage Barrel):
    search(terms: list[str]) -> list[dict]   # {url, title, snippet}, already sorted by inbound links desc
    inlinks(url: str)        -> list[str]
    size()                   -> int          # index size, for the stats page
A restarted barrel can come back with Gateway.register_barrel(uri).
Client-suggested URLs are handed to a Downloader (add_urls); the URL queues live in the Downloaders.
A background thread health-checks every Downloader (orchestrator + its workers); index_url only routes to
healthy ones and the queue of an unhealthy/dead one is moved to the healthy ones (automatic failover).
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
    def __init__(self, barrels=(), downloaders=(), health_interval=5):
        self.barrels = list(barrels)  # Pyro URIs of active barrels
        self.downloaders = list(downloaders)  # in-process Downloader objects (one per orchestrator)
        self.lock = threading.Lock()
        self.searches = Counter()
        self.resp = {}  # barrel uri -> [total seconds, calls]
        self.healthy = []  # downloaders that passed the last health sweep: the only ones index_url routes to
        self.reports = []  # last health report of each downloader
        self._sweep()
        threading.Thread(target=self._watch, args=(health_interval,), name="health", daemon=True).start()

    def _watch(self, interval):
        while True:
            time.sleep(interval)
            self._sweep()

    def _sweep(self):
        """Health-check every orchestrator; stop routing to the unhealthy/dead ones and move their queued URLs."""
        reports = []
        for d in self.downloaders:
            try:
                reports.append(d.health())
            except Exception as e:  # a check that blows up counts as dead
                reports.append({"healthy": False, "error": repr(e)})
        healthy = [d for d, r in zip(self.downloaders, reports) if r["healthy"]]
        self.healthy, self.reports = healthy, reports
        if healthy:
            for d in self.downloaders:
                if d not in healthy:
                    try:
                        for item in d.drain():  # failover: its queue would otherwise sit there unprocessed
                            random.choice(healthy).requeue([item])  # already "seen": skips the dedupe, keeps the level
                    except Exception:
                        pass  # ponytail: URLs still queued in a broken orchestrator are lost if drain itself fails

    def health(self):
        """Wellness of the whole backend, as of the last sweep."""
        with self.lock:
            barrels = len(self.barrels)
        return {
            "healthy": barrels > 0 and bool(self.healthy),
            "barrels": barrels,
            "downloaders": self.reports,
        }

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
        return self._call("search", terms)[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    def inlinks(self, url):
        return self._call("inlinks", url)

    def index_url(self, url):
        """Client suggestion, handed to a Downloader. True if it was new."""
        if urlparse(url).scheme not in ("http", "https"):
            return False
        healthy = self.healthy  # snapshot; _sweep swaps in a new list
        if not healthy:
            raise RuntimeError("no healthy downloaders")
        return random.choice(healthy).add_urls([url], user=True) == 1  # user level: goes before crawled links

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
