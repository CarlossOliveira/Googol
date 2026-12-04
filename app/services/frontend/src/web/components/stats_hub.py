"""StatsHub: follows the Gateway's statistics stream once and hands every change to all the browsers connected.

Layer 2 (component). One stream (``WatchStats``) serves every browser, so more browsers do not mean more load on the
Gateways. A change is sent once; a message equal to the last is dropped. When no Gateway streams, the browsers are told
and the hub tries again after a pause.
"""

import asyncio
import logging
import threading
from collections.abc import Callable, Iterator

import grpc

from services.common.threads.loop import Loop
from web.types.stats_view import StatsView, unavailable_view

log = logging.getLogger(__name__)


class Subscriber:
    """One connected browser: a queue that keeps only the newest message, in the event loop of its connection."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        """Make an empty queue for a connection that runs in ``loop``."""
        self.loop = loop
        self.queue: asyncio.Queue[StatsView] = asyncio.Queue(maxsize=1)

    def offer(self, view: StatsView) -> None:
        """Put a message in the queue, replacing the one that was never read. Call it from the connection's loop."""
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait(view)


class StatsHub:
    """The statistics of the system, followed in a background thread and shared with every subscriber."""

    def __init__(self, watch: Callable[[], Iterator[StatsView]], retry_pause: float, max_clients: int) -> None:
        """Prepare the hub; the thread starts with the first subscriber.

        Args:
            watch (Callable[[], Iterator[StatsView]]): Starts following the statistics as messages for the browsers
                (it goes on to the next Gateway by itself) and raises when no Gateway answers.
            retry_pause (float): Seconds to wait before following again after the stream ended.
            max_clients (int): Most browsers connected at the same time.
        """
        self.watch = watch
        self.retry_pause = retry_pause
        self.max_clients = max_clients
        self.lock = threading.Lock()
        self.subscribers: set[Subscriber] = set()
        self.latest: StatsView | None = None
        #: How many different messages were published (tests and operators use it to see that nothing is polled).
        self.published = 0
        self.stopped = threading.Event()
        self.thread: Loop | None = None

    def count(self) -> int:
        """Return how many browsers are connected."""
        with self.lock:
            return len(self.subscribers)

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> Subscriber | None:
        """Add a browser; it gets the latest message at once if there is one.

        Args:
            loop (asyncio.AbstractEventLoop): The loop of the connection (the caller runs in it).

        Returns:
            Subscriber | None: The subscriber, or None when ``max_clients`` are already connected.
        """
        with self.lock:
            if len(self.subscribers) >= self.max_clients:
                return None
            subscriber = Subscriber(loop)
            self.subscribers.add(subscriber)
            if self.latest is not None:
                subscriber.offer(self.latest)
            if self.thread is None:
                self.thread = Loop("stats-hub", self.step)
                self.thread.start()
            return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        """Remove a browser (it left)."""
        with self.lock:
            self.subscribers.discard(subscriber)

    def stop(self) -> None:
        """Ask the thread to end (it ends when the stream it follows does)."""
        self.stopped.set()

    def publish(self, view: StatsView) -> None:
        """Send a message to every subscriber, unless it equals the last one."""
        with self.lock:
            if view == self.latest:
                return
            self.latest = view
            self.published += 1
            subscribers = list(self.subscribers)
        for subscriber in subscribers:
            try:
                subscriber.loop.call_soon_threadsafe(subscriber.offer, view)
            except RuntimeError:
                self.unsubscribe(subscriber)  # its loop is closed: the browser is gone

    def step(self) -> bool:
        """Follow the stream until it ends, then tell the browsers and wait before trying again.

        Returns:
            bool: False once stop() was called.
        """
        if self.stopped.is_set():
            return False
        try:
            for view in self.watch():
                self.publish(view)
                if self.stopped.is_set():
                    return False
        except (grpc.RpcError, RuntimeError) as error:
            log.warning("statistics stream ended", extra={"error": str(error)})
        except Exception:  # a bug must not end the thread: the statistics would freeze with no sign
            log.exception("statistics stream failed")
        self.publish(unavailable_view())
        self.stopped.wait(self.retry_pause)
        return not self.stopped.is_set()
