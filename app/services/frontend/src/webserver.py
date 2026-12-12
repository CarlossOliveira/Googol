"""Entry point of the Googol Web server: the HTTP front end of the Gateways.

Run from app/:  shared/.venv/bin/python services/frontend/src/webserver.py ``[--config FILE] [--http ADDRESS] [--https ADDRESS]``
The config is FILE, or frontend/resources/googol.properties without the flag.
ADDRESS is ``host:port`` or only a port (every interface); an address always needs its flag. With HTTPS_ENABLED=false
give only ``--http``: it serves the site in plain HTTP, and ``--https`` is an error. With HTTPS_ENABLED=true give
``--https`` (certificate and key of SSL_CERT and SSL_KEY) and, to redirect plain HTTP to it, ``--http`` too. It talks
to every Gateway in the config.
"""

import sys
import threading
from pathlib import Path

import uvicorn

from services.common.config.config import Config
from services.common.config.config_flag import split_config_flag
from services.common.log.start_logging import start_logging
from web.app import create_app
from web.components.https_redirect import create_redirect_app

#: The configuration file and the other arguments of the command line (``--config FILE`` is optional).
config_path, args = split_config_flag(sys.argv[1:], Path(__file__).parent.parent / "resources" / "googol.properties")
#: The configuration, re-read when the file changes.
config = Config(config_path)


def host_of(address: str) -> str:
    """Return the host of ``host:port``, or ``0.0.0.0`` (every interface) if there is only a port."""
    return address.rpartition(":")[0] or "0.0.0.0"


def port_of(address: str) -> int:
    """Return the port of ``host:port``."""
    return int(address.rpartition(":")[2])


def is_address(text: str) -> bool:
    """Tell whether ``text`` is ``host:port`` or a port, with the port in 1..65535."""
    port = text.rpartition(":")[2]
    return port.isdigit() and 1 <= int(port) <= 65535


def parse_addresses(arguments: list[str]) -> tuple[str, str] | None:
    """Return the ``(http, https)`` addresses of the command line, ``""`` for the one not given.

    Accepts ``--http ADDRESS`` and ``--https ADDRESS`` (also ``--flag=ADDRESS``); a bare address is invalid.

    Returns:
        ``None`` if the arguments are not valid.
    """
    found: dict[str, str] = {}
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        name, equals, value = argument.partition("=")
        if name in ("--http", "--https"):
            if equals == "":
                if index + 1 >= len(arguments):
                    return None
                value = arguments[index + 1]
                index += 1
            if name in found or not is_address(value):
                return None
            found[name] = value
        else:
            return None
        index += 1
    if not found:
        return None
    return found.get("--http", ""), found.get("--https", "")


if __name__ == "__main__":
    https_enabled = config.get("HTTPS_ENABLED").lower() == "true"
    parsed = parse_addresses(args)
    if parsed is None:
        print("usage: python src/webserver.py [--config FILE] [--http ADDRESS] [--https ADDRESS]")
        print("ADDRESS is host:port, or only a port (every interface); each needs its --http or --https")
        sys.exit(1)
    if https_enabled and parsed[1] == "":
        print("HTTPS_ENABLED is true: --https ADDRESS is required (--http ADDRESS is optional, it redirects)")
        sys.exit(1)
    if not https_enabled and parsed[1] != "":
        print("HTTPS_ENABLED is false: --https is not allowed, use only --http ADDRESS")
        sys.exit(1)
    if not https_enabled and parsed[0] == "":
        print("HTTPS_ENABLED is false: --http ADDRESS is required")
        sys.exit(1)
    http_address, https_address = parsed
    shutdown_timeout = int(config.get("SHUTDOWN_TIMEOUT"))
    start_logging(
        Path(__file__).parent.parent / config.get("LOG_DIR"),
        "web",
        https_address or http_address,
        int(config.get("LOG_MAX_BYTES")),
        int(config.get("LOG_BACKUPS")),
    )
    if https_enabled:
        # HTTPS: the browser then also uses wss:// for the statistics and the session cookie gets the Secure flag
        certificate = Path(__file__).parent.parent / config.get("SSL_CERT")
        key = Path(__file__).parent.parent / config.get("SSL_KEY")
        for path in (certificate, key):
            if not path.is_file():
                print("HTTPS_ENABLED is true but %s does not exist (see googol.properties.example)" % path)
                sys.exit(1)
        if http_address != "":
            # ponytail: a second uvicorn server in a daemon thread, no signal handling of its own
            redirect_server = uvicorn.Server(
                uvicorn.Config(
                    create_redirect_app(port_of(https_address)),
                    host=host_of(http_address),
                    port=port_of(http_address),
                    log_config=None,
                    server_header=False,
                    timeout_graceful_shutdown=shutdown_timeout,
                )
            )
            redirect_thread = threading.Thread(target=redirect_server.run, name="http-redirect", daemon=True)
            redirect_thread.start()
        try:
            uvicorn.run(
                create_app(config),
                host=host_of(https_address),
                port=port_of(https_address),
                log_config=None,
                ssl_certfile=certificate,
                ssl_keyfile=key,
                server_header=False,
                timeout_graceful_shutdown=shutdown_timeout,
            )
        finally:
            if http_address != "":
                redirect_server.should_exit = True
                redirect_thread.join(shutdown_timeout)
    else:
        uvicorn.run(
            create_app(config),
            host=host_of(http_address),
            port=port_of(http_address),
            log_config=None,
            server_header=False,
            timeout_graceful_shutdown=shutdown_timeout,
        )
