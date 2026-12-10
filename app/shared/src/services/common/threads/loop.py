"""Loop: the daemon thread the long-running threads of the backend are made of.

Layer 1 (common). Periodic and the Downloader's Worker build on it.
"""

import threading
from collections.abc import Callable


class Loop(threading.Thread):
    """A daemon thread that calls step() again and again until it returns False.

    An exception in step() ends the thread, so a step that must never stop catches its own exceptions.
    """

    def __init__(self, name: str, step: Callable[[], bool]) -> None:
        """Create the thread; start() runs it."""
        super().__init__(name=name, daemon=True)
        self.step = step

    def run(self) -> None:
        """Call step() until it returns False."""
        while self.step():
            pass
