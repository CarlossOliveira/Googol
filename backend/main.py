"""Starts the Googol backend: N downloader orchestrators plus the RMI Gateway, all in this process.

Run from backend/:  python main.py   (config comes from backend/.env)
"""

import os
from pathlib import Path

import Pyro5.api

from downloader.src.downloader import Downloader, Seen
from gateway.src.gateway import Gateway


def load_env(path):
    """KEY=value lines; real environment variables win over the file."""
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


if __name__ == "__main__":
    load_env(Path(__file__).with_name(".env"))
    barrels = [b.strip() for b in os.environ["BARRELS"].split(",") if b.strip()]
    Pyro5.config.COMMTIMEOUT = 5  # a hung barrel counts as failed -> failover
    seen = Seen()  # shared by every orchestrator: a URL is crawled once, whichever orchestrator finds it first
    downloaders = [
        Downloader(
            barrels,
            int(os.environ["MIN_WORKERS"]),
            int(os.environ["MAX_WORKERS"]),
            float(os.environ["STUCK_AFTER"]),
            seen,
        )
        for _ in range(int(os.environ["ORCHESTRATORS"]))
    ]
    gateway = Gateway(barrels, downloaders, float(os.environ["HEALTH_INTERVAL"]))
    daemon = Pyro5.api.Daemon(host=os.environ["GATEWAY_HOST"], port=int(os.environ["GATEWAY_PORT"]))
    print("Gateway at", daemon.register(gateway, "gateway"))
    daemon.requestLoop()
