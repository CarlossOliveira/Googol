"""Tests of ThreadPerTask: one new thread per gRPC call, with a cap (parallel processing in the Gateway)."""

import threading
import time
import unittest
from typing import Never

from services.common.threads.thread_per_task import ThreadPerTask


class ThreadPerTaskTest(unittest.TestCase):
    """ThreadPerTask runs each task in a thread of its own, at most limit at once."""

    def test_task_runs_in_another_thread(self) -> None:
        """A task does not run in the thread that submitted it."""
        executor = ThreadPerTask(2)
        thread_id = executor.submit(threading.get_ident).result(timeout=5)
        self.assertNotEqual(thread_id, threading.get_ident())

    def test_every_task_gets_its_own_thread(self) -> None:
        """Tasks that run at the same time are in different threads."""
        executor = ThreadPerTask(3)
        barrier = threading.Barrier(3, timeout=5)

        def wait_for_the_others() -> int:
            """Return this thread's id once all three tasks are running."""
            barrier.wait()
            return threading.get_ident()

        tasks = [executor.submit(wait_for_the_others) for _ in range(3)]
        ids = {task.result(timeout=5) for task in tasks}
        self.assertEqual(len(ids), 3)

    def test_never_more_than_limit_at_once(self) -> None:
        """With limit 2 and six slow tasks, at most two run at the same time."""
        executor = ThreadPerTask(2)
        lock = threading.Lock()
        state = {"running": 0, "most": 0}

        def slow_task() -> None:
            """Count itself as running for a moment."""
            with lock:
                state["running"] += 1
                state["most"] = max(state["most"], state["running"])
            time.sleep(0.05)
            with lock:
                state["running"] -= 1

        tasks = [executor.submit(slow_task) for _ in range(6)]
        for task in tasks:
            task.result(timeout=5)
        self.assertLessEqual(state["most"], 2)

    def test_arguments_are_passed(self) -> None:
        """Positional and keyword arguments reach the task."""
        executor = ThreadPerTask(1)
        self.assertEqual(executor.submit(divmod, 7, 2).result(timeout=5), (3, 1))
        self.assertEqual(executor.submit(sorted, [3, 1, 2], reverse=True).result(timeout=5), [3, 2, 1])

    def test_exception_goes_to_the_future_and_frees_the_slot(self) -> None:
        """A task that raises does not take the slot with it: the next task still runs."""
        executor = ThreadPerTask(1)

        def failing_task() -> Never:
            """Raise."""
            raise ValueError("boom")

        failed = executor.submit(failing_task)
        self.assertIsInstance(failed.exception(timeout=5), ValueError)
        self.assertEqual(executor.submit(int, "4").result(timeout=5), 4)


if __name__ == "__main__":
    unittest.main()
