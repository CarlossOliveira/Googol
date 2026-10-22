"""Loop: the daemon thread every thread of the backend is made of."""

import threading


class Loop(threading.Thread):
    """Calls step() again and again until it returns False. An exception in step() ends the thread."""

    def __init__(self, name, step):
        super().__init__(name=name, daemon=True)
        self.step = step

    def run(self):
        while self.step():
            pass
