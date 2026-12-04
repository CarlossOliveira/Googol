"""Test helpers of the frontend: a config built from the example file, and the Web application on it.

The backend's own helpers (``helpers``: real Barrels, a local Web server, fake gRPC pieces) are also on the path.
"""

import os
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from services.common.config.config import Config
from web.app import create_app

#: The example file, which every default setting comes from.
EXAMPLE = Path(__file__).parent.parent / "resources" / "googol.properties.example"


def write_config(directory: str, overrides: dict[str, str] | None = None, drop: tuple[str, ...] = ()) -> Config:
    """Write a googol.properties made from the example and return a Config on it.

    Args:
        directory (str): The folder for the file.
        overrides (dict[str, str] | None): Keys to set (added if the example does not have them).
        drop (tuple[str, ...]): Keys to leave out.

    Returns:
        Config: Reading the new file.
    """
    values: dict[str, str] = {}
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    if overrides is not None:
        values.update(overrides)
    for key in drop:
        values.pop(key, None)
    path = Path(directory) / "googol.properties"
    before = 0
    if path.exists():
        before = os.stat(path).st_mtime_ns
    path.write_text("".join("%s=%s\n" % (key, value) for key, value in values.items()), encoding="utf-8")
    if before:
        os.utime(path, ns=(before + 10**9, before + 10**9))  # so Config sees a change whatever the clock resolution
    return Config(path)


def make_client(config: Config) -> tuple[FastAPI, TestClient]:
    """Build the application on a config and a test client for it (which does not re-raise server errors).

    Returns:
        tuple[FastAPI, TestClient]: The application and the client.
    """
    app = create_app(config)
    return app, TestClient(app, raise_server_exceptions=False)


class Listener:
    """Reads the messages of a WebSocket test session in a background thread, so a test can wait with a deadline."""

    def __init__(self, session: WebSocketTestSession) -> None:
        """Start reading ``session`` (the thread ends when the socket closes)."""
        self.messages: queue.Queue[dict[str, object]] = queue.Queue()
        self.thread = threading.Thread(target=self.read, args=(session,), daemon=True)
        self.thread.start()

    def read(self, session: WebSocketTestSession) -> None:
        """Put every message in the queue until the session ends."""
        try:
            while True:
                self.messages.put(session.receive_json())
        except Exception:  # the socket closed: the test is over or it closed it on purpose
            return

    def wait_for(self, accepts: Callable[[dict[str, object]], bool], seconds: float = 10) -> dict[str, object] | None:
        """Return the first message (from now on) that ``accepts`` says yes to, or None after ``seconds``."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                message = self.messages.get(timeout=0.1)
            except queue.Empty:
                continue
            if accepts(message):
                return message
        return None
