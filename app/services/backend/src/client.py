"""Entry point of the Googol client: a text menu that talks to its Gateways (the next one if one fails).

Run from backend/:  python resources/src/client.py   (config comes from backend/googol.properties)
The client uses every Gateway in the config.
"""

import sys
from pathlib import Path

from services.client.client import Client
from services.common.config.config import Config
from services.common.config.resources import Resources

#: The configuration, re-read when googol.properties changes.
config = Config(Path(__file__).parent.parent.parent / "googol.properties")
#: The instances listed in config.
resources = Resources(config)


def gateways():
    """Return the Gateways this client uses right now (re-read from the config when it changes).

    Returns:
        list[str]: host:port of every Gateway.
    """
    return resources.every("gateways")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        print("usage: python resources/src/client.py")
        sys.exit(1)
    Client(
        gateways,
        float(config.get("CALL_TIMEOUT")),
        page_size=int(config.get("PAGE_SIZE")),
        fetch_pages=int(config.get("SEARCH_FETCH_PAGES")),
        rounds=int(config.get("GATEWAY_ROUNDS")),
        pause_max=float(config.get("GATEWAY_PAUSE_MAX")),
        escape_wait=float(config.get("ESCAPE_WAIT")),
        reconnect_backoff=float(config.get("RECONNECT_BACKOFF")),
    ).run()
