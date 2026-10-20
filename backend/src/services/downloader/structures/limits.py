"""Limits: the fixed settings of one Downloader."""

from dataclasses import dataclass


@dataclass
class Limits:
    """Fixed settings of one Downloader (the workers read the timeouts)."""

    min_workers: int
    max_workers: int
    stuck_after: float  # seconds on one URL before a worker counts as stuck
    barrel_timeout: float  # seconds a barrel may take to accept a page before it counts as failed
    fetch_timeout: float  # seconds a web server may take to answer before the link counts as dead
