"""Periodic: a Loop that runs a function every few seconds."""

import time

from services.common.threads.loop import Loop


class Periodic(Loop):
    def __init__(self, name, interval, function):
        super().__init__(name, self.tick)
        self.interval = interval  # seconds between calls
        self.function = function

    def tick(self):
        time.sleep(self.interval)
        self.function()
        return True
