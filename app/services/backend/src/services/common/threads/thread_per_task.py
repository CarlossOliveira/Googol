"""ThreadPerTask: an executor that starts a new thread for each task and lets it end with the task.

Layer 1 (common). Given to the Gateway's gRPC server, it gives every call its own thread, ended as soon as the call
ends (answered, or its caller disconnected), with a cap on how many run at once.
"""

import threading
from concurrent import futures


class ThreadPerTask(futures.Executor):
    """A futures.Executor with one new thread per task and at most limit at once.

    Unlike a ThreadPoolExecutor, no thread stays alive between tasks. submit() waits for a free slot when all of them
    are running (the gRPC server is also given maximum_concurrent_rpcs, so it refuses extra calls before that).
    """

    def __init__(self, limit):
        """Allow limit threads at once."""
        self.slots = threading.BoundedSemaphore(limit)

    def submit(self, fn, *args, **kwargs):
        """Run ``fn(*args, **kwargs)`` in a new daemon thread, once a slot is free."""
        future = futures.Future()
        self.slots.acquire()
        thread = threading.Thread(target=self._run, args=(future, fn, args, kwargs), daemon=True)
        thread.start()
        return future

    def _run(self, future, fn, args, kwargs):
        """Body of each thread: run the task, settle its future, free the slot."""
        try:
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(fn(*args, **kwargs))
                except BaseException as e:
                    future.set_exception(e)
        finally:
            self.slots.release()
