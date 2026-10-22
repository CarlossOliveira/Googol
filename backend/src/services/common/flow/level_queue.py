"""LevelQueue: a thread-safe queue with priority levels, knowing nothing about what it holds."""

from collections import deque


class LevelQueue:
    """Items waiting, in levels: everything in level 0 comes out before level 1, and so on; inside a level, first
    come, first served. Callers never take a lock to use it.

    It borrows its owner's Condition (re-entrant), so the owner can still check "a worker is free AND an item is
    waiting" and take the item in one atomic step, and put() wakes the owner up."""

    def __init__(self, cond, levels):
        self.cond = cond
        self.levels = [deque() for _ in range(levels)]

    def put(self, item, level=0, front=False):
        """Queue an item (front=True: back to the head of its level, so a returned item keeps its place)."""
        with self.cond:
            if front:
                self.levels[level].appendleft(item)
            else:
                self.levels[level].append(item)
            self.cond.notify_all()

    def get(self):
        """Take the next (item, level), or None if every level is empty."""
        with self.cond:
            for level, items in enumerate(self.levels):
                if items:
                    return (items.popleft(), level)
            return None

    def drain(self):
        """Take out everything still waiting as (item, level) pairs."""
        with self.cond:
            drained = []
            for level, items in enumerate(self.levels):
                for item in items:
                    drained.append((item, level))
                items.clear()
            return drained

    def __len__(self):
        with self.cond:
            total = 0
            for items in self.levels:
                total += len(items)
            return total
