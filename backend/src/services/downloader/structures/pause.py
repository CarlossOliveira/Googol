"""Pause: the backoff of one Downloader while the barrels are down."""

from dataclasses import dataclass


@dataclass
class Pause:
    """Backoff while no barrel accepts pages, guarded by Downloader.cond."""

    wait: float = 0  # seconds to pause (doubles each time), 0 = the barrels are fine
    retry_at: float = 0.0  # monotonic time before which nothing is dispatched
