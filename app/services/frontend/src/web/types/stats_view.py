"""StatsView: the system statistics as the WebSocket sends them to the browsers.

Layer 2 (type). The Gateway's numbers are already formatted here (the time in deciseconds as text), so the JavaScript
only draws them.
"""

from typing import TypedDict


class BarrelView(TypedDict):
    """One Barrel: where it is, how many pages it has, its state and how long it takes to answer a search."""

    address: str
    size: int
    state: str
    avg_ds: float
    avg_text: str


class StatsView(TypedDict):
    """One message: ``status`` is ``ok`` (the rest is filled) or ``unavailable`` (no Gateway streams)."""

    status: str
    top_searches: list[str]
    indexed_pages: int
    barrels: list[BarrelView]


def unavailable_view() -> StatsView:
    """Return the message that says no Gateway is streaming statistics now."""
    return {"status": "unavailable", "top_searches": [], "indexed_pages": 0, "barrels": []}
