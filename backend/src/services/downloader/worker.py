"""Googol Worker: one thread that takes URLs from its orchestrator (Downloader), downloads and parses the page,
publishes it to the barrels over gRPC and gives the links it found back to the orchestrator.

A Worker never decides what to crawl or how many workers exist: that is the Downloader's job. It only talks to
it through a few methods (work, job_started, job_done, retire, add_urls, requeue, barrels_failed, barrels_ok).

Barrels down or erroring: not the worker's fault, so it never kills the worker and never counts as an attempt.
The URL goes back to the front of its queue, the worker is free again and the orchestrator pauses the dispatch.

Barrel contract: the IndexPage RPC (proto/googol.proto) with a Page {url, title, snippet, words, links}.
"""

import queue
import re
import threading
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from stubs.proto import googol_pb2

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"  # sent to every site the workers download from
IDLE = 5  # seconds an idle worker above min_workers lingers before ending


def fetch(url, timeout):
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout) as r:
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


class Worker(threading.Thread):
    def __init__(self, owner):
        super().__init__(name="worker", daemon=True)
        self.owner = owner  # the Downloader (orchestrator) that created this worker
        self.busy_since = None  # monotonic time the current URL started, None when idle (guarded by owner.cond)
        self.item = None  # (url, requested_by_user) being processed: the owner re-queues it if this thread dies

    def run(self):
        while True:
            try:
                item = self.owner.work.get(timeout=IDLE)
            except queue.Empty:
                if self.owner.retire(self):  # surplus worker: end the thread
                    return
                continue
            self.owner.job_started(self, item)
            self._crawl(item)
            self.owner.job_done(self)

    def _crawl(self, item):
        url, _ = item
        try:
            html = fetch(url, self.owner.limits.fetch_timeout)
            if html is None:
                return
            page = parse(url, html)
        except Exception as e:  # dead link, bad HTML...: skip it, the worker must survive
            print("skip", url, e)
            return
        if self._publish(page) == 0:
            # The barrels are the problem, not this URL or this worker: put it back (own queue, front, so it keeps
            # its priority) without counting an attempt, free the worker, and pause before the next try.
            self.owner.barrels_failed()
            self.owner.requeue([item], front=True)
            return
        self.owner.barrels_ok()
        self.owner.add_urls(page["links"])

    def _publish(self, page):
        """Send the page to every barrel; returns how many accepted it."""
        # ponytail: plain one-to-many, replicas diverge if only some barrels are up; replace with reliable multicast
        ok = 0
        request = googol_pb2.Page(**page)
        for address, stub in self.owner.barrels.items():
            try:
                stub.IndexPage(request, timeout=self.owner.limits.barrel_timeout)
                ok += 1
            except Exception as e:  # unreachable OR answered with an error: either way the barrel's problem, not ours
                print("barrel", address, "failed:", repr(e))
        return ok
