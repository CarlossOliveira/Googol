"""Consistency: tells whether the barrels hold the same pages, or the system is still recovering.

Layer 2 (gateway component). The Gateway refuses to search while a live barrel lags behind the others, because its
answers would be incomplete. A barrel lags when its fingerprints (see Index.fingerprints) differ from the others'.

Barrels also differ for a few milliseconds in normal work (a page is committed on them one after the other), so one
difference proves nothing: the system counts as recovering only when two checks in a row, ``interval`` seconds apart,
both find the barrels different. The first difference is a grace period, the second one a refusal; a check that finds
them equal clears it.
"""

import threading
import time


class Consistency:
    """The state of the last checks of the barrels' fingerprints. Thread-safe.

    Attributes:
        interval (float): Least seconds between two checks (0: every call checks).
        lock (threading.Lock): Guards the fields below.
        checked_at (float): time.monotonic() of the last check (-inf before the first).
        differed (bool): Whether the last check found the barrels different.
        recovering_now (bool): Whether the last two checks both found them different.
    """

    def __init__(self, interval):
        """Start with no check made.

        Args:
            interval (float): Least seconds between two checks of the barrels (0: every call checks).
        """
        self.interval = interval
        self.lock = threading.Lock()
        self.checked_at = float("-inf")
        self.differed = False
        self.recovering_now = False

    def recovering(self, ask):
        """Tell whether the system is recovering, checking the barrels if the last check is older than ``interval``.

        A call that arrives while another one is checking gets the state of the last finished check at once.

        Args:
            ask (Callable[[], list[list[int]]]): Gives the fingerprints of every barrel that answers, one list per
                barrel. Called without the lock held.

        Returns:
            bool: True when the last two checks both found the barrels different.
        """
        with self.lock:
            now = time.monotonic()
            if now - self.checked_at < self.interval:
                return self.recovering_now
            self.checked_at = now  # reserved: a call arriving meanwhile uses the old state
        prints = ask()
        equal = True
        for each in prints:
            if each != prints[0]:
                equal = False
        with self.lock:
            if equal:
                self.differed = False
                self.recovering_now = False
            else:
                self.recovering_now = self.differed
                self.differed = True
            return self.recovering_now

    def in_sync(self, prints, sizes):
        """Tell which barrels are in sync, by the last check: all of them unless the system is recovering.

        While it is recovering, the reference is the largest barrel, and a barrel is in sync if it matches it.

        Args:
            prints (dict[str, list[int]]): The fingerprints of each barrel that answered the last check.
            sizes (dict[str, int]): The number of pages of each barrel to judge.

        Returns:
            set[str]: The barrels of ``sizes`` that are in sync.
        """
        with self.lock:
            recovering = self.recovering_now
        if not recovering:
            return set(sizes)
        # ponytail: two barrels of the same size with different pages: the first one counts as the reference
        reference = None
        for address, size in sizes.items():
            if address in prints and (reference is None or size > sizes[reference]):
                reference = address
        synced = set()
        for address in sizes:
            if reference is not None and prints.get(address) == prints[reference]:
                synced.add(address)
        return synced
