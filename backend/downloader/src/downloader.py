"""Googol Downloader: crawls pages and pushes them to the barrels over RMI (Pyro5).

Not a server: main.py builds Downloader(barrel_uris, min_workers, max_workers, stuck_after, seen) objects and
hands them to the Gateway. One Downloader = one orchestrator, so main.py starts as many orchestrators as it
wants by creating that many Downloaders, all sharing one Seen so no URL is crawled twice.

Queues: two per orchestrator. requested_urls (URLs a user asked for) is always emptied before found_urls
(links workers found in crawled pages); each one is first come, first served.

Threads: one orchestrator thread owns the two queues and hands each URL to a worker thread. It keeps at
least MIN workers alive, spawns more (up to MAX) while URLs are waiting and every worker is busy, and
workers above MIN end after sitting idle for IDLE seconds.

Recovery: the orchestrator keeps, for every worker, the URL it is processing. If a worker dies or fails (an
unexpected exception ends its thread), the orchestrator notices within CHECK_EVERY seconds, puts that URL back on
the queue it came from (at the front, so it keeps its priority) and starts a replacement worker. A URL that kills
its worker MAX_ATTEMPTS times is dropped. Dead links and unparsable pages are not failures: they are just skipped.

Barrels down or erroring: not the worker's fault, so it never kills a worker and never counts as an attempt.
The URL goes back to the front of its queue and the orchestrator pauses (1 s, 2 s, 4 s ... BARREL_WAIT_MAX),
then sends a single URL as a probe; the first page a barrel accepts ends the pause. Nothing is lost meanwhile.

Crawl: recursive. A worker fetches a page, publishes it to the barrels and puts every new link it found
back on its orchestrator's queue (add_urls), where the orchestrator hands it to a worker in turn.

Barrel contract: index_page(page: dict) with {url, title, snippet, words, links}.
"""

import queue
import re
import threading
import time
from collections import deque
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen

import Pyro5.api
from bs4 import BeautifulSoup

IDLE = 5  # seconds an idle worker above min_workers lingers before ending
CHECK_EVERY = 1  # seconds between the orchestrator's looks for dead workers when nothing else wakes it
MAX_ATTEMPTS = 3  # times a URL is tried when its worker keeps dying on it, then it is dropped
BARREL_WAIT_MAX = 30  # seconds: longest pause between tries while no barrel accepts pages


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "Googol"}), timeout=10) as r:
        if "html" not in r.headers.get("Content-Type", ""):
            return None
        return r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")


