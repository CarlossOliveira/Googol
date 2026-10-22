"""UrlQueue: the URL queue of one Downloader, a LevelQueue that speaks in URLs."""

from services.common.flow.level_queue import LevelQueue

USER = 0  # URLs a user asked for: always taken before the found ones
FOUND = 1  # links found in crawled pages


class UrlQueue:
    """URLs waiting for a worker, as (url, requested_by_user) pairs. Thread-safe, see LevelQueue (it borrows the
    Downloader's Condition)."""

    def __init__(self, cond):
        self.queue = LevelQueue(cond, 2)

    def put(self, url, user, front=False):
        """Queue a URL (front=True: back to the head of its queue, so a returned URL keeps its priority)."""
        self.queue.put(url, USER if user else FOUND, front)

    def get(self):
        """Take the next (url, requested_by_user), or None if both queues are empty."""
        entry = self.queue.get()
        if entry is None:
            return None
        url, level = entry
        return (url, level == USER)

    def drain(self):
        """Take out everything still waiting as (url, requested_by_user) pairs."""
        return [(url, level == USER) for url, level in self.queue.drain()]

    def __len__(self):
        return len(self.queue)
