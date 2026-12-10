"""Entry point of the Googol client: a text menu that talks to its Gateways (the next one if one fails).

Run from app/:  shared/.venv/bin/python services/backend/src/client.py [--config FILE]
The config is FILE, or backend/resources/googol.properties without the flag.
The client uses every Gateway in the config.
"""

import sys
from pathlib import Path

from services.client.client import Client
from services.common.config.config import Config
from services.common.config.config_flag import split_config_flag
from services.common.config.resources import Resources

#: The configuration file and the other arguments of the command line (``--config FILE`` is optional).
config_path, args = split_config_flag(sys.argv[1:], Path(__file__).parent.parent / "resources" / "googol.properties")
#: The configuration, re-read when the file changes.
config = Config(config_path)
#: The instances listed in config.
resources = Resources(config)


def gateways() -> list[str]:
    """Return the Gateways this client uses right now (re-read from the config when it changes)."""
    return resources.every("gateways")


if __name__ == "__main__":
    if len(args) != 0:
        print("usage: python src/client.py [--config FILE]")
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
