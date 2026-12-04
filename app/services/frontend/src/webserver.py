"""Entry point of the Googol Web server: the HTTP front end of the Gateways.

Run from frontend/:  python src/webserver.py host:port   (config comes from frontend/resources/googol.properties)
host:port is where the browsers reach it (it listens on that port on every interface). It talks to every Gateway in
the config.
"""

import sys
from pathlib import Path

import uvicorn

from services.common.config.config import Config
from services.common.log.start_logging import start_logging
from web.app import create_app

#: The configuration, re-read when googol.properties changes.
config = Config(Path(__file__).parent.parent / "resources" / "googol.properties")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python src/webserver.py host:port")
        sys.exit(1)
    me = sys.argv[1]
    start_logging(
        Path(__file__).parent.parent / config.get("LOG_DIR"),
        "web",
        me,
        int(config.get("LOG_MAX_BYTES")),
        int(config.get("LOG_BACKUPS")),
    )
    port = int(me.rpartition(":")[2])
    uvicorn.run(create_app(config), host="0.0.0.0", port=port, log_config=None)
