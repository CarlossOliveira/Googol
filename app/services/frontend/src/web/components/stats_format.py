"""stats_format: turns the Gateway's statistics into the message the browsers get.

Layer 2 (component).
"""

from collections.abc import Iterable, Iterator

from stubs.proto import googol_pb2
from web.types.stats_view import BarrelView, StatsView


def format_ds(value: float) -> str:
    """Return a time in deciseconds as text, with a decimal comma (``3,0 ds``), or ``—`` when there is none.

    A Barrel that has not answered a search yet has an average of 0.
    """
    if value <= 0:
        return "—"
    return ("%.1f" % value).replace(".", ",") + " ds"


def to_view(reply: googol_pb2.StatsResponse) -> StatsView:
    """Return the message for a Gateway's statistics: the most common searches, the pages and each Barrel."""
    barrels: list[BarrelView] = []
    for barrel in reply.barrels:
        barrels.append(
            {
                "address": barrel.address,
                "size": barrel.size,
                "state": barrel.state,
                "avg_ds": barrel.avg_ds,
                "avg_text": format_ds(barrel.avg_ds),
            }
        )
    return {
        "status": "ok",
        "top_searches": list(reply.top_searches),
        "indexed_pages": reply.indexed_pages,
        "barrels": barrels,
    }


def views(replies: Iterable[googol_pb2.StatsResponse]) -> Iterator[StatsView]:
    """Turn a stream of the Gateway's statistics into a stream of messages for the browsers."""
    for reply in replies:
        yield to_view(reply)
