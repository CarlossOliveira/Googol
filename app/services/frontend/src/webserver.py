"""Entry point of the Googol Web server: the HTTP front end of the Gateways.

Run from frontend/:  python src/webserver.py host:port   (config comes from frontend/resources/googol.properties)
host:port is where the browsers reach it (it listens on that port on every interface). It talks to every Gateway in
the config. With HTTPS_ENABLED=true it serves HTTPS, with the certificate and key of SSL_CERT and SSL_KEY.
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
    if config.get("HTTPS_ENABLED").lower() == "true":
        # HTTPS: the browser then also uses wss:// for the statistics and the session cookie gets the Secure flag
        certificate = Path(__file__).parent.parent / config.get("SSL_CERT")
        key = Path(__file__).parent.parent / config.get("SSL_KEY")
        for path in (certificate, key):
            if not path.is_file():
                print("HTTPS_ENABLED is true but %s does not exist (see googol.properties.example)" % path)
                sys.exit(1)
        uvicorn.run(
            create_app(config), host="0.0.0.0", port=port, log_config=None, ssl_certfile=certificate, ssl_keyfile=key
        )
    else:
        uvicorn.run(create_app(config), host="0.0.0.0", port=port, log_config=None)
