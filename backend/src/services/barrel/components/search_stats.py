"""SearchStats: what one barrel knows about the searches it served.

Layer 2 (barrel component). The barrel counts each query it answers and how long the answers took, so the numbers
belong to the barrel and every Gateway reads the same ones. They live in memory (a search never waits for the disk); the
Barrel saves a snapshot to the Index now and then, and loads it again when it starts.
"""

import threading


class SearchStats:
    """The queries a barrel served, how many times each, and the total time of its searches. Thread-safe.

    Attributes:
        lock (threading.Lock): Guards every field below.
        counts (dict[str, int]): For each query (its words joined by a space), how many times it was served.
        seconds (float): Total time the searches took.
        searches (int): How many searches that is.
    """

    def __init__(self, counts=None, seconds=0.0, searches=0):
        """Start from what an earlier run saved, or empty.

        Args:
            counts (dict[str, int] | None): Query counts already known.
            seconds (float): Total search time already known.
            searches (int): Searches already counted in seconds.
        """
        self.lock = threading.Lock()
        self.counts = {}
        if counts is not None:
            self.counts = dict(counts)
        self.seconds = seconds
        self.searches = searches

    def record(self, query, seconds):
        """Count one search.

        Args:
            query (str): The words of the search joined by a space.
            seconds (float): How long the barrel took to answer it.
        """
        with self.lock:
            self.counts[query] = self.counts.get(query, 0) + 1
            self.seconds += seconds
            self.searches += 1

    def top(self, limit):
        """Return the most common queries.

        Args:
            limit (int): How many to return at most.

        Returns:
            list[tuple[str, int]]: (query, count), most common first; equal counts in alphabetical order.
        """
        with self.lock:
            ranked = []
            for query, count in self.counts.items():
                ranked.append((-count, query))
        ranked.sort()
        best = []
        for negative_count, query in ranked[:limit]:
            best.append((query, -negative_count))
        return best

    def totals(self):
        """Return the total search time and how many searches it covers.

        Returns:
            tuple[float, int]: Seconds and searches, read together.
        """
        with self.lock:
            return self.seconds, self.searches

    def snapshot(self):
        """Return a copy of everything, to be saved.

        Returns:
            tuple[dict[str, int], float, int]: The query counts, the total search time and the number of searches.
        """
        with self.lock:
            return dict(self.counts), self.seconds, self.searches