def parse(url, html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    links = {urldefrag(urljoin(url, a["href"]))[0] for a in soup.select("a[href]")}
    me = urldefrag(url)[0]  # "#anchor" and home links resolve to the page itself; only links from OTHER pages count
    return {
        "url": url,
        "title": soup.title.string.strip() if soup.title and soup.title.string else url,
        "snippet": text[:200],
        "words": sorted(set(re.findall(r"\w+", text.lower()))),
        "links": sorted(l for l in links if l != me and urlparse(l).scheme in ("http", "https")),
    }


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


class Downloader:
    def __init__(self, barrels, min_workers=1, max_workers=8, stuck_after=60, seen=None):
        if not 0 <= min_workers <= max_workers or max_workers < 1:
            raise ValueError("need 0 <= min_workers <= max_workers and max_workers >= 1")
        self.barrels = list(barrels)  # Pyro URIs
        self.min_workers = min_workers
        self.max_workers = max_workers
        self.stuck_after = stuck_after  # seconds on one URL before a worker counts as stuck
        self.workers = {}  # worker thread -> monotonic time its current URL started, None when idle
        self.current = {}  # worker thread -> (url, requested_by_user) it is processing: re-queued if it dies
        self.attempts = {}  # url -> times a worker died on it
        self.cond = threading.Condition()  # guards the two queues, workers, current, attempts, live, idle
        self.requested_urls = deque()  # URLs a user asked for: always taken first
        self.found_urls = deque()  # links found while crawling pages
        self.work = queue.Queue()  # orchestrator -> workers hand-off
        self.seen = seen if seen is not None else Seen()  # pass the same Seen to every Downloader
        self.live = 0  # worker threads alive
        self.idle = 0  # workers free to take a URL (not already promised to one)
        self.barrels_wait = 0  # seconds to pause after the barrels failed (doubles each time), 0 = they are fine
        self.barrels_retry_at = 0.0  # monotonic time before which nothing is dispatched while the barrels are down
        with self.cond:
            for _ in range(min_workers):
                self._spawn()
        self.orchestrator = threading.Thread(target=self._orchestrate, name="orchestrator", daemon=True)
        self.orchestrator.start()

    def health(self):
        """Wellness check of this orchestrator and of each of its workers."""
        with self.cond:
            workers = dict(self.workers)
            queued = len(self.requested_urls) + len(self.found_urls)
            barrels_wait = self.barrels_wait
        now = time.monotonic()
        states = []
        for t, since in workers.items():
            if not t.is_alive():
                states.append({"state": "dead"})
            elif since is None:
                states.append({"state": "idle"})
            else:
                busy = now - since
                states.append({"state": "stuck" if busy > self.stuck_after else "busy", "busy_for": round(busy, 1)})
        dead = sum(1 for w in states if w["state"] == "dead")
        stuck = sum(1 for w in states if w["state"] == "stuck")
        alive = self.orchestrator.is_alive()
        # Stuck workers only hurt once none is left and no new one can be spawned.
        no_capacity = len(states) >= self.max_workers and stuck == len(states)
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
        self._enqueue(new)
        return len(new)

    def requeue(self, items):
        """Queue (url, requested_by_user) pairs already accepted, so add_urls would refuse them: the Gateway's failover."""
        self._enqueue(items)

    def _enqueue(self, items, front=False):
        with self.cond:
            for url, user in items:
                queue_ = self.requested_urls if user else self.found_urls
                if front:
                    queue_.appendleft(url)
                else:
                    queue_.append(url)
            self.cond.notify_all()  # wakes the orchestrator

    def _spawn(self):  # call with self.cond held
        self.live += 1
        self.idle += 1
        t = threading.Thread(target=self._worker, name="worker", daemon=True)
        self.workers[t] = None
        t.start()

    def _recover_dead_workers(self):  # call with self.cond held (it is re-entrant, so _enqueue can take it again)
        """A worker that died or failed leaves its URL in `current`: put it back on the queue it came from."""
        for worker in list(self.workers):
            if worker.is_alive():
                continue
            if self.workers[worker] is None:
                self.idle -= 1  # it was counted as free
            del self.workers[worker]
            self.live -= 1
            item = self.current.pop(worker, None)
            if item is None:
                continue
            url, _ = item
            self.attempts[url] = self.attempts.get(url, 0) + 1
            if self.attempts[url] >= MAX_ATTEMPTS:
                print("giving up on", url, "after", MAX_ATTEMPTS, "attempts")
            else:
                self._enqueue([item], front=True)
        while self.live < self.min_workers:
            self._spawn()

    def _orchestrate(self):
        while True:
            with self.cond:
                # Wait for a free worker AND a URL, then take the URL under the same lock: one that a user asks for
                # while everyone is busy still goes before the found ones, nothing is held back waiting.
                while True:
                    self._recover_dead_workers()
                    worker_available = self.idle or self.live < self.max_workers
                    url_waiting = self.requested_urls or self.found_urls
                    if self.barrels_wait == 0:
                        barrels_ready = True
                    else:  # barrels are down: after the pause send ONE URL as a probe, not a burst
                        barrels_ready = time.monotonic() >= self.barrels_retry_at and self.idle == self.live
                    if worker_available and url_waiting and barrels_ready:
                        break
                    self.cond.wait(timeout=CHECK_EVERY)
                if self.requested_urls:
                    item = (self.requested_urls.popleft(), True)
                else:
                    item = (self.found_urls.popleft(), False)
                if not self.idle:
                    self._spawn()
                self.idle -= 1  # promise a worker to this URL
            self.work.put(item)

    def _worker(self):
        me = threading.current_thread()
        while True:
            try:
                item = self.work.get(timeout=IDLE)
            except queue.Empty:
                with self.cond:
                    if self.live > self.min_workers and self.idle:  # surplus, and not needed by a pending URL
                        self.live -= 1
                        self.idle -= 1
                        del self.workers[me]
                        self.cond.notify_all()
                        return
                continue
            with self.cond:
                self.workers[me] = time.monotonic()  # busy: what health() uses to spot a stuck worker
                self.current[me] = item  # if this thread dies, the orchestrator puts the URL back
            self._crawl(item)
            with self.cond:
                self.workers[me] = None
                del self.current[me]
                self.attempts.pop(item[0], None)  # processed without dying
                self.idle += 1
                self.cond.notify_all()

    def _crawl(self, item):
        url, _ = item
        try:
            html = self._fetch(url)
            if html is None:
                return
            page = parse(url, html)
        except Exception as e:  # dead link, bad HTML...: skip it, the worker must survive
            print("skip", url, e)
            return
        if self._publish(page) == 0:
            # The barrels are the problem, not this URL or this worker: put it back (own queue, front, so it keeps
            # its priority) without counting an attempt, free the worker, and pause before the next try.
            self._barrels_failed()
            self._enqueue([item], front=True)
            return
        self._barrels_ok()
        self.add_urls(page["links"])

    def _barrels_failed(self):
        with self.cond:
            now = time.monotonic()
            if now >= self.barrels_retry_at:  # workers that were already in flight do not lengthen the pause again
                self.barrels_wait = min(self.barrels_wait * 2, BARREL_WAIT_MAX) if self.barrels_wait else 1
                self.barrels_retry_at = now + self.barrels_wait

    def _barrels_ok(self):
        with self.cond:
            if self.barrels_wait:
                self.barrels_wait = 0
                self.barrels_retry_at = 0.0
                self.cond.notify_all()  # the orchestrator can go back to full speed

    def _fetch(self, url):
        return fetch(url)

    def _publish(self, page):
        """Send the page to every barrel; returns how many accepted it."""
        # ponytail: plain one-to-many, replicas diverge if only some barrels are up; replace with reliable multicast
        ok = 0
        for uri in self.barrels:
            try:
                with Pyro5.api.Proxy(uri) as b:
                    b.index_page(page)
                ok += 1
            except Exception as e:  # unreachable OR answered with an error: either way the barrel's problem, not ours
                print("barrel", uri, "failed:", repr(e))
        return ok
