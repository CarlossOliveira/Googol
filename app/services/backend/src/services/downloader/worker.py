"""Worker: one Downloader thread that takes URLs from a Gateway, crawls them and hands the pages to the Outbox.

Layer 3 (wiring). There is no orchestrator: src/downloader.py starts WORKERS of these, each on its own. A worker:

1. asks one of its Gateways for a URL (NextUrl blocks there while the queue is empty: no busy waiting);
2. checks the site's robots.txt (RobotsCheck: its own cache, then the Gateway's GetRobots, and when the site is new it
   downloads the robots.txt and publishes it with PublishRobots), and skips the URL if not allowed;
3. downloads and parses it (web), and sends the links it found back to that Gateway (AddUrls);
4. submits the page to the Outbox and goes on to the next URL. The Outbox's buffer and publisher threads deliver it
   with the reliable multicast: a page leaves the buffer only once EVERY barrel of the pool acked and committed it;
   then the Gateway it came from is told (Indexed, a callback the worker gave with the page), so its live stats
   update at once.

When the barrels do not answer the Outbox keeps the pages and retries after growing pauses; once its buffer is
full the worker stops taking URLs and sleeps until a page leaves it. A worker never dies on a URL: any exception is
logged and the loop goes on. Only stop() (Ctrl+C in src/downloader.py) ends it.
"""

import functools
import logging
import threading
import time
from collections.abc import Callable

from google.protobuf import empty_pb2

from services.common.rpc.stubs import RECONNECT_BACKOFF, Stubs
from services.common.threads.loop import Loop
from services.common.url.is_safe_url import MAX_URL_LENGTH
from services.downloader.components.outbox import Outbox
from services.downloader.components.robots_check import ROBOTS_LOCAL_TTL, RobotsCheck
from services.downloader.components.web import (
    MAX_SNIPPET,
    MAX_TITLE,
    MAX_WORDS,
    RETRY_CODES,
    RETRY_PAUSES,
    FETCH_DEADLINE,
    USER_AGENT,
    fetch,
    parse,
)
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Worker(Loop):
    """One crawling thread."""

    def __init__(
        self,
        name: str,
        gateways: Callable[[], list[str]],
        outbox: Outbox,
        fetch_timeout: float,
        rpc_timeout: float,
        next_url_wait: float,
        gateway_retry: float = 1,
        max_words: int = MAX_WORDS,
        retry_pauses: tuple[float, ...] = RETRY_PAUSES,
        retry_codes: tuple[int, ...] = RETRY_CODES,
        user_agent: str = USER_AGENT,
        max_title: int = MAX_TITLE,
        max_snippet: int = MAX_SNIPPET,
        max_url_length: int = MAX_URL_LENGTH,
        robots_local_ttl: float = ROBOTS_LOCAL_TTL,
        robots: RobotsCheck | None = None,
        reconnect_backoff: float = RECONNECT_BACKOFF,
        fetch_deadline: float = FETCH_DEADLINE,
    ) -> None:
        """Create the thread; start() runs it.

        Args:
            outbox (Outbox): The page buffer and reliable multicast to the pool.
            next_url_wait (float): Seconds the Gateway holds NextUrl while its queue is empty.
            gateway_retry (float): Seconds to wait after a Gateway did not answer, before going on.
            max_words (int): Most words of a page that are kept (and searchable).
            retry_pauses (tuple[float, ...]): Pauses in seconds between the tries of one download.
            max_title (int): Most characters of a page's title that are kept.
            max_snippet (int): Most characters of a page's snippet that are kept.
            robots_local_ttl (float): Seconds the robots.txt rules of a site are kept before asking the Gateway again
                (only used when ``robots`` is None).
            robots (RobotsCheck | None): The robots.txt rules, shared with the other workers of the Downloader, so a
                site costs one Gateway call for all of them. None: the worker makes its own.
            reconnect_backoff (float): Seconds between two tries to reconnect to a Gateway that is down.
            fetch_deadline (float): Seconds a whole download may take, body included (``fetch_timeout`` is per wait).
        """
        super().__init__(name, self.step)
        self.gateways = gateways
        self.gateway_stubs = Stubs(googol_pb2_grpc.GatewayStub, reconnect_backoff)
        self.outbox = outbox
        self.fetch_timeout = fetch_timeout
        self.fetch_deadline = fetch_deadline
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
        if robots is None:
            robots = RobotsCheck(fetch_timeout, rpc_timeout, user_agent, robots_local_ttl, fetch_deadline)
        self.robots = robots
        self.turn = 0
        self.stopping = threading.Event()

    def stop(self) -> None:
        """Ask the worker to end: it finishes the round in progress and returns."""
        self.stopping.set()

    def step(self) -> bool:
        """One round: crawl one URL, or sleep until there is room in the Outbox's buffer if it is full.

        Returns:
            bool: False once stop() was called (the thread ends), otherwise True.
        """
        if self.stopping.is_set():
            return False
        try:
            if self.outbox.is_full():
                self.outbox.wait_for_room(self.gateway_retry)  # wakes when a page leaves the buffer
            else:
                self._crawl_one()
        except Exception:  # a bug must not kill the worker; the pause keeps it from spinning
            log.exception("worker step failed")
            time.sleep(self.gateway_retry)
        return True

    def _report_indexed(self, address: str, url: str) -> None:
        """Tell the Gateway a URL came from that its page is searchable now (wakes its live stats).

        The Outbox calls it from a publisher thread, once every barrel committed the page.
        """
        try:
            self.gateway_stubs.get(address).Indexed(googol_pb2.UrlRequest(url=url), timeout=self.rpc_timeout)
        except Exception as e:  # only a statistic is lost
            log.warning("could not report indexed", extra={"url": url, "error": repr(e)})

    def _crawl_one(self) -> None:
        """Take one URL from the next Gateway, crawl it, send its links back and submit the page to the Outbox.

        A Gateway that does not answer costs ``gateway_retry`` seconds and the next one is asked next time; a dead
        link, a URL robots.txt forbids or bad HTML is skipped.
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
            # ponytail: if the Gateway fails right now, the URL (already out of its queue) is skipped like a dead link
            if not self.robots.allowed(stub, url):
                log.info("blocked by robots.txt", extra={"url": url})
                return
            html = fetch(
                url,
                self.fetch_timeout,
                self.retry_pauses,
                self.retry_codes,
                self.user_agent,
                self.max_url_length,
                self.fetch_deadline,
            )
            if html is None:
                return
            page = parse(url, html, self.max_words, self.max_title, self.max_snippet, self.max_url_length)
        except Exception as e:  # dead link, bad HTML, Gateway unreachable...: skip it
            log.info("skipped url", extra={"url": url, "error": str(e)})
            return
        try:
            stub.AddUrls(googol_pb2.UrlList(urls=page["links"]), timeout=self.rpc_timeout)
        except Exception as e:
            # ponytail: the links of this page are lost if its Gateway fails right now; retry AddUrls if that matters
            log.warning("links lost", extra={"url": url, "error": repr(e)})
        self.outbox.submit(page, functools.partial(self._report_indexed, address, url))
