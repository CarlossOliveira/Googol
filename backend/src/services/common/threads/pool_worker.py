"""PoolWorker: one thread of a WorkerPool; subclasses say what to do with an item."""

import queue

from services.common.threads.loop import Loop


class PoolWorker(Loop):
    """Takes items from its pool one at a time and process()es them. Ends by itself when the pool retires it."""

    def __init__(self, pool):
        super().__init__("worker", self.take)
        self.pool = pool
        self.busy_since = None  # monotonic time the current item started, None when idle (guarded by pool.cond)
        self.item = None  # the item being processed: the pool puts it back if this thread dies

    def take(self):
        try:
            item = self.pool.work.get(timeout=self.pool.idle_timeout)
        except queue.Empty:
            return not self.pool.retire(self)  # surplus worker: end the thread
        self.pool.started(self, item)
        self.process(item)
        self.pool.finished(self)
        return True

    def process(self, item):
        raise NotImplementedError
