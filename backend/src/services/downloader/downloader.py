"""Googol Downloader: the orchestrator of a pool of crawler workers (see worker.py).

Not a server: crawler.py builds Downloader(barrel_addresses, min_workers, max_workers, stuck_after, seen, barrel_timeout,
fetch_timeout, heartbeat, heartbeat_interval) objects. One Downloader = one orchestrator, so crawler.py starts as many
orchestrators as it wants by creating that many Downloaders, all sharing one Seen so no URL is crawled twice.

This file only wires pieces together, each one living in its own file:
    common/{flow,threads,heartbeat}/  LevelQueue, Backoff, Loop, WorkerPool + PoolWorker, Beat (know nothing about URLs or barrels)
    downloader/components/  UrlQueue (a LevelQueue of URLs), Publisher (sends to the barrels), web.py (download + parse),
                               CrawlWorker (what one worker does with one URL)
What is left here is the crawl policy: what a user's URL, a found link, a dead worker or a barrel failure mean.

Heartbeat: the orchestrator thread sends heartbeat(self, self.health()) (the Gateway's method) every
heartbeat_interval seconds, from its own loop, so a dead or hung orchestrator simply goes silent and the Gateway
stops using it and moves its queue. Sent with the Downloader's lock held, so heartbeat must not call back into it.

Queues: two per orchestrator, wrapped in a UrlQueue (thread-safe, callers take no lock). URLs a user asked for are
always taken before the links workers found in crawled pages; each kind is first come, first served.

Threads: one orchestrator thread owns the queues and hands each URL to a worker of the WorkerPool. The pool keeps at
least MIN workers alive, spawns more (up to MAX) while URLs are waiting and every worker is busy, and workers above
MIN end after sitting idle.

Recovery: the pool remembers the URL each worker is processing. If a worker dies or fails (an unexpected exception
ends its thread), the orchestrator notices within CHECK_EVERY seconds, puts that URL back on the queue it came from
(at the front, so it keeps its priority) and the pool starts a replacement. A URL that kills its worker MAX_ATTEMPTS
times is dropped. Dead links and unparsable pages are not failures: the worker just skips them.

Barrels down or erroring: not the worker's fault, so it never counts as an attempt. The worker puts the URL back
at the front of its queue and reports barrels_failed; the orchestrator pauses (Backoff: 1 s, 2 s, 4 s ...
BARREL_WAIT_MAX), then sends a single URL as a probe; the first page a barrel accepts (barrels_ok) ends the pause.

Crawl: recursive. A worker publishes a page to the barrels and puts every new link it found back on its
orchestrator's queue (add_urls), where the orchestrator hands it to a worker in turn.
"""

import threading
from urllib.parse import urldefrag, urlparse

from services.common.flow.backoff import Backoff
from services.common.heartbeat.beat import Beat
from services.common.threads.loop import Loop
from services.common.threads.worker_pool import WorkerPool
from services.downloader.components.publisher import Publisher
from services.downloader.components.seen import Seen
from services.downloader.components.url_queue import UrlQueue
from services.downloader.components.crawl_worker import CrawlWorker

CHECK_EVERY = 1  # seconds between the orchestrator's looks for dead workers when nothing else wakes it
MAX_ATTEMPTS = 3  # times a URL is tried when its worker keeps dying on it, then it is dropped
BARREL_WAIT_MAX = 30  # seconds: longest pause between tries while no barrel accepts pages


class Downloader:
    def __init__(
        self,
        barrels,
        min_workers=1,
        max_workers=8,
        stuck_after=60,
        seen=None,
        barrel_timeout=5,
        fetch_timeout=10,
        heartbeat=None,
        heartbeat_interval=5,
    ):
        self.publisher = Publisher(barrels, barrel_timeout)
        self.fetch_timeout = fetch_timeout  # seconds a web server may take to answer before the link counts as dead
        self.cond = threading.Condition()  # guards pool and backoff (and the queue, which locks it itself)
        self.urls = UrlQueue(self.cond)  # URLs a user asked for are always taken first
        self.seen = seen if seen is not None else Seen()  # pass the same Seen to every Downloader
        self.pool = WorkerPool(self.cond, self._new_worker, min_workers, max_workers, stuck_after, MAX_ATTEMPTS)
        self.backoff = Backoff(BARREL_WAIT_MAX)
        self.beat = Beat(heartbeat, heartbeat_interval)
        with self.cond:
            self.pool.top_up()
        self.orchestrator = Loop("orchestrator", self._dispatch)
        self.orchestrator.start()

    # --- API used by the Gateway (it receives the heartbeats, see __init__) ---

    def health(self):
        """Report on this orchestrator and each of its workers: the payload of every heartbeat."""
        pool = self.pool.report()
        with self.cond:
            queued = len(self.urls)
            barrels_wait = self.backoff.wait
        alive = self.orchestrator.is_alive()
        return {
            "healthy": alive and pool["healthy"],
            "orchestrator_alive": alive,
            "workers": pool["workers"],
            "queued": queued,
            "barrels_wait": barrels_wait,  # > 0: paused because no barrel accepts pages (not a downloader fault)
        }

    def drain(self):
        """Take out the (url, requested_by_user) pairs still waiting, so the Gateway can hand them to another orchestrator."""
        return self.urls.drain()

    def add_urls(self, urls, user=False):
        """Queue new http(s) URLs that no Downloader has accepted yet (user=True: asked for by a user, goes first).
        Returns how many were new."""
        # ponytail: a URL already in the found queue is not bumped up when a user asks for it afterwards
        new = []
        for u in urls:
            u = urldefrag(u)[0]  # "page#a" and "page" are the same page
            if urlparse(u).scheme in ("http", "https") and self.seen.add(u):
                new.append((u, user))
        self.requeue(new)
        return len(new)

    def requeue(self, items, front=False):
        """Queue (url, requested_by_user) pairs already accepted, so add_urls would refuse them: the Gateway's
        failover, and a worker returning a URL (front=True keeps its priority)."""
        for url, user in items:
            self.urls.put(url, user, front)  # wakes the orchestrator

    # --- API used by the Workers ---

    def barrels_failed(self):
        with self.cond:
            self.backoff.fail()

    def barrels_ok(self):
        with self.cond:
            if self.backoff.ok():
                self.cond.notify_all()  # the orchestrator can go back to full speed

    # --- orchestrator thread ---

    def _new_worker(self, pool):
        return CrawlWorker(pool, self)

    def _barrels_ready(self):  # call with self.cond held
        if self.backoff.wait == 0:
            return True
        # barrels are down: after the pause send ONE URL as a probe, not a burst
        return self.backoff.over() and self.pool.all_idle()

    def _dispatch(self):
        """One round: wait for a free worker AND a URL, then take the URL under the same lock: one that a user asks
        for while everyone is busy still goes before the found ones, nothing is held back waiting."""
        with self.cond:
            while True:
                for item in self.pool.recover():  # a dead worker's URL goes back to the front, keeping its priority
                    self.requeue([item], front=True)
                self.beat.send_if_due(self, self.health)
                if self.pool.available() and len(self.urls) > 0 and self._barrels_ready():
                    break
                self.cond.wait(timeout=min(CHECK_EVERY, self.beat.interval))
            self.pool.submit(self.urls.get())
        return True
