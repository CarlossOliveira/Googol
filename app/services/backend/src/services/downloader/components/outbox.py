"""Outbox: the Downloader's buffer of crawled pages, and the reliable multicast that empties it.

Layer 2 (downloader component). Two steps: IndexPages to every barrel (stored as pending, the answer is the ACK), then,
only when EVERY barrel acked, CommitPages to every barrel (the pages become searchable). The barrels of a step are
called at the same time, so a step takes as long as the slowest one, not the sum. Both steps ignore a page a barrel
already has, so a failed delivery can always be tried again from the start.

A barrel that keeps failing is expelled from the pool after ``max_retries`` failures in a row, so that indexing goes
on without it. Every ``probe_interval`` seconds the expelled barrel is asked its size, and the first time it answers
it is told to Resync and is back in the pool. The pages it missed meanwhile reach it through PeerSync (see Barrel).

The buffer: a worker hands the Outbox a crawled page with ``submit`` and goes back to
crawling; ``publishers`` threads deliver the buffered pages, up to ``batch_size`` (and ``batch_bytes``) of them in one call
to each barrel, so the wait for the ACKs never stops the crawl. Pages that cannot be delivered (a barrel does not ack)
stay in the buffer and are tried again after a pause (Backoff: 1 s, 2 s, 4 s ... ``barrel_wait_max``) that all the
publishers respect. When the buffer is full the workers stop taking URLs (``is_full``, ``wait_for_room``).
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from google.protobuf import empty_pb2

from services.common.flow.backoff import Backoff
from services.common.rpc.stubs import RECONNECT_BACKOFF, Stubs
from services.common.threads.loop import Loop
from services.downloader.types.parsed_page import ParsedPage
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)
#: Seconds: failures of one barrel closer together than this count as one (the workers of a Downloader fail together,
#: and one round of their retries is one try), when the caller does not say (``ROUND_GAP``). Keep it at the shortest
#: pause of the workers' Backoff (1 s).
ROUND_GAP = 1
#: Pages the buffer holds before the workers stop taking URLs, when the caller does not say (``BUFFER_SIZE`` times
#: ``WORKERS`` in googol.properties).
BUFFER_SIZE = 20
#: Threads that deliver the buffered pages, when the caller does not say (``PUBLISHERS`` in googol.properties).
PUBLISHERS = 2
#: Seconds: longest pause between delivery tries, when the caller does not say (``BARREL_WAIT_MAX``).
BARREL_WAIT_MAX = 30
#: Most pages sent to the barrels in one call, when the caller does not say (``PUBLISH_BATCH``).
BATCH_SIZE = 10
#: Fewest barrels the pool must list, when the caller does not say (``MIN_BARRELS``): below it nothing is sent.
MIN_BARRELS = 2


def default_min_barrels() -> int:
    """Return ``MIN_BARRELS``, for an Outbox whose caller gives no function."""
    return MIN_BARRELS


#: Most bytes of pages (roughly) sent in one call, when the caller does not say (``PUBLISH_BATCH_BYTES``): a call over
#: gRPC's 4 MB fails. A page bigger than this goes alone.
BATCH_BYTES = 2_000_000


class Outbox:
    """Buffers the crawled pages and delivers them to the barrels; shared by every worker of a Downloader.

    Its stubs are thread-safe, and so is the buffer: the workers submit, the publisher threads deliver.
    """

    def __init__(
        self,
        addresses: Callable[[], list[str]],
        timeout: float,
        max_retries: int,
        probe_interval: float,
        round_gap: float = ROUND_GAP,
        buffer_size: int = BUFFER_SIZE,
        publishers: int = PUBLISHERS,
        barrel_wait_max: float = BARREL_WAIT_MAX,
        batch_size: int = BATCH_SIZE,
        batch_bytes: int = BATCH_BYTES,
        reconnect_backoff: float = RECONNECT_BACKOFF,
        min_barrels: Callable[[], int] = default_min_barrels,
    ) -> None:
        """Deliver to the barrels addresses() gives at each delivery, none of them expelled; publishers start with start().

        Args:
            max_retries (int): Failures in a row after which a barrel is expelled from the pool.
            round_gap (float): Seconds: failures of one barrel closer together than this count as one.
            buffer_size (int): Pages the buffer holds before the workers stop taking URLs.
            barrel_wait_max (float): Seconds: longest pause between delivery tries while some barrel does not answer.
            batch_size (int): Most pages sent to the barrels in one call.
            batch_bytes (int): Most bytes of pages (roughly) sent in one call.
            reconnect_backoff (float): Seconds between two tries to reconnect to a barrel that is down.
            min_barrels (Callable[[], int]): Gives the fewest barrels the pool must list right now (called at each
                delivery, so the config is re-read); fewer means retry.
        """
        self.addresses = addresses
        self.timeout = timeout
        self.max_retries = max_retries
        self.probe_interval = probe_interval
        self.round_gap = round_gap
        self.stubs = Stubs(googol_pb2_grpc.BarrelStub, reconnect_backoff)
        self.lock = threading.Lock()
        self.failures: dict[str, int] = {}
        self.last_failure: dict[str, float] = {}
        self.expelled: dict[str, float] = {}
        self.buffer_size = buffer_size
        self.publishers = publishers
        self.batch_size = batch_size
        self.batch_bytes = batch_bytes
        self.min_barrels = min_barrels
        self.waiting: deque[tuple[ParsedPage, Callable[[], None], int]] = deque()
        self.buffered = 0
        self.work = threading.Condition(self.lock)
        self.space = threading.Condition(self.lock)
        self.backoff = Backoff(barrel_wait_max)
        self.stopping = threading.Event()
        self.threads: list[Loop] = []

    def start(self) -> None:
        """Start the publisher threads (call it once)."""
        for number in range(self.publishers):
            publisher = Loop("publisher-%d" % number, self._publish_step)
            publisher.start()
            self.threads.append(publisher)

    def submit(self, page: ParsedPage, on_delivered: Callable[[], None]) -> None:
        """Put a crawled page in the buffer; a publisher delivers it, so the caller can go on crawling at once.

        Args:
            page (dict): {url, title, snippet, words, links}, as web.parse returns it.
            on_delivered (Callable[[], None]): Called by the publisher once every barrel committed the page (it never
                runs for a page lost on shutdown).
        """
        # a rough size, cheap to get: it only decides how many pages go in one call
        size = len(page["title"]) + len(page["snippet"]) + len(" ".join(page["words"])) + len(" ".join(page["links"]))
        with self.work:
            self.buffered += 1
            self.waiting.append((page, on_delivered, size))
            self.work.notify()

    def is_full(self) -> bool:
        """Tell whether the buffer is full, so the workers should take no more URLs.

        Returns:
            bool: True if ``buffer_size`` pages or more are buffered.
        """
        with self.lock:
            return self.buffered >= self.buffer_size

    def wait_for_room(self, timeout: float) -> None:
        """Sleep until pages leave a full buffer, or ``timeout`` seconds pass (no spinning)."""
        with self.space:
            if self.buffered >= self.buffer_size:
                self.space.wait(timeout)

    def stop(self) -> None:
        """Ask the publishers to end: each one tries the pages still in the buffer once more, then returns."""
        self.stopping.set()
        with self.work:
            self.work.notify_all()

    def join(self, timeout: float) -> None:
        """Wait for the publishers to end, after stop()."""
        for publisher in self.threads:
            publisher.join(timeout=timeout)

    def _take_batch(self) -> list[tuple[ParsedPage, Callable[[], None], int]] | None:
        """Take the oldest buffered pages that go together in one call, waiting while the buffer is empty."""
        with self.work:
            while not self.waiting:
                if self.stopping.is_set():
                    return None
                self.work.wait()
            batch = [self.waiting.popleft()]
            total = batch[0][2]
            while self.waiting and len(batch) < self.batch_size and total + self.waiting[0][2] <= self.batch_bytes:
                item = self.waiting.popleft()
                total += item[2]
                batch.append(item)
            return batch

    def _publish_step(self) -> bool:
        """Take the oldest pages of the buffer and deliver them, retrying after pauses until it works."""
        batch = self._take_batch()  # blocks while the buffer is empty
        if batch is None:
            return False
        pages: list[ParsedPage] = []
        for page, _, _ in batch:
            pages.append(page)
        delivered = False
        try:
            delivered = self._deliver_until_done(pages)
        except Exception:  # a bug in a page must not kill the publisher, nor make it retry the pages for ever
            log.exception("pages dropped, delivery crashed", extra={"pages": len(pages), "url": pages[0]["url"]})
        with self.space:
            self.buffered -= len(batch)
            self.space.notify_all()
        for page, on_delivered, _ in batch:
            if delivered:
                try:
                    on_delivered()
                except Exception as e:  # only a statistic is lost
                    log.warning("after-delivery callback failed", extra={"url": page["url"], "error": repr(e)})
            elif self.stopping.is_set():
                log.warning("page lost on shutdown", extra={"url": page["url"]})
        return True

    def _deliver_until_done(self, pages: list[ParsedPage]) -> bool:
        """Deliver pages, pausing (Backoff) after each failure and trying again."""
        while True:
            if not self.stopping.is_set():
                with self.lock:
                    remaining = self.backoff.retry_at - time.monotonic()
                if remaining > 0:
                    self.stopping.wait(remaining)  # like sleep, but stop() wakes it up
            if self.deliver_many(pages):
                with self.lock:
                    self.backoff.ok()
                return True
            with self.lock:
                self.backoff.fail()
            if self.stopping.is_set():
                return False

    def deliver(self, page: ParsedPage) -> bool:
        """Deliver one page with the two-step reliable multicast, to the barrels of the pool that are not expelled.

        Args:
            page (dict): {url, title, snippet, words, links}, as web.parse returns it.
        """
        return self.deliver_many([page])

    def deliver_many(self, pages: list[ParsedPage]) -> bool:
        """Deliver pages with the two-step reliable multicast, to the barrels of the pool that are not expelled.

        All the barrels are called at the same time in each step, and the pages travel in one call each.

        Args:
            pages (list[dict]): {url, title, snippet, words, links} of each page, as web.parse returns it.

        Returns:
            bool: True once both steps reached every barrel (the pages are searchable on all of them). False if a
            barrel did not ack or commit, fewer than ``min_barrels`` barrels are listed, or all are expelled: the state is inconsistent and nothing new is
            searchable until a later call succeeds.
        """
        listed = self.addresses()
        if len(listed) < self.min_barrels():
            return False  # fewer replicas configured than the minimum: never a unicast, the caller retries
        addresses = self._active(listed)
        if not addresses or len(addresses) < self.min_barrels():
            return False  # too few barrels in the pool: the pages stay in the buffer until one is back
        messages = []
        urls: list[str] = []
        for page in pages:
            messages.append(googol_pb2.Page(**page))
            urls.append(page["url"])
        failed = self._call_all(
            addresses, "IndexPages", googol_pb2.PageList(pages=messages), "barrel did not ack", urls
        )
        if failed:
            return False
        failed = self._call_all(addresses, "CommitPages", googol_pb2.UrlList(urls=urls), "barrel did not commit", urls)
        for address in addresses:
            if address not in failed:
                self._succeeded(address)
        return len(failed) == 0

    def _call_all(
        self,
        addresses: list[str],
        method: str,
        request: googol_pb2.PageList | googol_pb2.UrlList,
        warning: str,
        urls: list[str],
    ) -> list[str]:
        """Call a method on every barrel at the same time, and count a failure for each one that did not answer."""
        errors: dict[str, Exception | None] = {}
        threads: list[threading.Thread] = []
        if len(addresses) == 1:
            self._call_one(addresses[0], method, request, errors)  # nothing to run beside it
        else:
            for address in addresses:
                thread = threading.Thread(target=self._call_one, args=(address, method, request, errors), daemon=True)
                thread.start()
                threads.append(thread)
            for thread in threads:
                thread.join()
        failed: list[str] = []
        for address in addresses:
            error = errors[address]
            if error is not None:
                log.warning(
                    warning, extra={"barrel": address, "url": urls[0], "pages": len(urls), "error": repr(error)}
                )
                self._failed(address)
                failed.append(address)
        return failed

    def _call_one(
        self,
        address: str,
        method: str,
        request: googol_pb2.PageList | googol_pb2.UrlList,
        errors: dict[str, Exception | None],
    ) -> None:
        """Call a method on one barrel and record how it went (it runs in a thread of _call_all)."""
        try:
            getattr(self.stubs.get(address), method)(request, timeout=self.timeout)
            errors[address] = None
        except Exception as e:  # unreachable OR answered with an error
            errors[address] = e

    def _active(self, listed: list[str]) -> list[str]:
        """Return the barrels of the pool that take part in a delivery now."""
        active = []
        for address in listed:
            if self._is_active(address):
                active.append(address)
        return active

    def _is_active(self, address: str) -> bool:
        """Tell whether a barrel takes part in deliveries, probing it if it is expelled and due.

        Only one caller probes at a time: it books the next probe before calling the barrel, and the others skip it.
        """
        with self.lock:
            if address not in self.expelled:
                return True
            now = time.monotonic()
            if now < self.expelled[address]:
                return False
            self.expelled[address] = now + self.probe_interval
        try:
            stub = self.stubs.get(address)
            stub.Size(empty_pb2.Empty(), timeout=self.timeout)
            stub.Resync(empty_pb2.Empty(), timeout=self.timeout)  # it missed pages while out: PeerSync gets them
        except Exception:
            return False  # still down: the next probe is booked
        with self.lock:
            self.expelled.pop(address, None)
            self.failures.pop(address, None)
            self.last_failure.pop(address, None)
        log.info("barrel back in the pool", extra={"barrel": address})
        return True

    def _failed(self, address: str) -> None:
        """Count a failure of a barrel, and expel it when it reaches max_retries in a row.

        Failures less than ``round_gap`` seconds after the last counted one are not counted again. A barrel is never
        expelled if the barrels left would be fewer than ``min_barrels``: indexing then waits for it to come back.
        """
        listed = self.addresses()
        minimum = self.min_barrels()
        with self.lock:
            now = time.monotonic()
            last = self.last_failure.get(address)
            if last is not None and now - last < self.round_gap:
                return
            self.last_failure[address] = now
            count = self.failures.get(address, 0) + 1
            self.failures[address] = count
            if count < self.max_retries:
                return
            remaining = 0
            for other in listed:
                if other != address and other not in self.expelled:
                    remaining += 1
            if remaining < minimum:
                return
            self.expelled[address] = now + self.probe_interval
        log.warning("barrel expelled from the pool", extra={"barrel": address, "failures": count})

    def _succeeded(self, address: str) -> None:
        """Forget the failures of a barrel that just committed pages."""
        with self.lock:
            self.failures.pop(address, None)
            self.last_failure.pop(address, None)
