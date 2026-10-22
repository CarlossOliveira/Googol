"""Backoff: an exponential pause (1 s, 2 s, 4 s ... maximum) for anything that keeps failing."""

import time


class Backoff:
    """Not thread-safe: guarded by the owner's lock (the Downloader's Condition)."""

    def __init__(self, maximum):
        self.maximum = maximum  # seconds: the longest pause
        self.wait = 0  # seconds to pause (doubles each time), 0 = no pause
        self.retry_at = 0.0  # monotonic time before which nothing should be tried

    def fail(self):
        """Start or lengthen the pause; failures that were already in flight do not lengthen it again."""
        now = time.monotonic()
        if now >= self.retry_at:
            self.wait = min(self.wait * 2, self.maximum) if self.wait else 1
            self.retry_at = now + self.wait

    def ok(self):
        """End the pause. True if there was one."""
        if self.wait == 0:
            return False
        self.wait = 0
        self.retry_at = 0.0
        return True

    def over(self):
        """True once the pause has run out (a pause that never started is over)."""
        return time.monotonic() >= self.retry_at
