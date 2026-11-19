"""Backoff: an exponential pause (1 s, 2 s, 4 s ... up to a maximum) for anything that keeps failing.

Layer 1 (common). Used by the Downloader workers to stop sending to the barrels while one of them does not answer.
"""

import time


class Backoff:
    """The pause before the next try. Not thread-safe: one thread uses it, or its owner guards it."""

    def __init__(self, maximum: float) -> None:
        """Start without a pause."""
        self.maximum = maximum
        self.wait: float = 0
        self.retry_at = 0.0

    def fail(self) -> None:
        """Start the pause, or double it.

        Failures of tries that started before the current pause ended do not lengthen it again.
        """
        now = time.monotonic()
        if now >= self.retry_at:
            self.wait = min(self.wait * 2, self.maximum) if self.wait else 1
            self.retry_at = now + self.wait

    def ok(self) -> bool:
        """End the pause after a success.

        Returns:
            bool: True if there was a pause.
        """
        if self.wait == 0:
            return False
        self.wait = 0
        self.retry_at = 0.0
        return True

    def over(self) -> bool:
        """Tell whether the pause has run out.

        Returns:
            bool: True once retry_at has passed (a pause that never started is over).
        """
        return time.monotonic() >= self.retry_at
