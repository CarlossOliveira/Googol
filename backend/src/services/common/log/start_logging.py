"""start_logging: send the logs of a process to a JSON Lines file and to the console.

Layer 1 (common). Called once by each entry point (src/gateway.py, downloader.py, barrel.py); every other module
only does ``logging.getLogger(__name__)`` and never knows where the logs go.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from services.common.log.json_formatter import JsonFormatter

# ponytail: fixed rotation (about 40 MB per process at most); make it a setting if that is not enough
#: Bytes of a log file before it is rotated.
MAX_BYTES = 10_000_000
#: Rotated files kept next to the current one (``.1`` is the newest).
BACKUPS = 3


def start_logging(folder, kind, address):
    """Make every logger of this process write JSON, to ``<folder>/<kind>-<host>-<port>.jsonl`` and to stderr.

    One file per instance, because several processes appending to the same file would mix and break the rotation.

    Args:
        folder (pathlib.Path): The log folder (``LOG_DIR`` in googol.properties); created if it does not exist.
        kind (str): "gateway", "downloader" or "barrel".
        address (str): host:port of this instance.

    Returns:
        pathlib.Path: The log file.
    """
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (kind + "-" + address.replace(":", "-") + ".jsonl")
    formatter = JsonFormatter()
    file_handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    file_handler.setFormatter(formatter)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(console)
    return path
