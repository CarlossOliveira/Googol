"""Worker: one Downloader thread that takes URLs from a Gateway, crawls them and delivers the pages.

Layer 3 (wiring). There is no orchestrator: src/downloader.py starts WORKERS of these, each on its own. A worker:

1. asks one of its Gateways for a URL (NextUrl blocks there while the queue is empty: no busy waiting);
2. skips it if the site's robots.txt forbids it (Robots), else downloads and parses it (web), and sends the links it found back to that Gateway (AddUrls);
3. puts the page in its output buffer and delivers the buffer, oldest first, with the Publisher's reliable
   multicast. A page leaves the buffer only once EVERY barrel of the pool acked and committed it; then the
   Gateway it came from is told (Indexed), for the indexing time in its stats.

If a delivery fails (a barrel missing: inconsistent, nothing new searchable), the worker stops sending (Backoff: 1 s,
2 s, 4 s ... ``barrel_wait_max``) but keeps crawling into the buffer; when the buffer is full it stops taking URLs and
sleeps until the pause is over, then tries the oldest page again. A worker never dies on a URL: any exception is
logged and the loop goes on. Only stop() (Ctrl+C in src/downloader.py) ends it.
"""

import logging
import threading
import time
from collections import deque

from google.protobuf import empty_pb2

from services.common.flow.backoff import Backoff
from services.common.rpc.stubs import Stubs
from services.common.threads.loop import Loop
from services.common.url.is_safe_url import MAX_URL_LENGTH
from services.downloader.components.web import (
    MAX_SNIPPET,
    MAX_TITLE,
    MAX_WORDS,
    RETRY_CODES,
    RETRY_PAUSES,
    USER_AGENT,
    fetch,
    parse,
)
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Worker(Loop):
    """One crawling thread with its own output buffer.

    Attributes:
        gateways (Callable[[], list[str]]): The Gateways this Downloader uses right now.
        gateway_stubs (Stubs): One GatewayStub per Gateway.
        publisher (Publisher): The reliable multicast, shared by every worker of the Downloader.
        robots (Robots): What the sites' robots.txt files allow, shared by every worker of the Downloader.
        buffer (collections.deque[tuple[str, dict]]): (Gateway address, page) of the crawled pages not yet committed
            on every barrel, oldest first.
        buffer_size (int): Pages the buffer holds before the worker stops taking URLs.
        fetch_timeout (float): Seconds a web server may take before the link counts as dead.
        rpc_timeout (float): Seconds for a Gateway call, on top of NextUrl's own wait.
        next_url_wait (float): Seconds the Gateway holds NextUrl while its queue is empty.
        gateway_retry (float): Seconds to wait after a Gateway did not answer (or after an unexpected error), before
            going on.
        max_words (int): Most words of a page that are kept.
        retry_pauses (tuple[float, ...]): Pauses between the tries of one download.
        retry_codes (tuple[int, ...]): HTTP error codes that are tried again.
        user_agent (str): The User-Agent sent to the web servers.
        max_title (int): Most characters of a page's title that are kept.
        max_snippet (int): Most characters of a page's snippet that are kept.
        max_url_length (int): Longest URL accepted, in characters.
        backoff (Backoff): The pause of the deliveries (only this thread uses it).
        stopping (threading.Event): Set by stop(); the worker ends at its next round.
        turn (int): Which Gateway of the list to ask next.
    """

    def __init__(
        self,
        name,
        gateways,
        publisher,
        robots,
        buffer_size,
        fetch_timeout,
        rpc_timeout,
        next_url_wait,
        barrel_wait_max=30,
        gateway_retry=1,
        max_words=MAX_WORDS,
        retry_pauses=RETRY_PAUSES,
        retry_codes=RETRY_CODES,
        user_agent=USER_AGENT,
        max_title=MAX_TITLE,
        max_snippet=MAX_SNIPPET,
        max_url_length=MAX_URL_LENGTH,
    ):
        """Create the thread; start() runs it.

        Args:
            name (str): Thread name, shown in logs.
            gateways (Callable[[], list[str]]): The Gateways this Downloader uses right now (host:port).
            publisher (Publisher): The reliable multicast to the pool.
            robots (Robots): What the sites' robots.txt files allow, shared by every worker of the Downloader.
            buffer_size (int): Pages the buffer holds before the worker stops taking URLs.
            fetch_timeout (float): Seconds a web server may take to answer.
            rpc_timeout (float): Seconds for a Gateway call.
            next_url_wait (float): Seconds the Gateway holds NextUrl while its queue is empty.
            barrel_wait_max (float): Seconds: longest pause between delivery tries while some barrel does not answer.
            gateway_retry (float): Seconds to wait after a Gateway did not answer, before going on.
            max_words (int): Most words of a page that are kept (and searchable).
            retry_pauses (tuple[float, ...]): Pauses in seconds between the tries of one download.
            retry_codes (tuple[int, ...]): HTTP error codes that are tried again.
            user_agent (str): The User-Agent sent to the web servers.
            max_title (int): Most characters of a page's title that are kept.
            max_snippet (int): Most characters of a page's snippet that are kept.
            max_url_length (int): Longest URL accepted, in characters.
        """
        super().__init__(name, self.step)
        self.gateways = gateways
        self.gateway_stubs = Stubs(googol_pb2_grpc.GatewayStub)
        self.publisher = publisher
        self.robots = robots
        self.buffer = deque()
        self.buffer_size = buffer_size
        self.fetch_timeout = fetch_timeout
        self.rpc_timeout = rpc_timeout
        self.next_url_wait = next_url_wait
        self.gateway_retry = gateway_retry
        self.max_words = max_words
        self.retry_pauses = retry_pauses
        self.retry_codes = retry_codes
        self.user_agent = user_agent
        self.max_title = max_title
        self.max_snippet = max_snippet
        self.max_url_length = max_url_length
        self.backoff = Backoff(barrel_wait_max)
        self.turn = 0
        self.stopping = threading.Event()

    def stop(self):
        """Ask the worker to end: it finishes the round in progress, tries once to deliver its buffer and returns."""
        self.stopping.set()

    def step(self):
        """One round: deliver what can be delivered, then crawl one URL, or wait if the buffer is full.

        After stop(), the round is a last delivery try instead.

        Returns:
            bool: False once stop() was called (the thread ends), otherwise True.
        """
        if self.stopping.is_set():
            self._finish()
            return False
        try:
            self._deliver()
            if len(self.buffer) < self.buffer_size:
                self._crawl_one()
            else:
                self._wait_for_barrels()
        except Exception:  # a bug must not kill the worker; the pause keeps it from spinning
            log.exception("worker step failed")
            time.sleep(self.gateway_retry)
        return True

    def _finish(self):
        """Try one last delivery and log the pages that could not be delivered (they are lost with the process)."""
        try:
            self._deliver()
        except Exception:
            log.exception("last delivery failed")
        if len(self.buffer) > 0:
            log.warning("pages lost on shutdown", extra={"pages": len(self.buffer)})

    def _deliver(self):
        """Deliver the buffered pages in order, unless paused; stop at the first one that fails (and pause)."""
        if not self.backoff.over():
            return  # paused: keep crawling into the buffer, send nothing
        while len(self.buffer) > 0:
            address, page = self.buffer[0]
            if not self.publisher.deliver(page):
                self.backoff.fail()
                return
            self.buffer.popleft()
            self.backoff.ok()
            self._report_indexed(address, page["url"])

    def _report_indexed(self, address, url):
        """Tell the Gateway a URL came from that its page is searchable now (for its indexing time).

        Args:
            address (str): host:port of that Gateway.
            url (str): The URL.
        """
        try:
            self.gateway_stubs.get(address).Indexed(googol_pb2.UrlRequest(url=url), timeout=self.rpc_timeout)
        except Exception as e:  # only a statistic is lost
            log.warning("could not report indexed", extra={"url": url, "error": repr(e)})

    def _wait_for_barrels(self):
        """Buffer full: take no more URLs and sleep until the pause is over (then the oldest page is tried again)."""
        remaining = self.backoff.retry_at - time.monotonic()
        if remaining > 0:
            self.stopping.wait(remaining)  # like sleep, but stop() wakes it up

    def _crawl_one(self):
        """Take one URL from the next Gateway, crawl it, send its links back and buffer the page.

        A Gateway that does not answer costs ``gateway_retry`` seconds and the next one is asked next time; a dead link
        or bad HTML is skipped.
        """
        addresses = self.gateways()
        if not addresses:
            time.sleep(self.gateway_retry)
            return
        address = addresses[self.turn % len(addresses)]
        self.turn += 1
        stub = self.gateway_stubs.get(address)
        try:
            url = stub.NextUrl(empty_pb2.Empty(), timeout=self.next_url_wait + self.rpc_timeout).url
        except Exception as e:  # down, restarting or at its call limit: try the next one after a short wait
            log.warning("gateway failed", extra={"gateway": address, "error": repr(e)})
            time.sleep(self.gateway_retry)
            return
        if url == "":
            return  # the queue stayed empty for next_url_wait seconds: ask again
        try:
            if not self.robots.allowed(url):
                log.info("blocked by robots.txt", extra={"url": url})
                return
            html = fetch(
                url,
                self.fetch_timeout,
                self.retry_pauses,
                self.retry_codes,
                self.user_agent,
                self.max_url_length,
            )
            if html is None:
                return
            page = parse(url, html, self.max_words, self.max_title, self.max_snippet, self.max_url_length)
        except Exception as e:  # dead link, bad HTML...: skip it
            log.info("skipped url", extra={"url": url, "error": str(e)})
            return
        try:
            stub.AddUrls(googol_pb2.UrlList(urls=page["links"]), timeout=self.rpc_timeout)
        except Exception as e:
            # ponytail: the links of this page are lost if its Gateway fails right now; retry AddUrls if that matters
            log.warning("links lost", extra={"url": url, "error": repr(e)})
        self.buffer.append((address, page))
