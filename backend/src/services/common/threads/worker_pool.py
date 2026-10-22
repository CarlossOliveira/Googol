"""WorkerPool: an elastic pool of PoolWorker threads, knowing nothing about what they work on."""

import queue
import time


class WorkerPool:
    """Between min_workers and max_workers threads fed through a hand-off queue: it spawns one when an item arrives
    and every worker is busy, retires the ones above the minimum after idle_timeout seconds, and gives back the
    item of a worker that died (recover). An item that kills its worker max_attempts times is dropped.

    Not thread-safe by itself: every method runs with the owner's Condition (cond, re-entrant) held, and the
    workers take it themselves. `idle` counts workers free and not already promised to an item."""

    def __init__(self, cond, factory, min_workers, max_workers, stuck_after, max_attempts=3, idle_timeout=5):
        if not 0 <= min_workers <= max_workers or max_workers < 1:
            raise ValueError("need 0 <= min_workers <= max_workers and max_workers >= 1")
        self.cond = cond
        self.factory = factory  # callable(pool) -> a new PoolWorker
        self.min_workers = min_workers
        self.max_workers = max_workers
        self.stuck_after = stuck_after  # seconds on one item before a worker counts as stuck
        self.max_attempts = max_attempts
        self.idle_timeout = idle_timeout
        self.work = queue.Queue()  # owner -> workers hand-off
        self.workers = set()
        self.attempts = {}  # item -> times a worker died on it
        self.live = 0  # worker threads alive
        self.idle = 0

    # --- the owner's side ---

    def available(self):
        """A worker is free, or one more can be spawned."""
        return self.idle > 0 or self.live < self.max_workers

    def all_idle(self):
        return self.idle == self.live

    def submit(self, item):
        """Hand an item to a worker (spawn one if none is free; call only when available())."""
        if not self.idle:
            self._spawn()
        self.idle -= 1  # promise a worker to this item
        self.work.put(item)

    def top_up(self):
        while self.live < self.min_workers:
            self._spawn()

    def recover(self):
        """Forget the workers that died or failed and top up to the minimum. Returns the items they were processing,
        for the owner to queue again."""
        again = []
        for worker in list(self.workers):
            if worker.is_alive():
                continue
            if worker.busy_since is None:
                self.idle -= 1  # it was counted as free
            self.workers.remove(worker)
            self.live -= 1
            item = worker.item
            if item is None:
                continue
            self.attempts[item] = self.attempts.get(item, 0) + 1
            if self.attempts[item] >= self.max_attempts:
                print("giving up on", item, "after", self.max_attempts, "attempts")
                del self.attempts[item]
            else:
                again.append(item)
        self.top_up()
        return again

    def report(self):
        """The state of every worker (idle/busy/stuck/dead) and whether the pool as a whole is healthy."""
        with self.cond:
            workers = [(w, w.busy_since) for w in self.workers]
        now = time.monotonic()
        states = []
        for worker, since in workers:
            if not worker.is_alive():
                states.append({"state": "dead"})
            elif since is None:
                states.append({"state": "idle"})
            else:
                busy = now - since
                states.append({"state": "stuck" if busy > self.stuck_after else "busy", "busy_for": round(busy, 1)})
        dead = sum(1 for w in states if w["state"] == "dead")
        stuck = sum(1 for w in states if w["state"] == "stuck")
        # Stuck workers only hurt once none is left and no new one can be spawned.
        no_capacity = len(states) >= self.max_workers and stuck == len(states)
        return {"healthy": dead == 0 and not no_capacity, "workers": states}

    # --- the workers' side ---

    def started(self, worker, item):
        with self.cond:
            worker.busy_since = time.monotonic()  # what report() uses to spot a stuck worker
            worker.item = item  # if the worker dies, recover() gives it back

    def finished(self, worker):
        with self.cond:
            worker.busy_since = None
            self.attempts.pop(worker.item, None)  # processed without dying
            worker.item = None
            self.idle += 1
            self.cond.notify_all()

    def retire(self, worker):
        """An idle worker asks to end. True (and it is forgotten) if it is surplus and no pending item needs it."""
        with self.cond:
            if self.live > self.min_workers and self.idle:
                self.live -= 1
                self.idle -= 1
                self.workers.remove(worker)
                self.cond.notify_all()
                return True
            return False

    def _spawn(self):
        worker = self.factory(self)
        self.live += 1
        self.idle += 1
        self.workers.add(worker)
        worker.start()
