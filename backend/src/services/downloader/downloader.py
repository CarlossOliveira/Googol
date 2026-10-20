"""Googol Downloader: the orchestrator of a pool of crawler workers (see worker.py).

Not a server: crawler.py builds Downloader(barrel_addresses, min_workers, max_workers, stuck_after, seen, barrel_timeout,
fetch_timeout, heartbeat, heartbeat_interval) objects. One Downloader = one orchestrator, so crawler.py starts as many
orchestrators as it wants by creating that many Downloaders, all sharing one Seen so no URL is crawled twice.

Heartbeat: the orchestrator thread calls heartbeat(self, self.health()) (the Gateway's method) every
heartbeat_interval seconds, from its own loop, so a dead or hung orchestrator simply goes silent and the Gateway
stops using it and moves its queue. Called with the Downloader's lock held, so heartbeat must not call back into it.

Queues: two per orchestrator. requested_urls (URLs a user asked for) is always emptied before found_urls
(links workers found in crawled pages); each one is first come, first served.

Threads: one orchestrator thread owns the two queues and hands each URL to a Worker thread. It keeps at
least MIN workers alive, spawns more (up to MAX) while URLs are waiting and every worker is busy, and
workers above MIN end after sitting idle for IDLE seconds. What a worker does with a URL (download, parse,
publish to the barrels, give back the links it found) lives in worker.py.

Recovery: every Worker keeps the URL it is processing. If a worker dies or fails (an unexpected exception ends
its thread), the orchestrator notices within CHECK_EVERY seconds, puts that URL back on the queue it came from
(at the front, so it keeps its priority) and starts a replacement worker. A URL that kills its worker
MAX_ATTEMPTS times is dropped. Dead links and unparsable pages are not failures: the worker just skips them.

Barrels down or erroring: not the worker's fault, so it never counts as an attempt. The worker puts the URL back
at the front of its queue and reports barrels_failed; the orchestrator pauses (1 s, 2 s, 4 s ... BARREL_WAIT_MAX),
then sends a single URL as a probe; the first page a barrel accepts (barrels_ok) ends the pause. Nothing is lost.

Crawl: recursive. A worker publishes a page to the barrels and puts every new link it found back on its
orchestrator's queue (add_urls), where the orchestrator hands it to a worker in turn.
"""

import queue
import threading
import time
from collections import deque
from urllib.parse import urldefrag, urlparse

import grpc

