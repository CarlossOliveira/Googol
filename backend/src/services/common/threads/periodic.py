"""Periodic: a Loop that runs a function every few seconds.

Layer 1 (common). The Barrels send their heartbeats with it.
"""

import time

from services.common.threads.loop import Loop


class Periodic(Loop):
    """A daemon thread that sleeps interval seconds, then calls function, forever.

    function must catch its own exceptions: one that escapes ends the thread (see Loop).

    Attributes:
        interval (float): Seconds between calls.
        function (Callable[[], None]): What to run.
    """

    def __init__(self, name, interval, function):
        """Create the thread; start() runs it.

        Args:
            name (str): Thread name, shown in logs.
            interval (float): Seconds between calls.
            function (Callable[[], None]): What to run.
        """
        super().__init__(name, self.tick)
        self.interval = interval
        self.function = function

    def tick(self):
        """Sleep one interval, then call function.

        Returns:
            bool: Always True: the thread never ends by itself.
        """
        time.sleep(self.interval)
        self.function()
        return True
