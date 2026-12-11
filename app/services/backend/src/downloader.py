"""Entry point of a Downloader: WORKERS independent worker threads that crawl URLs taken from the Gateways.

Run from app/:  shared/.venv/bin/python services/backend/src/downloader.py [--config FILE] host:port
The config is FILE, or backend/resources/googol.properties without the flag.
host:port is where this Downloader is on the network: it does not listen there, it only names the process (in its
log file and its log lines). It takes URLs from every Gateway and writes to every Barrel in the config.
Start as many Downloaders (on as many machines) as wanted: they share the Gateways' queue and robots.txt cache.

The workers share one Outbox: it holds the buffer of crawled pages and PUBLISHERS threads that deliver them to the
Barrels, so the wait for the ACKs does not stop the crawl.
"""

import logging
import sys
from pathlib import Path

from services.common.config.config import Config
from services.common.config.config_flag import split_config_flag
from services.common.config.resources import Resources
from services.common.log.start_logging import start_logging
from services.downloader.components.outbox import Outbox
from services.downloader.components.robots_check import RobotsCheck
from services.downloader.worker import Worker

#: The configuration file and the other arguments of the command line (``--config FILE`` is optional).
config_path, args = split_config_flag(sys.argv[1:], Path(__file__).parent.parent / "resources" / "googol.properties")
#: The configuration, re-read when the file changes.
config = Config(config_path)
#: The instances listed in config.
resources = Resources(config)


def barrels() -> list[str]:
    """Return the barrels this Downloader writes to right now (re-read from the config when it changes)."""
    return resources.every("barrels")


def min_barrels() -> int:
    """Return the fewest barrels the pool must list for a delivery (``MIN_BARRELS``, re-read from the config)."""
    return int(config.get("MIN_BARRELS"))


def gateways() -> list[str]:
    """Return the Gateways this Downloader takes URLs from right now."""
    return resources.every("gateways")


if __name__ == "__main__":
    if len(args) != 1:
        print("usage: python src/downloader.py [--config FILE] host:port")
        sys.exit(1)
    me = args[0]
    start_logging(
        Path(__file__).parent.parent / config.get("LOG_DIR"),
        "downloader",
        me,
        int(config.get("LOG_MAX_BYTES")),
        int(config.get("LOG_BACKUPS")),
    )
    worker_count = int(config.get("WORKERS"))
    outbox = Outbox(
        barrels,
        float(config.get("BARREL_TIMEOUT")),
        int(config.get("MAX_RETRIES")),
        float(config.get("PROBE_INTERVAL")),
        float(config.get("ROUND_GAP")),
        int(config.get("BUFFER_SIZE")) * worker_count,
        int(config.get("PUBLISHERS")),
        float(config.get("BARREL_WAIT_MAX")),
        int(config.get("PUBLISH_BATCH")),
        int(config.get("PUBLISH_BATCH_BYTES")),
        float(config.get("RECONNECT_BACKOFF")),
        min_barrels,
    )
    outbox.start()
    retry_pauses = []
    for pause in config.get_list("FETCH_RETRY_PAUSES"):
        retry_pauses.append(float(pause))
    retry_codes = []
    for code in config.get_list("FETCH_RETRY_CODES"):
        retry_codes.append(int(code))
    # one for every worker: a site's robots.txt is looked up once for the whole Downloader
    robots = RobotsCheck(
        float(config.get("FETCH_TIMEOUT")),
        float(config.get("BARREL_TIMEOUT")),
        config.get("USER_AGENT"),
        float(config.get("ROBOTS_LOCAL_TTL")),
        float(config.get("FETCH_DEADLINE")),
    )
    workers = []
    for i in range(worker_count):
        worker = Worker(
            "worker-%d" % i,
            gateways,
            outbox,
            float(config.get("FETCH_TIMEOUT")),
            float(config.get("BARREL_TIMEOUT")),
            float(config.get("NEXT_URL_WAIT")),
            float(config.get("GATEWAY_RETRY")),
            int(config.get("MAX_WORDS")),
            tuple(retry_pauses),
            tuple(retry_codes),
            config.get("USER_AGENT"),
            int(config.get("MAX_TITLE")),
            int(config.get("MAX_SNIPPET")),
            int(config.get("MAX_URL_LENGTH")),
            float(config.get("ROBOTS_LOCAL_TTL")),
            robots,
            float(config.get("RECONNECT_BACKOFF")),
            float(config.get("FETCH_DEADLINE")),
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
        # a worker waiting for a URL, a robots.txt or a web server ends when that call does, at most this long
        wait = float(config.get("NEXT_URL_WAIT"))
        wait += float(config.get("BARREL_TIMEOUT")) + float(config.get("FETCH_DEADLINE"))
        for worker in workers:
            worker.join(timeout=wait)
        # no worker submits any more: the publishers deliver what is buffered once more and end
        outbox.stop()
        outbox.join(timeout=2 * float(config.get("BARREL_TIMEOUT")))
        log.info("stopped")
