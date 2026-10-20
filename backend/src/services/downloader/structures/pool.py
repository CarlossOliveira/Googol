"""Pool: the worker bookkeeping of one Downloader."""

from dataclasses import dataclass, field


@dataclass
class Pool:
    """Worker bookkeeping, guarded by Downloader.cond."""

    workers: set = field(default_factory=set)  # the Worker threads; each one holds its own busy_since and item
    attempts: dict = field(default_factory=dict)  # url -> times a worker died on it
    live: int = 0  # worker threads alive
    idle: int = 0  # workers free to take a URL (not already promised to one)
