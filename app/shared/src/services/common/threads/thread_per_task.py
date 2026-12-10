"""ThreadPerTask: an executor that starts a new thread for each task and lets it end with the task.

Layer 1 (common). Given to the Gateway's gRPC server, it gives every call its own thread, ended as soon as the call
ends (answered, or its caller disconnected), with a cap on how many run at once.
"""

import threading
from collections.abc import Callable
from concurrent import futures
from functools import partial


class ThreadPerTask(futures.Executor):
    """A futures.Executor with one new thread per task and at most limit at once.

    Unlike a ThreadPoolExecutor, no thread stays alive between tasks. submit() waits for a free slot when all of them
    are running (the gRPC server is also given maximum_concurrent_rpcs, so it refuses extra calls before that).
    """

    def __init__(self, limit: int) -> None:
        """Allow limit threads at once."""
        self.slots = threading.BoundedSemaphore(limit)

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> futures.Future[T]:
        """Run ``call()`` in a new daemon thread, once a slot is free."""
        future: futures.Future[T] = futures.Future()
        self.slots.acquire()
        thread = threading.Thread(target=self._run, args=(future, partial(fn, *args, **kwargs)), daemon=True)
        thread.start()
        return future

    def _run[T](self, future: futures.Future[T], call: Callable[[], T]) -> None:
        """Body of each thread: run the task, settle its future, free the slot."""
        try:
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(call())
                except BaseException as e:
                    future.set_exception(e)
        finally:
            self.slots.release()
