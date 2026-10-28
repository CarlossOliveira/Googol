"""Entry point of a Downloader: WORKERS independent worker threads that crawl URLs taken from the Gateways.

Run from backend/:  python src/downloader.py host:port   (config comes from backend/googol.properties)
host:port is where this Downloader is on the network: it does not listen there, it is only how the config names
it (<host:port>.gateways and <host:port>.barrels pick its Gateways and its pool of barrels; without them, all).
Start as many Downloaders (on as many machines) as wanted: they share the Gateways' queue.
"""

import logging
import sys
from pathlib import Path

from services.common.config.config import Config
from services.common.config.resources import Resources
from services.common.log.start_logging import start_logging
from services.downloader.components.publisher import Publisher
from services.downloader.worker import Worker

#: The configuration, re-read when googol.properties changes.
config = Config(Path(__file__).parent.parent / "googol.properties")
#: Instances, pools and assignments of config.
resources = Resources(config)
#: This Downloader's host:port, set from the command line.
me = ""


def barrels():
    """Return the pool this Downloader writes to right now (re-read from the config when it changes).

    Returns:
        list[str]: host:port of ``<me>.barrels``, or of every barrel.
    """
    return resources.of(me, "barrels")


def gateways():
    """Return the Gateways this Downloader takes URLs from right now.

    Returns:
        list[str]: host:port of ``<me>.gateways``, or of every Gateway.
    """
    return resources.of(me, "gateways")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python src/downloader.py host:port")
        sys.exit(1)
    me = sys.argv[1]
    start_logging(Path(__file__).parent.parent / config.get("LOG_DIR"), "downloader", me)
    publisher = Publisher(
        barrels,
        float(config.get("BARREL_TIMEOUT")),
        int(config.get("MAX_RETRIES")),
        float(config.get("PROBE_INTERVAL")),
    )
    retry_pauses = []
    for pause in config.get_list("FETCH_RETRY_PAUSES"):
        retry_pauses.append(float(pause))
    workers = []
    for i in range(int(config.get("WORKERS"))):
        worker = Worker(
            "worker-%d" % i,
            gateways,
            publisher,
            int(config.get("BUFFER_SIZE")),
            float(config.get("FETCH_TIMEOUT")),
            float(config.get("BARREL_TIMEOUT")),
            float(config.get("NEXT_URL_WAIT")),
            float(config.get("BARREL_WAIT_MAX")),
            float(config.get("GATEWAY_RETRY")),
            int(config.get("MAX_WORDS")),
            retry_pauses,
        )
        worker.start()
        workers.append(worker)
    log = logging.getLogger("downloader")
    log.info("started", extra={"address": me, "workers": len(workers)})
    try:
        for worker in workers:
            worker.join()  # they only end after stop(): keeps the process alive
    except KeyboardInterrupt:
        log.info("stopping")
        for worker in workers:
            worker.stop()
        # a worker waiting for a URL or a web server ends when that call does, at most this long
        wait = float(config.get("NEXT_URL_WAIT"))
        wait += float(config.get("BARREL_TIMEOUT")) + float(config.get("FETCH_TIMEOUT"))
        for worker in workers:
            worker.join(timeout=wait)
        log.info("stopped")
