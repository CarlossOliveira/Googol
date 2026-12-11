"""Entry point of a Gateway: the gRPC entry point for clients and the URL queue of the Downloaders.

Run from app/:  shared/.venv/bin/python services/backend/src/gateway.py [--config FILE] host:port
The config is FILE, or backend/resources/googol.properties without the flag.
host:port is where the others reach it (it listens on that port on every interface). It searches every Barrel in
the config.

Threads: a new one for each call, ended when the call ends (answered, or its caller disconnected), at most
GATEWAY_MAX_THREADS at once. A call beyond that is refused at once with RESOURCE_EXHAUSTED, and the clients and
workers go on to their next Gateway. Each worker waiting in NextUrl holds one, so the cap must be well above the
number of workers or clients are refused.
"""

import logging
import sys
from pathlib import Path

import grpc

from services.common.config.config import Config
from services.common.config.config_flag import split_config_flag
from services.common.config.resources import Resources
from services.common.log.start_logging import start_logging
from services.common.threads.thread_per_task import ThreadPerTask
from services.gateway.gateway import Gateway
from stubs.proto import googol_pb2_grpc

#: The configuration file and the other arguments of the command line (``--config FILE`` is optional).
config_path, args = split_config_flag(sys.argv[1:], Path(__file__).parent.parent / "resources" / "googol.properties")
#: The configuration, re-read when the file changes.
config = Config(config_path)
#: The instances listed in config.
resources = Resources(config)


def barrels() -> list[str]:
    """Return the barrels this Gateway searches right now (re-read from the config when it changes)."""
    return resources.every("barrels")


if __name__ == "__main__":
    if len(args) != 1:
        print("usage: python src/gateway.py [--config FILE] host:port")
        sys.exit(1)
    me = args[0]
    start_logging(
        Path(__file__).parent.parent / config.get("LOG_DIR"),
        "gateway",
        me,
        int(config.get("LOG_MAX_BYTES")),
        int(config.get("LOG_BACKUPS")),
    )
    gateway = Gateway(
        barrels,
        float(config.get("HEARTBEAT_INTERVAL")),
        float(config.get("BARREL_TIMEOUT")),
        float(config.get("NEXT_URL_WAIT")),
        int(config.get("PAGE_SIZE")),
        int(config.get("MAX_QUERY_LENGTH")),
        float(config.get("DISCONNECT_CHECK")),
        int(config.get("MAX_URL_LENGTH")),
        int(config.get("MAX_QUEUE")),
        float(config.get("ROBOTS_TTL")),
        int(config.get("MAX_SEARCH_PAGES")),
        int(config.get("MAX_SEEN")),
        int(config.get("KNOWN_BATCH")),
        float(config.get("CONSISTENCY_INTERVAL")),
        float(config.get("RECONNECT_BACKOFF")),
        int(config.get("ROBOTS_MAX_SITES")),
        int(config.get("MAX_SEARCH_PAGE")),
    )
    limit = int(config.get("GATEWAY_MAX_THREADS"))
    server = grpc.server(
        ThreadPerTask(limit),  # type: ignore[arg-type]  # grpc accepts any Executor; its stub says ThreadPoolExecutor
        maximum_concurrent_rpcs=limit,
    )
    googol_pb2_grpc.add_GatewayServicer_to_server(gateway, server)
    server.add_insecure_port("[::]:" + me.rpartition(":")[2])
    server.start()
    log = logging.getLogger("gateway")
    log.info("listening", extra={"address": me})
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        log.info("stopping")
        # calls in progress get BARREL_TIMEOUT seconds to finish, then the rest (NextUrl, WatchStats) are cancelled
        server.stop(float(config.get("BARREL_TIMEOUT"))).wait()
        log.info("stopped")
