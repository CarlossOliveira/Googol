"""Starts the Googol backend: N downloader orchestrators plus the gRPC Gateway, all in this process.

Run from backend/:  python src/crawler.py   (config comes from backend/.env)
"""

import os
from concurrent import futures
from pathlib import Path

import grpc

from services.downloader.downloader import Downloader
from services.downloader.structures.seen import Seen
from services.gateway.gateway import Gateway
from stubs.proto import googol_pb2_grpc


def load_env(path):
    """KEY=value lines; real environment variables win over the file."""
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


if __name__ == "__main__":
    load_env(Path(__file__).parent.parent / ".env")
    barrels = [b.strip() for b in os.environ["BARRELS"].split(",") if b.strip()]
    seen = Seen()  # shared by every orchestrator: a URL is crawled once, whichever orchestrator finds it first
    interval = float(os.environ["HEARTBEAT_INTERVAL"])
    gateway = Gateway(barrels, interval, float(os.environ["BARREL_TIMEOUT"]))
    for _ in range(int(os.environ["ORCHESTRATORS"])):  # each one announces itself to the Gateway by heartbeat
        Downloader(
            barrels,
            int(os.environ["MIN_WORKERS"]),
            int(os.environ["MAX_WORKERS"]),
            float(os.environ["STUCK_AFTER"]),
            seen,
            float(os.environ["BARREL_TIMEOUT"]),
            float(os.environ["FETCH_TIMEOUT"]),
            gateway.heartbeat,
            interval,
        )
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    googol_pb2_grpc.add_GatewayServicer_to_server(gateway, server)
    address = os.environ["GATEWAY_HOST"] + ":" + os.environ["GATEWAY_PORT"]
    server.add_insecure_port(address)
    server.start()
    print("Gateway at", address)
    server.wait_for_termination()
