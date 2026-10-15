"""Googol Downloader: crawls pages and pushes them to the barrels over RMI (Pyro5).

Not a server: main.py builds Downloader(barrel_uris, min_workers, max_workers) objects and hands them
to the Gateway. One Downloader = one orchestrator, so main.py starts as many orchestrators as it wants
by creating that many Downloaders.

Threads: one orchestrator thread owns the URL queue and hands each URL to a worker thread. It keeps at
least MIN workers alive, spawns more (up to MAX) while URLs are waiting and every worker is busy, and
workers above MIN end after sitting idle for IDLE seconds.

Barrel contract: index_page(page: dict) with {url, title, snippet, words, links}.
"""
import queue
import re
import threading
import time
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen

import Pyro5.api
from bs4 import BeautifulSoup
from Pyro5.errors import CommunicationError

IDLE = 5  # seconds an idle worker above min_workers lingers before ending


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
    return {
        "url": url,
        "title": soup.title.string.strip() if soup.title and soup.title.string else url,
        "snippet": text[:200],
        "words": sorted(set(re.findall(r"\w+", text.lower()))),
        "links": sorted(l for l in links if urlparse(l).scheme in ("http", "https")),
    }


class Downloader:
    def __init__(self, barrels, min_workers=1, max_workers=8):
        if not 0 <= min_workers <= max_workers or max_workers < 1:
            raise ValueError("need 0 <= min_workers <= max_workers and max_workers >= 1")
        self.barrels = list(barrels)  # Pyro URIs
        self.min_workers = min_workers
        self.max_workers = max_workers
        self.cond = threading.Condition()  # guards seen, live, idle
        self.urls = queue.Queue()  # this orchestrator's URL queue
        self.work = queue.Queue()  # orchestrator -> workers hand-off
        self.seen = set()  # ponytail: unbounded in-memory dedupe, and per Downloader: two Downloaders may crawl the same URL
        self.live = 0  # worker threads alive
        self.idle = 0  # workers free to take a URL (not already promised to one)
        with self.cond:
            for _ in range(min_workers):
                self._spawn()
        threading.Thread(target=self._orchestrate, daemon=True).start()

    def add_urls(self, urls):
        """Queue new http(s) URLs. Returns how many were new."""
        added = 0
        for u in urls:
            if urlparse(u).scheme not in ("http", "https"):
                continue
            with self.cond:
                if u in self.seen:
                    continue
                self.seen.add(u)
            self.urls.put(u)
            added += 1
        return added

    def _spawn(self):  # call with self.cond held
        self.live += 1
        self.idle += 1
        threading.Thread(target=self._worker, name="worker", daemon=True).start()

    def _orchestrate(self):
        while True:
            url = self.urls.get()
            with self.cond:
                self.cond.wait_for(lambda: self.idle or self.live < self.max_workers)  # all busy at max: URLs wait
                if not self.idle:
                    self._spawn()
                self.idle -= 1  # promise a worker to this URL
            self.work.put(url)

    def _worker(self):
        while True:
            try:
                url = self.work.get(timeout=IDLE)
            except queue.Empty:
                with self.cond:
                    if self.live > self.min_workers and self.idle:  # surplus, and not needed by a pending URL
                        self.live -= 1
                        self.idle -= 1
                        self.cond.notify_all()
                        return
                continue
            self._crawl(url)
            with self.cond:
                self.idle += 1
                self.cond.notify_all()

    def _crawl(self, url):
        try:
            html = self._fetch(url)
            if html is None:
                return
            page = parse(url, html)
        except Exception as e:  # dead link, bad HTML...: skip it, the worker must survive
            print("skip", url, e)
            return
        if not self._publish(page):  # no barrel reachable: retry, an accepted URL must not be lost
            time.sleep(1)
            self.urls.put(url)
            return
        self.add_urls(page["links"])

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
            except CommunicationError:
                pass
        return ok