from services.common.structures.beat import Beat
from services.downloader.structures.limits import Limits
from services.downloader.structures.pause import Pause
from services.downloader.structures.pool import Pool
from services.downloader.structures.seen import Seen
from services.downloader.worker import Worker
from stubs.proto import googol_pb2_grpc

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
        if not 0 <= min_workers <= max_workers or max_workers < 1:
            raise ValueError("need 0 <= min_workers <= max_workers and max_workers >= 1")
        # host:port -> BarrelStub (gRPC channels are thread-safe, so every worker shares them)
        self.barrels = {address: googol_pb2_grpc.BarrelStub(grpc.insecure_channel(address)) for address in barrels}
        self.limits = Limits(min_workers, max_workers, stuck_after, barrel_timeout, fetch_timeout)
        self.cond = threading.Condition()  # guards the two queues, pool and pause
        self.requested_urls = deque()  # URLs a user asked for: always taken first
        self.found_urls = deque()  # links found while crawling pages
        self.work = queue.Queue()  # orchestrator -> workers hand-off
        self.seen = seen if seen is not None else Seen()  # pass the same Seen to every Downloader
        self.pool = Pool()
        self.pause = Pause()
        self.beat = Beat(heartbeat, heartbeat_interval)
        with self.cond:
            for _ in range(min_workers):
                self._spawn()
        self.orchestrator = threading.Thread(target=self._orchestrate, name="orchestrator", daemon=True)
        self.orchestrator.start()

    # --- API used by the Gateway (it receives the heartbeats, see __init__) ---

    def health(self):
        """Report on this orchestrator and each of its workers: the payload of every heartbeat."""
        with self.cond:
            workers = [(w, w.busy_since) for w in self.pool.workers]
            queued = len(self.requested_urls) + len(self.found_urls)
            barrels_wait = self.pause.wait
        now = time.monotonic()
        states = []
        for worker, since in workers:
            if not worker.is_alive():
                states.append({"state": "dead"})
            elif since is None:
                states.append({"state": "idle"})
            else:
                busy = now - since
                states.append(
                    {"state": "stuck" if busy > self.limits.stuck_after else "busy", "busy_for": round(busy, 1)}
                )
        dead = sum(1 for w in states if w["state"] == "dead")
        stuck = sum(1 for w in states if w["state"] == "stuck")
        alive = self.orchestrator.is_alive()
        # Stuck workers only hurt once none is left and no new one can be spawned.
        no_capacity = len(states) >= self.limits.max_workers and stuck == len(states)
        return {
            "healthy": alive and dead == 0 and not no_capacity,
            "orchestrator_alive": alive,
            "workers": states,
            "queued": queued,
            "barrels_wait": barrels_wait,  # > 0: paused because no barrel accepts pages (not a downloader fault)
        }

    def drain(self):
        """Take out the (url, requested_by_user) pairs still waiting, so the Gateway can hand them to another orchestrator."""
        with self.cond:
            items = [(u, True) for u in self.requested_urls] + [(u, False) for u in self.found_urls]
            self.requested_urls.clear()
            self.found_urls.clear()
        return items

    def add_urls(self, urls, user=False):
        """Queue new http(s) URLs that no Downloader has accepted yet (user=True: asked for by a user, goes first).
        Returns how many were new."""
        # ponytail: a URL already in found_urls is not bumped up when a user asks for it afterwards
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
        with self.cond:
            for url, user in items:
                queue_ = self.requested_urls if user else self.found_urls
                if front:
                    queue_.appendleft(url)
                else:
                    queue_.append(url)
            self.cond.notify_all()  # wakes the orchestrator

    # --- API used by the Workers ---

    def job_started(self, worker, item):
        with self.cond:
            worker.busy_since = time.monotonic()  # what health() uses to spot a stuck worker
            worker.item = item  # if the worker dies, the orchestrator puts the URL back

    def job_done(self, worker):
        with self.cond:
            worker.busy_since = None
            self.pool.attempts.pop(worker.item[0], None)  # processed without dying
            worker.item = None
            self.pool.idle += 1
            self.cond.notify_all()

    def retire(self, worker):
        """An idle worker asks to end. True (and it is forgotten) if it is surplus and no pending URL needs it."""
        with self.cond:
            if self.pool.live > self.limits.min_workers and self.pool.idle:
                self.pool.live -= 1
                self.pool.idle -= 1
                self.pool.workers.remove(worker)
                self.cond.notify_all()
                return True
            return False

    def barrels_failed(self):
        with self.cond:
            now = time.monotonic()
            if now >= self.pause.retry_at:  # workers that were already in flight do not lengthen the pause again
                self.pause.wait = min(self.pause.wait * 2, BARREL_WAIT_MAX) if self.pause.wait else 1
                self.pause.retry_at = now + self.pause.wait

    def barrels_ok(self):
        with self.cond:
            if self.pause.wait:
                self.pause.wait = 0
                self.pause.retry_at = 0.0
                self.cond.notify_all()  # the orchestrator can go back to full speed

    # --- orchestrator thread ---

    def _spawn(self):  # call with self.cond held
        worker = Worker(self)
        self.pool.live += 1
        self.pool.idle += 1
        self.pool.workers.add(worker)
        worker.start()

    def _recover_dead_workers(self):  # call with self.cond held (it is re-entrant, so requeue can take it again)
        """A worker that died or failed leaves its URL in `item`: put it back on the queue it came from."""
        for worker in list(self.pool.workers):
            if worker.is_alive():
                continue
            if worker.busy_since is None:
                self.pool.idle -= 1  # it was counted as free
            self.pool.workers.remove(worker)
            self.pool.live -= 1
            item = worker.item
            if item is None:
                continue
            url, _ = item
            attempts = self.pool.attempts
            attempts[url] = attempts.get(url, 0) + 1
            if attempts[url] >= MAX_ATTEMPTS:
                print("giving up on", url, "after", MAX_ATTEMPTS, "attempts")
            else:
                self.requeue([item], front=True)
        while self.pool.live < self.limits.min_workers:
            self._spawn()

    def _orchestrate(self):
        while True:
            with self.cond:
                # Wait for a free worker AND a URL, then take the URL under the same lock: one that a user asks for
                # while everyone is busy still goes before the found ones, nothing is held back waiting.
                while True:
                    self._recover_dead_workers()
                    if self.beat.callback and time.monotonic() >= self.beat.next_at:
                        self.beat.callback(self, self.health())
                        self.beat.next_at = time.monotonic() + self.beat.interval
                    worker_available = self.pool.idle or self.pool.live < self.limits.max_workers
                    url_waiting = self.requested_urls or self.found_urls
                    if self.pause.wait == 0:
                        barrels_ready = True
                    else:  # barrels are down: after the pause send ONE URL as a probe, not a burst
                        barrels_ready = time.monotonic() >= self.pause.retry_at and self.pool.idle == self.pool.live
                    if worker_available and url_waiting and barrels_ready:
                        break
                    self.cond.wait(timeout=min(CHECK_EVERY, self.beat.interval))
                if self.requested_urls:
                    item = (self.requested_urls.popleft(), True)
                else:
                    item = (self.found_urls.popleft(), False)
                if not self.pool.idle:
                    self._spawn()
                self.pool.idle -= 1  # promise a worker to this URL
            self.work.put(item)
