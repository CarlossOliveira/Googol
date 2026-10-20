"""Timing: the fixed settings of the Gateway."""

from dataclasses import dataclass


@dataclass
class Timing:
    """Fixed settings of the Gateway."""

    barrel_timeout: float  # seconds: a hung barrel counts as failed -> failover
    silence_limit: float  # seconds without a heartbeat before something counts as dead
