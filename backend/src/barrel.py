"""Entry point of an Index Storage Barrel, its index kept in data/barrel-<host>-<port>.fs.

Run from backend/:  python src/barrel.py localhost:9101   (config comes from backend/googol.properties)
The address is the one the others reach it at (it listens on that port on every interface) and how the config names
it: <host:port>.gateways picks the Gateways it sends heartbeats to (without it, every one).
"""

import sys
from concurrent import futures
from pathlib import Path

import grpc

from services.barrel.barrel import Barrel
from services.common.config.config import Config
from stubs.proto import googol_pb2_grpc

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python src/barrel.py host:port")
        sys.exit(1)
    address = sys.argv[1]
    backend = Path(__file__).parent.parent
    config = Config(backend / "googol.properties")
    data = backend / config.get("BARREL_DATA")
    data.mkdir(exist_ok=True)
    path = data / ("barrel-" + address.replace(":", "-") + ".fs")
    barrel = Barrel(address, str(path), config)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    googol_pb2_grpc.add_BarrelServicer_to_server(barrel, server)
    server.add_insecure_port("[::]:" + address.rpartition(":")[2])
    server.start()
    print("Barrel at", address, "index in", path)
    server.wait_for_termination()
