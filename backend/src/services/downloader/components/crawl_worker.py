"""Googol CrawlWorker: a PoolWorker that crawls one URL at a time for its orchestrator (Downloader).

Download and parse live in web.py, sending to the barrels in publisher.py, the thread and the pool
bookkeeping in common/threads. This only says what one URL goes through, and talks to the Downloader through a
few methods (fetch_timeout, publisher, add_urls, requeue, barrels_failed, barrels_ok). It never decides what to
crawl or how many workers exist.

Barrels down or erroring: not the worker's fault, so it never kills the worker and never counts as an attempt.
The URL goes back to the front of its queue, the worker is free again and the orchestrator pauses the dispatch.
"""

from services.common.threads.pool_worker import PoolWorker
from services.downloader.components.web import fetch, parse


class CrawlWorker(PoolWorker):
    def __init__(self, pool, owner):
        super().__init__(pool)
        self.owner = owner  # the Downloader (orchestrator) that created this worker

    def process(self, item):
        url, _ = item
        try:
            html = fetch(url, self.owner.fetch_timeout)
            if html is None:
                return
            page = parse(url, html)
        except Exception as e:  # dead link, bad HTML...: skip it, the worker must survive
            print("skip", url, e)
            return
        if self.owner.publisher.publish(page) == 0:
            # The barrels are the problem, not this URL or this worker: put it back (own queue, front, so it keeps
            # its priority) without counting an attempt, free the worker, and pause before the next try.
            self.owner.barrels_failed()
            self.owner.requeue([item], front=True)
            return
        self.owner.barrels_ok()
        self.owner.add_urls(page["links"])
