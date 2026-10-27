"""JsonFormatter: one log record as one line of JSON.

Layer 1 (common). Used by start_logging for the log file and the console.
"""

import json
import logging
from datetime import datetime, timezone

#: The attributes every LogRecord has; anything else on a record came from ``extra=`` and goes in the JSON.
STANDARD_FIELDS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Format records as a JSON object per line (JSON Lines): time, level, thread, logger, message, extras.

    The fields passed with ``extra={...}`` are added to the object, and an exception (``log.exception``) is
    added as ``exception`` with its traceback. A value that is not JSON is written with ``str()``.
    """

    def format(self, record):
        """Return the record as one line of JSON.

        Args:
            record (logging.LogRecord): The record to write.

        Returns:
            str: The JSON object, without a line break inside.
        """
        line = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "thread": record.threadName,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in STANDARD_FIELDS:
                line[key] = value
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)
