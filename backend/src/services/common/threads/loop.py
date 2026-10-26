"""Loop: the daemon thread the long-running threads of the backend are made of.

Layer 1 (common). Periodic and the Downloader's Worker build on it.
"""

import threading


class Loop(threading.Thread):
    """A daemon thread that calls step() again and again until it returns False.

    An exception in step() ends the thread, so a step that must never stop catches its own exceptions.

    Attributes:
        step (Callable[[], bool]): One round; returns False to end the thread.
    """

    def __init__(self, name, step):
        """Create the thread; start() runs it.

        Args:
            name (str): Thread name, shown in logs.
            step (Callable[[], bool]): One round; returns False to end the thread.
        """
        super().__init__(name=name, daemon=True)
        self.step = step

    def run(self):
        """Call step() until it returns False."""
        while self.step():
            pass
