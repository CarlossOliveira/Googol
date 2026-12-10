"""Periodic: a Loop that runs a function every few seconds.

Layer 1 (common). The Barrels send their heartbeats with it.
"""

import time
from collections.abc import Callable

from services.common.threads.loop import Loop


class Periodic(Loop):
    """A daemon thread that sleeps interval seconds, then calls function, forever.

    function must catch its own exceptions: one that escapes ends the thread (see Loop).
    """

    def __init__(self, name: str, interval: float, function: Callable[[], object]) -> None:
        """Create the thread; start() runs it."""
        super().__init__(name, self.tick)
        self.interval = interval
        self.function = function

    def tick(self) -> bool:
        """Sleep one interval, then call function."""
        time.sleep(self.interval)
        self.function()
        return True
