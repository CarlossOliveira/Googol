"""Publisher: the reliable multicast of a crawled page to every barrel of the Downloader's pool.

Layer 2 (downloader component). Two steps: IndexPage to every barrel (stored as pending, the answer is the ACK), then,
only when EVERY barrel acked, Commit to every barrel (the page becomes searchable). Both steps ignore a page a barrel
already has, so a failed delivery can always be tried again from the start.

A barrel that keeps failing is expelled from the pool after ``max_retries`` failures in a row, so that indexing goes
on without it. Every ``probe_interval`` seconds the expelled barrel is asked its size, and the first time it answers
it is back in the pool. The pages it missed meanwhile reach it through PeerSync (see Barrel), not from here.
"""

import logging
import threading
import time

from google.protobuf import empty_pb2

from services.common.rpc.stubs import Stubs
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)
#: Seconds: failures of one barrel closer together than this count as one (the workers of a Downloader fail together,
#: and one round of their retries is one try), when the caller does not say (``ROUND_GAP``). Keep it at the shortest
#: pause of the workers' Backoff (1 s).
ROUND_GAP = 1


class Publisher:
    """Delivers pages to the barrels; shared by every worker of a Downloader (its stubs are thread-safe).

    Attributes:
        addresses (Callable[[], list[str]]): The barrels of the pool right now (the config is re-read).
        timeout (float): Seconds a barrel may take to answer before it counts as failed.
        max_retries (int): Failures in a row after which a barrel is expelled from the pool.
        probe_interval (float): Seconds between the probes of an expelled barrel.
        round_gap (float): Seconds: failures of one barrel closer together than this count as one.
        stubs (Stubs): One BarrelStub per barrel.
        lock (threading.Lock): Guards failures, last_failure and expelled. Never held while calling a barrel.
        failures (dict[str, int]): Failures counted in a row, per barrel; a barrel that commits a page starts again.
        last_failure (dict[str, float]): time.monotonic() of the last failure counted, per barrel.
        expelled (dict[str, float]): For each expelled barrel, time.monotonic() from which it may be probed again.
    """

    def __init__(self, addresses, timeout, max_retries, probe_interval, round_gap=ROUND_GAP):
        """Deliver to the barrels addresses() gives at each delivery, none of them expelled.

        Args:
            addresses (Callable[[], list[str]]): The barrels of the pool right now (host:port).
            timeout (float): Seconds a barrel may take to answer.
            max_retries (int): Failures in a row after which a barrel is expelled from the pool.
            probe_interval (float): Seconds between the probes of an expelled barrel.
            round_gap (float): Seconds: failures of one barrel closer together than this count as one.
        """
        self.addresses = addresses
        self.timeout = timeout
        self.max_retries = max_retries
        self.probe_interval = probe_interval
        self.round_gap = round_gap
        self.stubs = Stubs(googol_pb2_grpc.BarrelStub)
        self.lock = threading.Lock()
        self.failures = {}
        self.last_failure = {}
        self.expelled = {}

    def deliver(self, page):
        """Deliver one page with the two-step reliable multicast, to the barrels of the pool that are not expelled.

        Args:
            page (dict): {url, title, snippet, words, links}, as web.parse returns it.

        Returns:
            bool: True once both steps reached every barrel (the page is searchable on all of them). False if a
            barrel did not ack or commit, or no barrel is left: the state is inconsistent and nothing new is
            searchable until a later call succeeds.
        """
        addresses = self._active()
        if not addresses:
            return False  # no barrel at all (or all expelled): nowhere to keep the page
        request = googol_pb2.Page(**page)
        for address in addresses:
            try:
                self.stubs.get(address).IndexPage(request, timeout=self.timeout)
            except Exception as e:  # unreachable OR answered with an error: no ACK either way
                log.warning("barrel did not ack", extra={"barrel": address, "url": page["url"], "error": repr(e)})
                self._failed(address)
                return False
        commit = googol_pb2.UrlRequest(url=page["url"])
        for address in addresses:
            try:
                self.stubs.get(address).Commit(commit, timeout=self.timeout)
            except Exception as e:
                log.warning("barrel did not commit", extra={"barrel": address, "url": page["url"], "error": repr(e)})
                self._failed(address)
                return False
            self._succeeded(address)
        return True

    def _active(self):
        """Return the barrels of the pool that take part in a delivery now.

        Returns:
            list[str]: The pool (re-read) without the expelled barrels. An expelled barrel that is due for a probe is
            probed first and stays in the list if it answered.
        """
        active = []
        for address in self.addresses():
            if self._is_active(address):
                active.append(address)
        return active

    def _is_active(self, address):
        """Tell whether a barrel takes part in deliveries, probing it if it is expelled and due.

        Only one caller probes at a time: it books the next probe before calling the barrel, and the others skip it.

        Args:
            address (str): The barrel's host:port.

        Returns:
            bool: True if it is not expelled, or answered the probe (it is back in the pool).
        """
        with self.lock:
            if address not in self.expelled:
                return True
            now = time.monotonic()
            if now < self.expelled[address]:
                return False
            self.expelled[address] = now + self.probe_interval
        try:
            self.stubs.get(address).Size(empty_pb2.Empty(), timeout=self.timeout)
        except Exception:
            return False  # still down: the next probe is booked
        with self.lock:
            self.expelled.pop(address, None)
            self.failures.pop(address, None)
            self.last_failure.pop(address, None)
        log.info("barrel back in the pool", extra={"barrel": address})
        return True

    def _failed(self, address):
        """Count a failure of a barrel, and expel it when it reaches max_retries in a row.

        Failures less than ``round_gap`` seconds after the last counted one are not counted again.

        Args:
            address (str): The barrel's host:port.
        """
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
            self.expelled[address] = now + self.probe_interval
        log.warning("barrel expelled from the pool", extra={"barrel": address, "failures": count})

    def _succeeded(self, address):
        """Forget the failures of a barrel that just committed a page.

        Args:
            address (str): The barrel's host:port.
        """
        with self.lock:
            self.failures.pop(address, None)
            self.last_failure.pop(address, None)
