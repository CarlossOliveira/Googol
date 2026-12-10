"""A small real system plus the Web server, for the browser test (``run.py``). Stop it with Ctrl+C.

Run from frontend/:  PYTHONPATH=src:tests:../../shared/src:../../shared/tests:../backend/src:../backend/tests .venv/bin/python tests/e2e/server.py [port]
It starts Barrels, a Gateway and a Downloader in this process (as the integration tests do), serves three test pages
and the Web server on ``port`` (default 18100). It prints the address of the test pages: give it to ``run.py``.
"""

import sys
import tempfile

import uvicorn
import web_helpers
from stack import Stack

from web.app import create_app


def main() -> None:
    """Start the system and the Web server and serve until interrupted."""
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18100
    stack = Stack(workers=1)
    stack.serve(
        {
            "/a": ("alfa common googol", ["/b", "/c"]),
            "/b": ("beta common googol", ["/c"]),
            "/c": ("gama common googol", []),
        }
    )
    print("PAGES", stack.base, flush=True)
    with tempfile.TemporaryDirectory() as directory:
        config = web_helpers.write_config(directory, {"GATEWAYS": stack.gateway_address, "GATEWAY_ROUNDS": "1"})
        try:
            uvicorn.run(create_app(config), host="127.0.0.1", port=port, log_level="warning")
        finally:
            stack.stop()


if __name__ == "__main__":
    main()
