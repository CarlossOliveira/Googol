"""SearchStats: what one barrel knows about the searches it served.

Layer 2 (barrel component). The barrel counts each query it answers and how long the answers took, so the numbers
belong to the barrel and every Gateway reads the same ones. They live in memory (a search never waits for the disk); the
Barrel saves a snapshot to the Index now and then, and loads it again when it starts.
"""

import threading


class SearchStats:
    """The queries a barrel served, how many times each, and the total time of its searches. Thread-safe."""

    def __init__(self, counts: dict[str, int] | None = None, seconds: float = 0.0, searches: int = 0) -> None:
        """Start from what an earlier run saved, or empty."""
        self.lock = threading.Lock()
        self.counts: dict[str, int] = {}
        if counts is not None:
            self.counts = dict(counts)
        self.seconds = seconds
        self.searches = searches

    def record(self, query: str, seconds: float) -> None:
        """Count one search.

        Args:
            query (str): The words of the search joined by a space.
        """
        with self.lock:
            self.counts[query] = self.counts.get(query, 0) + 1
            self.seconds += seconds
            self.searches += 1

    def top(self, limit: int) -> list[tuple[str, int]]:
        """Return the most common queries.

        Returns:
            list[tuple[str, int]]: (query, count), most common first; equal counts in alphabetical order.
        """
        with self.lock:
            ranked: list[tuple[int, str]] = []
            for query, count in self.counts.items():
                ranked.append((-count, query))
        ranked.sort()
        best: list[tuple[str, int]] = []
        for negative_count, query in ranked[:limit]:
            best.append((query, -negative_count))
        return best

    def totals(self) -> tuple[float, int]:
        """Return the total search time and how many searches it covers."""
        with self.lock:
            return self.seconds, self.searches

    def snapshot(self) -> tuple[dict[str, int], float, int]:
        """Return a copy of everything, to be saved.

        Returns:
            tuple[dict[str, int], float, int]: The query counts, the total search time and the number of searches.
        """
        with self.lock:
            return dict(self.counts), self.seconds, self.searches
