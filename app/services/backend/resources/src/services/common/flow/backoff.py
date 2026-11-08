"""Backoff: an exponential pause (1 s, 2 s, 4 s ... up to a maximum) for anything that keeps failing.

Layer 1 (common). Used by the Downloader workers to stop sending to the barrels while one of them does not answer.
"""

import time


class Backoff:
    """The pause before the next try. Not thread-safe: one thread uses it, or its owner guards it.

    Attributes:
        maximum (float): Seconds: the longest pause.
        wait (float): Seconds of the current pause (doubles at each failure); 0 means no pause.
        retry_at (float): time.monotonic() before which nothing should be tried.
    """

    def __init__(self, maximum):
        """Start without a pause.

        Args:
            maximum (float): Seconds: the longest pause.
        """
        self.maximum = maximum
        self.wait = 0
        self.retry_at = 0.0

    def fail(self):
        """Start the pause, or double it.

        Failures of tries that started before the current pause ended do not lengthen it again.
        """
        now = time.monotonic()
        if now >= self.retry_at:
            self.wait = min(self.wait * 2, self.maximum) if self.wait else 1
            self.retry_at = now + self.wait

    def ok(self):
        """End the pause after a success.

        Returns:
            bool: True if there was a pause.
        """
        if self.wait == 0:
            return False
        self.wait = 0
        self.retry_at = 0.0
        return True

    def over(self):
        """Tell whether the pause has run out.

        Returns:
            bool: True once retry_at has passed (a pause that never started is over).
        """
        return time.monotonic() >= self.retry_at
