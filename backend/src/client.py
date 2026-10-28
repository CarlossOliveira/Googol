"""Entry point of the Googol client: a text menu that talks to its Gateways (the next one if one fails).

Run from backend/:  python src/client.py [host:port]   (config comes from backend/googol.properties)
host:port is optional: where this client is on the network, so <host:port>.gateways can pick its Gateways.
Without it (or without that key) the client uses every Gateway.
"""

import sys
from pathlib import Path

from services.client.client import Client
from services.common.config.config import Config
from services.common.config.resources import Resources

#: The configuration, re-read when googol.properties changes.
config = Config(Path(__file__).parent.parent / "googol.properties")
#: Instances, pools and assignments of config.
resources = Resources(config)
#: This client's host:port, if it was started with one.
me = ""


def gateways():
    """Return the Gateways this client uses right now (re-read from the config when it changes).

    Returns:
        list[str]: host:port of ``<me>.gateways`` if the client was started with an address, else of every
        Gateway.
    """
    if me == "":
        return resources.every("gateways")
    return resources.of(me, "gateways")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        print("usage: python src/client.py [host:port]")
        sys.exit(1)
    if len(sys.argv) == 2:
        me = sys.argv[1]
    Client(
        gateways,
        float(config.get("CALL_TIMEOUT")),
        page_size=int(config.get("PAGE_SIZE")),
        rounds=int(config.get("GATEWAY_ROUNDS")),
    ).run()
