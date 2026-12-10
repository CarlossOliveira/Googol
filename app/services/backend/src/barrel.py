"""Entry point of an Index Storage Barrel, its index kept in data/barrel-<host>-<port>.fs.

Run from app/:  shared/.venv/bin/python services/backend/src/barrel.py [--config FILE] localhost:9101
The config is FILE, or backend/resources/googol.properties without the flag.
The address is the one the others reach it at (it listens on that port on every interface) and how BARRELS in the
config names it. It sends heartbeats to every Gateway in the config.
"""

import logging
import sys
from concurrent import futures
from pathlib import Path

import grpc

from services.barrel.barrel import Barrel
from services.common.config.config import Config
from services.common.config.config_flag import split_config_flag
from services.common.log.start_logging import start_logging
from stubs.proto import googol_pb2_grpc

if __name__ == "__main__":
    backend = Path(__file__).parent.parent
    config_path, args = split_config_flag(sys.argv[1:], backend / "resources" / "googol.properties")
    if len(args) != 1:
        print("usage: python src/barrel.py [--config FILE] host:port")
        sys.exit(1)
    address = args[0]
    config = Config(config_path)
    start_logging(
        backend / config.get("LOG_DIR"),
        "barrel",
        address,
        int(config.get("LOG_MAX_BYTES")),
        int(config.get("LOG_BACKUPS")),
    )
    data = backend / config.get("BARREL_DATA")
    data.mkdir(exist_ok=True)
    path = data / ("barrel-" + address.replace(":", "-") + ".fs")
    barrel = Barrel(address, str(path), config)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    googol_pb2_grpc.add_BarrelServicer_to_server(barrel, server)
    server.add_insecure_port("[::]:" + address.rpartition(":")[2])
    server.start()
    log = logging.getLogger("barrel")
    log.info("listening", extra={"address": address, "index": str(path)})
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        log.info("stopping")
        # IndexPage/Commit in progress get BARREL_TIMEOUT seconds to finish; only then is the index closed
        server.stop(float(config.get("BARREL_TIMEOUT"))).wait()
        barrel.save_search_stats()
        barrel.index.close()
        log.info("stopped")
